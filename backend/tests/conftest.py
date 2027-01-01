import importlib.util
import itertools
import logging
import os
import socket
import subprocess

# Must be set before any app module import so pydantic-settings can validate Settings.
os.environ.setdefault("SECRET_KEY", "test-secret-not-for-production-32chars")

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import pytest_asyncio
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event as sa_event
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from starlette.requests import Request

from app._generated.shared_constants import (
    CLAIM_KIND_PUBLISHER,
    CLAIM_KIND_SERIES,
    CLAIM_STATUS_APPROVED,
    DEFAULT_CURRENCY,
    DEFAULT_USER_CITY,
    DEFAULT_USER_LOCALE,
)
from app.constants.core import TALLINN_TZ
from app.constants.events import TALLINN_CENTER_LAT, TALLINN_CENTER_LNG
from app.constants.ops import (
    DEV_DB_NAME,
    PG_SQLSTATE_DEADLOCK_DETECTED,
    SQLALCHEMY_ENGINE_LOGGER_NAME,
)
from app.constants.promotions import PROMOTION_STATUS_PAID
from app.constants.runtime_config import RUNTIME_KIND_TUNABLE
from app.db import get_db
from app.ingestion import http_client
from app.models.ingestion import Source
from app.models.claims import Claim, Publisher
from app.models.events import Event, EventSource
from app.models.organizers import Organizer, Venue
from app.models.promotions import Promotion
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.registry import RUNTIME_VALUES


def pytest_configure(config: pytest.Config) -> None:
    """Refuse to run against the dev database; DB-backed tests write to it."""
    from app.config import settings  # resolves the shell value, then backend/.env

    db_name = settings.DATABASE_URL.split("?")[0].rsplit("/", 1)[-1]
    if db_name == DEV_DB_NAME:
        pytest.exit(
            f"DATABASE_URL names the dev database '{DEV_DB_NAME}'. "
            "Run bash backend/scripts/scratch-test.sh [pytest args] instead.",
            returncode=2,
        )


@pytest.fixture(autouse=True)
def _quiet_sql_log() -> None:
    """In development the app logs every SQL statement, which would bury a failing
    test's own output. Set before each test: importing app.main turns it back on."""
    logging.getLogger(SQLALCHEMY_ENGINE_LOGGER_NAME).setLevel(logging.WARNING)


@pytest.fixture(autouse=True)
def _no_outside_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail a test that looks up a host other than this machine or the test database.
    The app treats the refused lookup as an outage and often carries on, so the test
    fails here, after it ran."""
    from app.config import settings

    real_lookup = socket.getaddrinfo
    allowed = {"localhost", "127.0.0.1", "::1", make_url(settings.DATABASE_URL).host}
    outside: list[str] = []

    def lookup(host: str | bytes | None, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name is None or name in allowed:
            return real_lookup(host, *args, **kwargs)
        outside.append(name)
        raise socket.gaierror(f"no outside network in tests: {name}")

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    http_client._dns_verdict_cache.clear()  # a cached verdict would skip the lookup
    yield
    http_client._dns_verdict_cache.clear()
    assert not outside, f"looked up outside hosts, so stub the call: {outside}"


@pytest.fixture
def public_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every host passes the SSRF guard's DNS check, for a test whose transport is mocked
    but whose fetch is still guarded. The guard's other checks run as usual."""
    monkeypatch.setattr(http_client, "resolves_to_private_ip", lambda hostname: False)


@pytest.fixture(autouse=True)
def _clear_runtime_config() -> Iterator[None]:
    """The runtime config cache is module-level, so one test's override would
    reach the next."""
    from app.runtime_config import store

    store._applied.clear()
    store._logged.clear()
    yield
    store._applied.clear()
    store._logged.clear()


@pytest.fixture
def override_runtime_value() -> Callable[[str, Any], None]:
    """Factory: make `runtime_value(key)` return `value` (in JSON form) for this
    test. Raises the registry validator's ValueError on a value a save would reject."""
    from app.runtime_config import store

    def _override(key: str, value: Any) -> None:
        store._applied[key] = RUNTIME_VALUES[key].checked(value)

    return _override


LIMIT_KEY = "testing.limit"


def _check_limit(value: Any) -> None:
    if not isinstance(value, int) or value < 1:
        raise ValueError("must be a whole number above 0")


@pytest.fixture
def limit_value(monkeypatch) -> RuntimeValue:
    """Registers the tunable `testing.limit`: an int above 0, repo default 5."""
    entry = RuntimeValue(
        key=LIMIT_KEY,
        area="testing",
        label="Limit",
        kind=RUNTIME_KIND_TUNABLE,
        type="number",
        validate=_check_limit,
        parse=int,
        default=5,
    )
    monkeypatch.setitem(RUNTIME_VALUES, LIMIT_KEY, entry)
    return entry


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.get = AsyncMock()
    db.scalar = AsyncMock()
    # Default no-op result for `(await db.scalars(...)).all()` — same
    # plain-list rationale as _execute_result below. Tests that care about
    # hydrated rows override this return value.
    _scalars_result = MagicMock()
    _scalars_result.all.return_value = []
    db.scalars = AsyncMock(return_value=_scalars_result)
    db.execute = AsyncMock()
    # Default no-op result for load_user_signals()'s `(await db.execute(...)).all()` —
    # an explicit MagicMock (not the auto-AsyncMock child unittest.mock would give an
    # AsyncMock's attributes) so `.all()` returns a plain list, not an unawaited
    # coroutine. Tests that care about hydrated my_signal override this return value.
    _execute_result = MagicMock()
    _execute_result.all.return_value = []
    # Also covers resolve_open_reports()'s `(await db.execute(...)).scalars().all()`
    # (an UPDATE...RETURNING) — defaults to no resolved rows; tests that care
    # override this return value.
    _execute_result.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))
    db.execute.return_value = _execute_result
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.refresh = AsyncMock()
    return db


@pytest.fixture
def make_user():
    def _factory(
        user_id: int = 1,
        locale: str = DEFAULT_USER_LOCALE,
        opt_in: bool = True,
        email_verified: bool = True,
    ) -> MagicMock:
        u = MagicMock()
        u.id = user_id
        u.email = "test@example.com"
        u.locale = locale
        u.home_city = DEFAULT_USER_CITY
        u.email_digest_opt_in = opt_in
        u.email_ad_consent = False
        u.email_ad_consent_version = None
        u.email_verified = email_verified
        u.created_at = MagicMock()
        u.created_at.isoformat.return_value = "2026-05-13T06:00:00+00:00"
        return u

    return _factory


def session_factory(db):
    """A callable standing in for `AsyncSessionLocal` that yields `db` from an
    async context manager, matching `async with AsyncSessionLocal() as db:`.
    Shared by every test module that monkeypatches a module-level
    `AsyncSessionLocal` binding rather than overriding the `get_db` dependency."""

    @asynccontextmanager
    async def _ctx():
        yield db

    return MagicMock(side_effect=lambda: _ctx())


def added_rows(db: MagicMock) -> list[Any]:
    """What the code under test passed to ``mock_db.add``, in order."""
    return [call.args[0] for call in db.add.call_args_list]


def load_migration(filename: str) -> ModuleType:
    """Import one alembic/versions file, whose name is not a module name."""
    path = Path(__file__).parents[1] / "alembic" / "versions" / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def degraded_records(caplog) -> list[logging.LogRecord]:
    """The captured ``job_degraded`` lines. The literal is the value the Axiom
    "Scheduled job failed" monitor queries (#733)."""
    return [r for r in caplog.records if getattr(r, "event", None) == "job_degraded"]


def deadlock_error() -> DBAPIError:
    """The ``DBAPIError`` SQLAlchemy raises when Postgres aborts a transaction
    as a deadlock victim: the asyncpg dialect copies the SQLSTATE onto ``.orig``."""
    orig = Exception("deadlock detected")
    orig.sqlstate = PG_SQLSTATE_DEADLOCK_DETECTED  # type: ignore[attr-defined]
    return DBAPIError("UPDATE events", {}, orig)


@pytest.fixture
def patch_client(monkeypatch):
    """Factory: patch `module`'s httpx.AsyncClient so `async with AsyncClient(...)
    as client` yields a mock whose `.post` is an AsyncMock returning `resp`.
    Returns that post mock. Shared by every outbound-HTTP email sender test
    (auth magic link, contact, report notify/reporter, claim resolution) — each patches the shared
    module's httpx binding, so the module is a required argument."""

    def _factory(module, resp):
        post = AsyncMock(return_value=resp)

        @asynccontextmanager
        async def _ctx(*args, **kwargs):
            client = MagicMock()
            client.post = post
            yield client

        monkeypatch.setattr(module.httpx, "AsyncClient", MagicMock(side_effect=_ctx))
        return post

    return _factory


@pytest.fixture
def admin_notice_post(patch_client, monkeypatch):
    """The mock Resend `.post` with sending configured and admin notices going to
    owner@radar.example."""
    from app.config import settings
    from app.email import resend

    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_key")
    monkeypatch.setattr(settings, "CONTACT_TO_ADDRESS", "owner@radar.example")
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://radar.example")
    return patch_client(resend, MagicMock(status_code=httpx.codes.OK, text="ok"))


@pytest.fixture
def make_organizer():
    def _factory(
        organizer_id: int = 1,
        locale: str = DEFAULT_USER_LOCALE,
        session_token_version: int = 1,
        verified: bool = False,
        name: str | None = None,
    ) -> MagicMock:
        o = MagicMock()
        o.id = organizer_id
        o.email = "organizer@example.com"
        o.locale = locale
        o.session_token_version = session_token_version
        o.verified = verified
        o.name = name
        o.created_at = MagicMock()
        o.created_at.isoformat.return_value = "2026-05-13T06:00:00+00:00"
        return o

    return _factory


def build_event(
    event_id: int = 10,
    title: str = "Test Event",
    starts_at: datetime | None = None,
    venue_name: str | None = "Test Venue",
    venue_address: str | None = "Test Street 1",
    venue_id: int | None = None,
    venue: MagicMock | None = None,
    lat: float | None = TALLINN_CENTER_LAT,
    lng: float | None = TALLINN_CENTER_LNG,
    price_min: float | None = None,
    status: str = "published",
    description_orig: str = "A test event",
    why_go: list[str] | None = None,
    why_go_localized: dict | None = None,
    image_url: str | None = None,
    submitted_by_organizer_id: int | None = None,
    **overrides: Any,
) -> MagicMock:
    """Plain-function form of the ``make_event`` fixture, importable by test
    modules that build events outside a fixture. ``overrides`` are set as
    attributes after construction."""
    if starts_at is None:
        starts_at = datetime(2026, 5, 15, 18, 0, 0, tzinfo=timezone.utc)
    e = MagicMock()
    e.id = event_id
    e.slug = f"test-event-{event_id}"
    e.title_orig = title
    e.description_orig = description_orig
    e.title_localized = None
    e.description_localized = None
    e.important_info_localized = None
    e.important_info = None
    e.starts_at = starts_at
    e.ends_at = None
    e.venue_name = venue_name
    e.venue_address = venue_address
    e.venue_id = venue_id
    e.venue = venue
    e.lat = lat
    e.lng = lng
    e.url = "https://example.com"
    e.image_url = image_url
    e.price_min = price_min
    e.price_max = None
    e.currency = DEFAULT_CURRENCY
    e.price_hint = None
    e.status = status
    e.is_explicit = False
    e.is_non_event = False
    e.is_out_of_area = False
    e.has_free_tier = False
    e.dedup_group_id = None
    e.submitted_by_organizer_id = submitted_by_organizer_id
    e.created_at = MagicMock()
    e.created_at.isoformat.return_value = "2026-05-13T06:00:00+00:00"

    if why_go is not None or why_go_localized is not None:
        cl = MagicMock()
        cl.categories = ["music"]
        cl.vibes = ["underground"]
        cl.quality_score = 0.8
        cl.why_go_bullets = why_go or []
        cl.why_go_localized = why_go_localized
        cl.language_detected = DEFAULT_USER_LOCALE
        e.classification = cl
    else:
        cl = MagicMock()
        cl.categories = ["music"]
        cl.vibes = ["underground"]
        cl.quality_score = 0.8
        cl.why_go_bullets = ["Great DJs", "Intimate venue", "All night long"]
        cl.why_go_localized = None
        cl.language_detected = DEFAULT_USER_LOCALE
        e.classification = cl
    for key, value in overrides.items():
        setattr(e, key, value)
    return e


@pytest.fixture
def make_event():
    return build_event


def build_venue(
    venue_id: int = 1,
    name: str = "Saved Venue",
    name_en: str | None = None,
    name_ru: str | None = None,
    address: str | None = "Saved Street 1",
    lat: float | None = TALLINN_CENTER_LAT,
    lng: float | None = TALLINN_CENTER_LNG,
    **overrides: Any,
) -> MagicMock:
    """Plain-function form of the ``make_venue`` fixture. ``overrides`` are set
    as attributes after construction."""
    v = MagicMock()
    v.id = venue_id
    v.name = name
    v.name_en = name_en
    v.name_ru = name_ru
    v.address = address
    v.lat = lat
    v.lng = lng
    for key, value in overrides.items():
        setattr(v, key, value)
    return v


@pytest.fixture
def make_venue():
    return build_venue


@pytest.fixture
def make_report():
    def _factory(
        report_id: int = 1,
        user_id: int = 1,
        event_id: int = 10,
        reason: str = "spam_or_scam",
        is_illegal_allegation: bool = False,
        detail: str | None = None,
        status: str = "open",
    ) -> MagicMock:
        r = MagicMock()
        r.id = report_id
        r.user_id = user_id
        r.event_id = event_id
        r.reason = reason
        r.is_illegal_allegation = is_illegal_allegation
        r.detail = detail
        r.status = status
        r.resolution_note = None
        r.created_at = datetime(2026, 5, 13, 6, 0, 0, tzinfo=timezone.utc)
        r.resolved_at = None
        return r

    return _factory


@pytest.fixture
def make_request():
    """Factory for a real starlette Request — slowapi's @limiter.limit requires an
    actual Request instance (isinstance check), not a MagicMock. Shared across
    router tests that call a rate-limited endpoint function directly."""

    def _factory(
        accept_language: str = "",
        method: str = "GET",
        path: str = "/",
    ) -> Request:
        headers = (
            [(b"accept-language", accept_language.encode())] if accept_language else []
        )
        return Request({
            "type": "http",
            "method": method,
            "path": path,
            "query_string": b"",
            "headers": headers,
            "client": ("127.0.0.1", 9999),
        })

    return _factory


def assert_hardened_cookie(
    set_cookie: str, *, name: str, path: str, cleared: bool = False
) -> None:
    """Assert a Set-Cookie header carries the full hardened attribute set
    (HttpOnly, Secure, SameSite=strict, Path) — shared by every auth-router
    test asserting a session/organizer_session cookie (set or cleared)."""
    assert f"{name}=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Secure" in set_cookie
    assert "SameSite=strict" in set_cookie
    assert f"Path={path}" in set_cookie
    if cleared:
        assert "Max-Age=0" in set_cookie


# --- Real Postgres ------------------------------------------------------------
# For SQL-shaped behaviour a mock can't show: locks, constraints, and the
# fixed query counts that "Batch jobs bulk-load" asks for. Skips when no
# migrated database is reachable (`scratch-test.sh --no-db`).


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        pytest.skip("DATABASE_URL not set")
    eng = create_async_engine(url)
    try:
        async with eng.connect() as conn:
            ok = await conn.scalar(text("SELECT to_regclass('public.alembic_version')"))
    except Exception:
        await eng.dispose()
        pytest.skip("Postgres unreachable")
    if not ok:
        await eng.dispose()
        pytest.skip("DB not migrated")
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session inside an outer transaction that is rolled back, so nothing a
    test writes (commits included) survives it."""
    async with engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()


@asynccontextmanager
async def router_client(
    db: AsyncSession,
    *routers: APIRouter,
    overrides: dict[Callable[..., Any], Callable[..., Any]] | None = None,
) -> AsyncIterator[AsyncClient]:
    """A client for an app with only `routers`, which reads and writes through `db`.
    `overrides` replaces other dependencies, such as the signed-in user."""
    app = FastAPI()
    for router in routers:
        app.include_router(router)
    app.dependency_overrides = {get_db: lambda: db, **(overrides or {})}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


def git_in(repo: Path, *args: str) -> None:
    """Run git in a test's throwaway repo, without this machine's hooks or identity."""
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", *identity, *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@contextmanager
def count_statements(db: AsyncSession) -> Iterator[list[str]]:
    """Collect every SQL statement run on `db`'s engine inside the block, from
    any session. A fixed-query-count test runs the job at two sizes and
    compares `len()` of the two lists. Savepoint statements are the `db`
    fixture's transaction plumbing, not queries, so they are left out."""
    statements: list[str] = []

    def tap(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        if (
            not statement
            .lstrip()
            .upper()
            .startswith(("SAVEPOINT", "RELEASE", "ROLLBACK"))
        ):
            statements.append(statement)

    sync_engine = db.bind.sync_engine
    sa_event.listen(sync_engine, "before_cursor_execute", tap)
    try:
        yield statements
    finally:
        sa_event.remove(sync_engine, "before_cursor_execute", tap)


# Rows for real-Postgres tests. Dates sit in 2090 so rows left in a shared dev
# database never touch live windows, caps or feeds.
_factory_counter = itertools.count(1)


def at_tallinn(
    y: int, m: int, d: int, hh: int = 12, mm: int = 0, ss: int = 0
) -> datetime:
    return datetime(y, m, d, hh, mm, ss, tzinfo=TALLINN_TZ)


EVENT_START = at_tallinn(2090, 2, 1, 19)
EVENT_END = at_tallinn(2090, 2, 28, 22)


class Factory:
    """Flushed rows on the `db` session: organizers, venues, events, listings,
    claims, Promotions.

    Commit before testing a rollback or a failed write: a row that was only flushed
    is detached by it, not expired as in production, so reading the row still works.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.db = session

    async def organizer(self, name: str | None = "Acme Events") -> Organizer:
        n = next(_factory_counter)
        org = Organizer(email=f"factory-{n}-{os.getpid()}@example.com", name=name)
        self.db.add(org)
        await self.db.flush()
        return org

    async def venue(self, organizer: Organizer, name: str = "Kultuurikatel") -> Venue:
        venue = Venue(organizer_id=organizer.id, name=name)
        self.db.add(venue)
        await self.db.flush()
        return venue

    async def event(
        self,
        *,
        submitted_by: Organizer | None = None,
        starts_at: datetime = EVENT_START,
        ends_at: datetime | None = EVENT_END,
        title: str = "Promo Show",
        venue_name: str | None = None,
        status: str = "published",
        **kw: Any,
    ) -> Event:
        """`title` gets a unique suffix; pass `title_orig` for an exact title
        (several dates of one series)."""
        n = next(_factory_counter)
        ev = Event(
            slug=f"factory-{n}-{os.getpid()}",
            title_orig=kw.pop("title_orig", f"{title} {n}"),
            starts_at=starts_at,
            ends_at=ends_at,
            venue_name=venue_name or f"Hall {n}",
            status=status,
            submitted_by_organizer_id=submitted_by.id if submitted_by else None,
            **kw,
        )
        self.db.add(ev)
        await self.db.flush()
        await self.db.refresh(ev)  # series_key is trigger-maintained
        return ev

    async def source(self, slug: str | None = None) -> Source:
        """The Source with `slug`, created if missing; with no slug, a new one."""
        if slug is not None:
            found = await self.db.scalar(select(Source).where(Source.slug == slug))
            if found is not None:
                return found
        else:
            slug = f"factory-src-{next(_factory_counter)}-{os.getpid()}"
        source = Source(slug=slug, kind="html", config={})
        self.db.add(source)
        await self.db.flush()
        return source

    async def listing(
        self,
        event: Event,
        source: Source | str | None = None,
        *,
        publisher: Publisher | None = None,
    ) -> EventSource:
        """List `event` under a Source (a slug names one, created if missing)."""
        if not isinstance(source, Source):
            source = await self.source(source)
        row = EventSource(
            event_id=event.id,
            source_id=source.id,
            publisher_id=publisher.id if publisher else None,
        )
        self.db.add(row)
        await self.db.flush()
        return row

    async def promotion(
        self,
        event: Event,
        organizer: Organizer,
        *,
        start: date,
        end: date,
        status: str = PROMOTION_STATUS_PAID,
        **kw: Any,
    ) -> Promotion:
        """A Promotion over the inclusive `start`..`end` window; `kw` sets any
        other column (`net_price_cents`, `paid_at`, `is_complimentary`...)."""
        fields: dict[str, Any] = dict(
            event_id=event.id,
            organizer_id=organizer.id,
            status=status,
            start_date=start,
            end_date=end,
            days=(end - start).days + 1,
            net_price_cents=0,
            vat_rate_percent=24,
            advertiser_legal_name=f"{organizer.name} OÜ",
            advertiser_registry_code="12345678",
        )
        fields.update(kw)
        promotion = Promotion(**fields)
        self.db.add(promotion)
        await self.db.flush()
        return promotion

    async def publisher_claim(
        self,
        event: Event,
        organizer: Organizer,
        *,
        dormant: bool = False,
        status: str = CLAIM_STATUS_APPROVED,
    ) -> Claim:
        n = next(_factory_counter)
        source = await self.source()
        pub = Publisher(source_id=source.id, external_id=str(n), name=f"Pub {n}")
        self.db.add(pub)
        await self.db.flush()
        await self.listing(event, source, publisher=pub)
        claim = Claim(
            organizer_id=organizer.id,
            kind=CLAIM_KIND_PUBLISHER,
            publisher_id=pub.id,
            status=status,
            proof_token="tok",
            dormant=dormant,
        )
        self.db.add(claim)
        await self.db.flush()
        return claim

    async def series_claim(
        self,
        event: Event,
        organizer: Organizer,
        *,
        dormant: bool = False,
        status: str = CLAIM_STATUS_APPROVED,
    ) -> Claim:
        claim = Claim(
            organizer_id=organizer.id,
            kind=CLAIM_KIND_SERIES,
            event_series_key=event.series_key,
            status=status,
            proof_token="tok",
            justification="mine",
            dormant=dormant,
        )
        self.db.add(claim)
        await self.db.flush()
        return claim


@pytest.fixture
def make(db: AsyncSession) -> Factory:
    return Factory(db)
