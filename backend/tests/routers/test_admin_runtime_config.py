"""Writes to runtime config over the admin API: the TOTP step-up, the audit
trail, lost updates, history and orphaned overrides."""

import http
import logging
import re
import time
from typing import Any

import pyotp
import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import totp
from app.auth.dependencies import get_current_admin
from app.constants.auth import ADMIN_AUTH_MAX_FAILURES
from app.llm import router
from app.models.audit import AdminAction
from app.models.runtime_config import RuntimeOverride
from app.routers import admin_auth, admin_runtime_config
from app.runtime_config.store import runtime_value
from tests.conftest import LIMIT_KEY, session_factory
from tests.routers.conftest import patch_admin_settings

NAME = "operator.name"
CODE = "operator.registry_code"
FIENTA = "sources.fienta.enabled"
KUMU_SELECTORS = "selectors.kumu"
VENUE_PROMPT = "prompts.venue_extract"
DEDUP_PROMPT = "prompts.dedup"
CHAIN = "llm.provider_order"
GROQ = "llm.provider.groq"
WEIGHTS = "ranking.score_weights"
DECAY = "ranking.recency_decay_days"
CAPS = "ranking.daily5_category_caps"
FORYOU = "ranking.foryou_min_affinity"
SECRET = pyotp.random_base32()


class Console:
    """The admin console's calls, made as a signed-in admin."""

    def __init__(self, client: AsyncClient) -> None:
        self.client = client

    @staticmethod
    def code(steps_ahead: int = 0) -> str:
        authenticator = pyotp.TOTP(SECRET)
        return authenticator.at(int(time.time()) + steps_ahead * authenticator.interval)

    @staticmethod
    def forget_used_codes() -> None:
        """Stands in for waiting 30 seconds for the next code."""
        totp._last_accepted_step = None

    async def put(
        self, key: str, value: Any, expected: str | None = None, **kw: Any
    ) -> Response:
        return await self.client.put(
            f"/admin/runtime-config/{key}",
            json={"value": value, "expected_updated_at": expected, **kw},
        )

    async def delete(self, key: str, expected: str | None, **kw: Any) -> Response:
        return await self.client.request(
            "DELETE",
            f"/admin/runtime-config/{key}",
            json={"expected_updated_at": expected, **kw},
        )

    async def save(self, key: str, value: Any, expected: str | None = None) -> dict:
        """A save that must succeed. Returns the row as the console now shows it."""
        self.forget_used_codes()
        resp = await self.put(key, value, expected, totp_code=self.code())
        assert resp.status_code == http.HTTPStatus.OK, resp.text
        return resp.json()

    async def row(self, key: str) -> dict[str, Any]:
        body = (await self.client.get("/admin/runtime-config")).json()
        return next(v for v in body["values"] if v["key"] == key)

    async def history(self, key: str) -> list[dict[str, Any]]:
        resp = await self.client.get(f"/admin/runtime-config/{key}/history")
        assert resp.status_code == http.HTTPStatus.OK
        return resp.json()["history"]


@pytest_asyncio.fixture
async def console(db: AsyncSession, admin_app: FastAPI, monkeypatch):
    admin_app.include_router(admin_auth.router)
    admin_app.dependency_overrides[get_current_admin] = lambda: None
    monkeypatch.setattr(admin_runtime_config, "AsyncSessionLocal", session_factory(db))
    with patch_admin_settings() as settings:
        settings.ADMIN_USERNAME = "realadmin"
        settings.ADMIN_PASSWORD = "s3cret"
        settings.ADMIN_TOTP_SECRET = SECRET
        settings.APP_ENV = "production"
        settings.ALLOW_INSECURE_DEV = False
        monkeypatch.setattr(admin_auth, "settings", settings)
        async with AsyncClient(
            transport=ASGITransport(app=admin_app), base_url="http://test"
        ) as client:
            yield Console(client)


async def _audit(db: AsyncSession) -> list[AdminAction]:
    rows = await db.scalars(
        select(AdminAction)
        .where(AdminAction.action.startswith("runtime_value."))
        .order_by(AdminAction.id)
    )
    return list(rows.all())


async def test_a_fresh_code_supplies_the_value(db, console):
    resp = await console.put(NAME, "Näide OÜ", totp_code=console.code())
    assert resp.status_code == http.HTTPStatus.OK
    assert resp.json()["state"] == "supplied"
    assert resp.json()["value"] == "Näide OÜ"
    # Readable at once: the cache reloads with the write.
    assert runtime_value(NAME) == "Näide OÜ"
    assert await console.row(NAME) == resp.json()
    [audit] = await _audit(db)
    assert (audit.action, audit.target) == ("runtime_value.set", NAME)
    assert audit.result == {"old": None, "new": "Näide OÜ", "default_hash": None}


@pytest.mark.parametrize("code", [{}, {"totp_code": None}, {"totp_code": "000"}])
async def test_a_missing_or_wrong_code_stores_nothing(db, console, code):
    resp = await console.put(NAME, "Näide OÜ", **code)
    # Not a 401: the console would take that for an expired session.
    assert resp.status_code == http.HTTPStatus.FORBIDDEN
    assert (await console.row(NAME))["state"] == "not_supplied"
    assert runtime_value(NAME) is None
    assert await _audit(db) == []


async def test_the_code_used_to_sign_in_is_rejected(db, console):
    code = console.code()
    login = await console.client.post(
        "/admin/auth/login",
        json={"username": "realadmin", "password": "s3cret", "totp_code": code},
    )
    assert login.status_code == http.HTTPStatus.OK
    resp = await console.put(NAME, "Näide OÜ", totp_code=code)
    assert resp.status_code == http.HTTPStatus.FORBIDDEN
    assert await _audit(db) == []
    # The next code works.
    resp = await console.put(NAME, "Näide OÜ", totp_code=console.code(1))
    assert resp.status_code == http.HTTPStatus.OK


async def test_a_code_saves_only_once(console):
    code = console.code()
    assert (
        await console.put(NAME, "Näide OÜ", totp_code=code)
    ).status_code == http.HTTPStatus.OK
    resp = await console.put(CODE, "12345678", totp_code=code)
    assert resp.status_code == http.HTTPStatus.FORBIDDEN


async def test_guessing_codes_locks_the_client_out(console):
    for _ in range(ADMIN_AUTH_MAX_FAILURES):
        resp = await console.put(NAME, "Näide OÜ", totp_code="000")
        assert resp.status_code == http.HTTPStatus.FORBIDDEN
    resp = await console.put(NAME, "Näide OÜ", totp_code=console.code())
    assert resp.status_code == http.HTTPStatus.TOO_MANY_REQUESTS
    assert (await console.row(NAME))["state"] == "not_supplied"


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        (NAME, "", "Registered name must not be empty"),
        (NAME, None, "Registered name must be text"),
        (CODE, "1234", "Registry code must be 8 digits"),
    ],
)
async def test_an_invalid_value_is_refused_and_keeps_the_code_usable(
    db, console, key, value, message
):
    code = console.code()
    resp = await console.put(key, value, totp_code=code)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == message
    assert await _audit(db) == []
    resp = await console.put(CODE, "12345678", totp_code=code)
    assert resp.status_code == http.HTTPStatus.OK


async def test_an_undefined_key_is_not_found(console):
    resp = await console.put("retired.thing", 1, totp_code=console.code())
    assert resp.status_code == http.HTTPStatus.NOT_FOUND
    resp = await console.delete("retired.thing", None, totp_code=console.code())
    assert resp.status_code == http.HTTPStatus.NOT_FOUND


async def test_clear_removes_the_value(db, console):
    saved = await console.save(NAME, "Näide OÜ")
    resp = await console.delete(NAME, saved["updated_at"])
    assert resp.status_code == http.HTTPStatus.FORBIDDEN
    assert runtime_value(NAME) == "Näide OÜ"

    resp = await console.delete(NAME, saved["updated_at"], totp_code=console.code(1))
    assert resp.status_code == http.HTTPStatus.NO_CONTENT
    assert runtime_value(NAME) is None
    assert (await console.row(NAME))["state"] == "not_supplied"
    _, cleared = await _audit(db)
    assert (cleared.action, cleared.target) == ("runtime_value.reset", NAME)
    assert cleared.result == {"old": "Näide OÜ", "new": None, "default_hash": None}


async def test_clearing_a_value_nobody_supplied_is_not_found(db, console):
    resp = await console.delete(NAME, None, totp_code=console.code())
    assert resp.status_code == http.HTTPStatus.NOT_FOUND
    assert await _audit(db) == []


async def test_a_write_over_someone_elses_change_is_refused(db, console):
    first = await console.save(NAME, "Näide OÜ")
    second = await console.save(NAME, "Teine OÜ", first["updated_at"])
    assert second["updated_at"] != first["updated_at"]
    console.forget_used_codes()
    code = console.code()

    for resp in (
        await console.put(NAME, "Kolmas OÜ", first["updated_at"], totp_code=code),
        await console.put(NAME, "Kolmas OÜ", None, totp_code=code),
        await console.delete(NAME, first["updated_at"], totp_code=code),
    ):
        assert resp.status_code == http.HTTPStatus.CONFLICT
        assert resp.json()["detail"]["current"] == {
            "value": "Teine OÜ",
            "updated_at": second["updated_at"],
        }
    assert runtime_value(NAME) == "Teine OÜ"
    assert len(await _audit(db)) == 2

    # The refusals left the code unused.
    resp = await console.put(NAME, "Kolmas OÜ", second["updated_at"], totp_code=code)
    assert resp.status_code == http.HTTPStatus.OK


async def test_a_write_over_a_cleared_value_is_refused(console):
    saved = await console.save(NAME, "Näide OÜ")
    await console.delete(NAME, saved["updated_at"], totp_code=console.code(1))
    console.forget_used_codes()
    for resp in (
        await console.put(
            NAME, "Teine OÜ", saved["updated_at"], totp_code=console.code()
        ),
        await console.delete(NAME, saved["updated_at"], totp_code=console.code()),
    ):
        assert resp.status_code == http.HTTPStatus.CONFLICT
        assert resp.json()["detail"]["current"] == {"value": None, "updated_at": None}


async def test_history_lists_every_change_newest_first(console):
    first = await console.save(NAME, "Näide OÜ")
    second = await console.save(NAME, "Teine OÜ", first["updated_at"])
    console.forget_used_codes()
    await console.delete(NAME, second["updated_at"], totp_code=console.code())
    await console.save(CODE, "12345678")

    history = await console.history(NAME)
    assert [(h["old"], h["new"]) for h in history] == [
        ("Teine OÜ", None),
        ("Näide OÜ", "Teine OÜ"),
        (None, "Näide OÜ"),
    ]
    assert all(h["created_at"] for h in history)
    assert len({h["id"] for h in history}) == 3
    assert await console.history("operator.seat") == []


async def test_deleting_an_orphaned_override_needs_no_code(db, console):
    db.add(RuntimeOverride(key="retired.thing", value={"a": 1}, default_hash="abc"))
    await db.commit()
    body = (await console.client.get("/admin/runtime-config")).json()
    [orphan] = body["orphaned"]

    resp = await console.delete("retired.thing", orphan["updated_at"])
    assert resp.status_code == http.HTTPStatus.NO_CONTENT
    body = (await console.client.get("/admin/runtime-config")).json()
    assert body["orphaned"] == []
    [audit] = await _audit(db)
    assert (audit.action, audit.target) == ("runtime_value.delete", "retired.thing")
    assert audit.result == {"old": {"a": 1}, "new": None, "default_hash": "abc"}


async def test_a_tunable_saves_with_no_code(db, console):
    resp = await console.put(FIENTA, False)
    assert resp.status_code == http.HTTPStatus.OK
    assert (resp.json()["state"], resp.json()["value"]) == ("override", False)
    assert runtime_value(FIENTA) is False
    assert await console.row(FIENTA) == resp.json()
    [audit] = await _audit(db)
    assert (audit.action, audit.target) == ("runtime_value.set", FIENTA)
    assert (audit.result["old"], audit.result["new"]) == (None, False)
    assert audit.result["default_hash"]


async def test_saving_the_repo_default_removes_the_override(db, console):
    saved = (await console.put(FIENTA, False)).json()
    resp = await console.put(FIENTA, True, saved["updated_at"])
    assert resp.status_code == http.HTTPStatus.OK
    row = resp.json()
    assert (row["state"], row["value"]) == ("repo_default", True)
    assert (row["override"], row["updated_at"]) == (None, None)
    assert runtime_value(FIENTA) is True
    assert await console.row(FIENTA) == row
    _, reset = await _audit(db)
    assert (reset.action, reset.target) == ("runtime_value.reset", FIENTA)
    assert (reset.result["old"], reset.result["new"]) == (False, None)


async def test_saving_the_repo_default_over_nothing_changes_nothing(db, console):
    resp = await console.put(FIENTA, True)
    assert resp.status_code == http.HTTPStatus.OK
    assert resp.json()["state"] == "repo_default"
    assert await _audit(db) == []


async def test_reset_to_default_needs_no_code(db, console):
    saved = (await console.put(FIENTA, False)).json()
    resp = await console.delete(FIENTA, saved["updated_at"])
    assert resp.status_code == http.HTTPStatus.NO_CONTENT
    assert runtime_value(FIENTA) is True
    assert (await console.row(FIENTA))["state"] == "repo_default"
    assert [a.action for a in await _audit(db)] == [
        "runtime_value.set",
        "runtime_value.reset",
    ]


async def test_keeping_a_stale_override_writes_it_against_the_new_default(
    db, console, limit_value
):
    db.add(
        RuntimeOverride(
            key=LIMIT_KEY, value=9, default_hash="old-hash", default_value=3
        )
    )
    await db.commit()
    stale = await console.row(LIMIT_KEY)
    assert (stale["state"], stale["written_against"]) == ("stale", 3)

    resp = await console.put(LIMIT_KEY, 9, stale["updated_at"])
    assert resp.status_code == http.HTTPStatus.OK
    assert (resp.json()["state"], resp.json()["value"]) == ("override", 9)
    assert resp.json()["written_against"] is None


@pytest.mark.parametrize("value", [None, 0, "off"])
async def test_a_source_switch_takes_only_on_or_off(db, console, value):
    resp = await console.put(FIENTA, value)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == "Fienta must be on or off"
    assert await _audit(db) == []


async def test_a_sources_selectors_are_one_value_with_a_field_for_each(console):
    row = await console.row(KUMU_SELECTORS)
    assert (row["area"], row["label"], row["type"]) == (
        "selectors",
        "Kumu",
        "selectors",
    )
    assert row["default"]["title"] == "h2.card__header-title"
    # In the order the form shows them, whatever order the store returns.
    assert [f["name"] for f in row["fields"]] == list(row["default"])
    title, image = (
        next(f for f in row["fields"] if f["name"] == name)
        for name in ("title", "image")
    )
    assert title == {
        "name": "title",
        "label": "Title",
        "required": True,
        "choices": [],
    }
    assert image["required"] is False


async def test_a_value_that_is_not_an_object_has_no_fields(console):
    assert (await console.row(NAME))["fields"] == []


async def test_fixed_selectors_save_and_apply_at_once(console):
    default = (await console.row(KUMU_SELECTORS))["default"]
    fixed = {**default, "title": "h3.new-title", "image": ""}
    resp = await console.put(KUMU_SELECTORS, fixed)
    assert resp.status_code == http.HTTPStatus.OK
    assert (resp.json()["state"], resp.json()["value"]) == ("override", fixed)
    selectors = runtime_value(KUMU_SELECTORS)
    assert (selectors.title, selectors.image) == ("h3.new-title", "")
    assert selectors.card == default["card"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"title": "h2["}, "Kumu Title is not a valid CSS selector"),
        ({"image": "img >"}, "Kumu Image is not a valid CSS selector"),
        # Valid CSS, but it names nothing the scraper could read.
        ({"title": "h2::before"}, "Kumu Title is not a valid CSS selector"),
        ({"title": ""}, "Kumu Title must not be empty"),
        ({"title": " "}, "Kumu Title must not start or end with a space"),
        ({"image": "img "}, "Kumu Image must not start or end with a space"),
        ({"title": None}, "Kumu Title must be text"),
        ({"colour": "b"}, "Kumu must hold exactly the selectors of its form"),
    ],
)
async def test_selectors_the_scraper_cannot_use_are_refused(
    db, console, change, message
):
    default = (await console.row(KUMU_SELECTORS))["default"]
    resp = await console.put(KUMU_SELECTORS, {**default, **change})
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == message
    assert await _audit(db) == []


@pytest.mark.parametrize("value", [None, "h2", [], {}, {"title": "h2"}])
async def test_selectors_of_the_wrong_shape_are_refused(console, value):
    resp = await console.put(KUMU_SELECTORS, value)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == "Kumu must hold exactly the selectors of its form"


async def test_each_llm_task_has_a_prompt(console):
    body = (await console.client.get("/admin/runtime-config")).json()
    prompts = [v for v in body["values"] if v["area"] == "prompts"]
    assert [(v["key"], v["label"]) for v in prompts] == [
        ("prompts.classify", "Classify prompt"),
        ("prompts.dedup", "Dedup prompt"),
        ("prompts.venue_extract", "Venue extract prompt"),
        ("prompts.newsletter_extract", "Newsletter extract prompt"),
        ("prompts.promo_restriction", "Promotion restriction prompt"),
    ]
    assert {(v["type"], v["state"]) for v in prompts} == {("long_text", "repo_default")}


async def test_a_fixed_prompt_saves_and_applies_at_once(console):
    fixed = 'Split <venue>\n{venue}\n</venue> into {{"venue_name": null}}'
    resp = await console.put(VENUE_PROMPT, fixed)
    assert resp.status_code == http.HTTPStatus.OK
    assert (resp.json()["state"], resp.json()["value"]) == ("override", fixed)
    assert runtime_value(VENUE_PROMPT) == fixed


_ONLY_VENUE = (
    "may have only {venue} in braces: write {{ and }} for braces the model should see"
)
_WRAPPED_VENUE = "must keep {venue} directly inside <venue>…</venue>"


@pytest.mark.parametrize(
    ("prompt", "message"),
    [
        ("Split the venue.", "must contain {venue}"),
        # Escaped braces are plain text to the model, not a placeholder.
        ("<venue>{{venue}}</venue>", "must contain {venue}"),
        ("<venue>{venue}</venue> {title}", _ONLY_VENUE),
        ("<venue>{venue}</venue> {}", _ONLY_VENUE),
        ("<venue>{venue.name}</venue>", _ONLY_VENUE),
        ("<venue>{venue!r}</venue>", _ONLY_VENUE),
        ("<venue>{venue:.5}</venue>", _ONLY_VENUE),
        # JSON pasted as it is.
        ('<venue>{venue}</venue> {"venue_name": null}', _ONLY_VENUE),
        ("<venue>{venue}</venue> {", _ONLY_VENUE),
        ("<venue>{venue}</venue> }", _ONLY_VENUE),
        ("{venue}", _WRAPPED_VENUE),
        ("<venue>{venue}", _WRAPPED_VENUE),
        # The tags are there, but the data is outside them.
        ("<venue></venue> {venue}", _WRAPPED_VENUE),
        # So is one of its two uses.
        ("{venue}: <venue>{venue}</venue>", _WRAPPED_VENUE),
        (None, "must be text"),
        ({"text": "{venue}"}, "must be text"),
    ],
)
async def test_a_prompt_that_breaks_its_task_is_refused(db, console, prompt, message):
    resp = await console.put(VENUE_PROMPT, prompt)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == f"Venue extract prompt {message}"
    assert await _audit(db) == []


@pytest.mark.parametrize("dropped", ["opening", "closing", "both"])
@pytest.mark.parametrize(
    "task",
    ["classify", "dedup", "venue_extract", "newsletter_extract", "promo_restriction"],
)
async def test_no_prompt_can_lose_a_data_tag(console, task, dropped):
    """Each preamble names the tags, which must not count as the tags themselves."""
    key = f"prompts.{task}"
    row = await console.row(key)
    wrappers = list(re.finditer(r"(<(\w+)>\n?)(\{\w+\})(\n?</\2>)", row["default"]))
    assert wrappers
    for wrapper in wrappers:
        opening, tag, field, closing = wrapper.groups()
        kept = {"opening": field + closing, "closing": opening + field, "both": field}
        prompt = row["default"].replace(wrapper.group(), kept[dropped])
        resp = await console.put(key, prompt)
        assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY, (tag, dropped)
        assert f"must keep {field} directly inside <{tag}>" in resp.json()["detail"]


async def test_a_prompt_wraps_only_what_its_default_wraps(console):
    """The dates of a dedup pair come from our own database, not a source."""
    default = (await console.row(DEDUP_PROMPT))["default"]
    resp = await console.put(DEDUP_PROMPT, f"On {{date_a}}:\n{default}")
    assert resp.status_code == http.HTTPStatus.OK
    unwrapped = default.replace("<title_b>{title_b}</title_b>", "{title_b}")
    resp = await console.put(DEDUP_PROMPT, unwrapped, resp.json()["updated_at"])
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == (
        "Dedup prompt must keep {title_b} directly inside <title_b>…</title_b>"
    )


@pytest.fixture
def api_keys(monkeypatch):
    """Factory: set which LLM providers have an API key in this environment."""

    def _set(*, groq: str = "", cloudflare: str = "") -> None:
        monkeypatch.setattr(router.settings, "GROQ_API_KEY", groq)
        monkeypatch.setattr(
            router.settings, "CLOUDFLARE_WORKERS_AI_API_KEY", cloudflare
        )
        monkeypatch.setattr(
            router.settings, "CLOUDFLARE_WORKERS_AI_BASE_URL", "https://cf.test/v1"
        )

    return _set


async def test_the_llm_area_lists_the_chain_then_each_provider(console):
    body = (await console.client.get("/admin/runtime-config")).json()
    rows = [v for v in body["values"] if v["area"] == "llm"]
    assert [(v["key"], v["label"], v["value"]) for v in rows] == [
        (CHAIN, "Provider chain", ["groq", "cloudflare"]),
        (
            GROQ,
            "Groq",
            {
                "model": "openai/gpt-oss-120b",
                "max_tokens": 900,
                "reasoning_effort": "low",
            },
        ),
        (
            "llm.provider.cloudflare",
            "Cloudflare Workers AI",
            {
                "model": "@cf/openai/gpt-oss-120b",
                "max_tokens": 900,
                "reasoning_effort": "low",
            },
        ),
    ]
    # The chain's fields name each provider it may list.
    assert [(f["name"], f["label"]) for f in rows[0]["fields"]] == [
        ("groq", "Groq"),
        ("cloudflare", "Cloudflare Workers AI"),
    ]
    model, max_tokens, effort = rows[1]["fields"]
    assert (model["name"], model["required"], model["choices"]) == ("model", True, [])
    assert (max_tokens["name"], max_tokens["required"]) == ("max_tokens", True)
    assert (effort["name"], effort["required"], effort["choices"]) == (
        "reasoning_effort",
        False,
        ["low", "medium", "high"],
    )


@pytest.mark.parametrize("chain", [["cloudflare", "groq"], ["cloudflare"]])
async def test_a_chain_can_be_reordered_or_lose_a_provider(console, chain):
    resp = await console.put(CHAIN, chain)
    assert resp.status_code == http.HTTPStatus.OK
    assert (resp.json()["state"], resp.json()["value"]) == ("override", chain)
    assert list(runtime_value(CHAIN)) == chain


@pytest.mark.parametrize(
    ("chain", "message"),
    [
        ([], "must list at least one provider"),
        (["groq", "mistral"], "lists a provider Event Radar doesn’t define"),
        (["groq", "groq"], "must list each provider once"),
        (None, "must be a list of providers"),
        ("groq", "must be a list of providers"),
        ({"groq": 1}, "must be a list of providers"),
        ([["groq"]], "must be a list of providers"),
    ],
)
async def test_a_chain_the_router_cannot_follow_is_refused(db, console, chain, message):
    resp = await console.put(CHAIN, chain)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == f"Provider chain {message}"
    assert await _audit(db) == []


async def test_a_chain_with_no_api_key_warns_and_still_saves(console, api_keys):
    api_keys(groq="gsk_test")
    assert (await console.row(CHAIN))["warning"] is None

    resp = await console.put(CHAIN, ["cloudflare"])
    assert resp.status_code == http.HTTPStatus.OK
    assert resp.json()["state"] == "override"
    assert "API key" in resp.json()["warning"]
    assert (await console.row(CHAIN))["warning"] == resp.json()["warning"]

    # One listed provider that can answer is enough.
    api_keys(cloudflare="cfut_test")
    assert (await console.row(CHAIN))["warning"] is None


async def test_only_the_chain_warns_about_api_keys(console, api_keys):
    api_keys()
    body = (await console.client.get("/admin/runtime-config")).json()
    assert [v["key"] for v in body["values"] if v["warning"]] == [CHAIN]


@pytest.mark.parametrize(
    "change",
    [
        {"model": "openai/gpt-oss-20b"},
        {"max_tokens": 1},
        {"max_tokens": 8000},
        {"reasoning_effort": "high"},
        {"reasoning_effort": None},
    ],
)
async def test_a_providers_settings_save_and_apply_at_once(console, change):
    tuned = {**(await console.row(GROQ))["default"], **change}
    resp = await console.put(GROQ, tuned)
    assert resp.status_code == http.HTTPStatus.OK
    assert (resp.json()["state"], resp.json()["value"]) == ("override", tuned)
    applied = runtime_value(GROQ)
    assert {name: getattr(applied, name) for name in tuned} == tuned


_TOKENS = "Max tokens must be a whole number from 1 to 8000"
_FORM = "must hold exactly the settings of its form"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"model": ""}, "Model must not be empty"),
        ({"model": " x"}, "Model must not start or end with a space"),
        ({"model": None}, "Model must be text"),
        # The columns that record it hold no more.
        ({"model": "m" * 101}, "Model must be at most 100 characters"),
        ({"max_tokens": 0}, _TOKENS),
        ({"max_tokens": 8001}, _TOKENS),
        ({"max_tokens": 900.5}, _TOKENS),
        ({"max_tokens": "900"}, _TOKENS),
        ({"max_tokens": True}, _TOKENS),
        ({"max_tokens": None}, _TOKENS),
        (
            {"reasoning_effort": "max"},
            "Reasoning effort must be low, medium, high or left out",
        ),
        (
            {"reasoning_effort": ""},
            "Reasoning effort must be low, medium, high or left out",
        ),
        # No free-form params.
        ({"stream": True}, _FORM),
    ],
)
async def test_provider_settings_out_of_range_are_refused(db, console, change, message):
    default = (await console.row(GROQ))["default"]
    resp = await console.put(GROQ, {**default, **change})
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == f"Groq {message}"
    assert await _audit(db) == []


@pytest.mark.parametrize("value", [None, "groq", [], {}, {"model": "m"}])
async def test_provider_settings_of_the_wrong_shape_are_refused(console, value):
    resp = await console.put(GROQ, value)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == f"Groq {_FORM}"


async def test_the_ranking_area_lists_its_values_and_their_defaults(console):
    body = (await console.client.get("/admin/runtime-config")).json()
    rows = [v for v in body["values"] if v["area"] == "ranking"]
    assert [(v["key"], v["label"], v["value"]) for v in rows] == [
        (
            WEIGHTS,
            "Score weights",
            {
                "affinity": 0.45,
                "recency": 0.20,
                "feedback": 0.20,
                "quality": 0.10,
                "locality": 0.05,
            },
        ),
        (DECAY, "Recency decay", 21),
        (
            CAPS,
            "Daily 5 category caps",
            {"max_per_category": 2, "backfill_max_per_category": 3},
        ),
        (FORYOU, "For-you threshold", 0.4),
    ]
    assert [f["name"] for f in rows[0]["fields"]] == [
        "affinity",
        "recency",
        "feedback",
        "quality",
        "locality",
    ]
    assert [f["name"] for f in rows[2]["fields"]] == [
        "max_per_category",
        "backfill_max_per_category",
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"affinity": 0.35, "recency": 0.25, "feedback": 0.25},
        # As floats these add up to a hair off 1.
        {
            "affinity": 0.69,
            "recency": 0.12,
            "feedback": 0.12,
            "quality": 0.04,
            "locality": 0.03,
        },
        {"affinity": 0.49, "locality": 0.01},
    ],
)
async def test_weights_that_keep_the_disclosed_order_save_and_apply(console, change):
    tuned = {**(await console.row(WEIGHTS))["default"], **change}
    resp = await console.put(WEIGHTS, tuned)
    assert resp.status_code == http.HTTPStatus.OK, resp.text
    assert (resp.json()["state"], resp.json()["value"]) == ("override", tuned)
    applied = runtime_value(WEIGHTS)
    assert {name: getattr(applied, name) for name in tuned} == tuned


_ORDER = (
    "must keep the order the public ranking page gives: Persona affinity, "
    "then Recency and Feedback equally, then Quality, then Locality"
)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"affinity": 0.46}, "must add up to 1"),
        ({"affinity": 0.4501}, "must add up to 1"),
        ({"affinity": -0.1}, "Persona affinity must be a number from 0 to 1"),
        ({"affinity": 1.1}, "Persona affinity must be a number from 0 to 1"),
        ({"quality": "0.1"}, "Quality must be a number from 0 to 1"),
        ({"quality": None}, "Quality must be a number from 0 to 1"),
        ({"quality": True}, "Quality must be a number from 0 to 1"),
        # The signed-out weights divide by 1 - feedback.
        (
            {"affinity": 0, "recency": 0, "feedback": 1, "quality": 0, "locality": 0},
            "Feedback must be less than 1",
        ),
        # Recency and feedback "count equally" on the page.
        ({"recency": 0.21, "feedback": 0.19}, _ORDER),
        ({"affinity": 0.15, "recency": 0.35, "feedback": 0.35}, _ORDER),
        ({"quality": 0.05, "locality": 0.10}, _ORDER),
        # The page says every signal counts for something.
        ({"affinity": 0.5, "locality": 0}, "Locality must be more than 0"),
        # A tie is not an order.
        ({"quality": 0.075, "locality": 0.075}, _ORDER),
        ({"novelty": 0}, "must hold exactly the settings of its form"),
    ],
)
async def test_weights_the_page_would_misstate_are_refused(
    db, console, change, message
):
    default = (await console.row(WEIGHTS))["default"]
    resp = await console.put(WEIGHTS, {**default, **change})
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == f"Score weights {message}"
    assert await _audit(db) == []


@pytest.mark.parametrize("key", [WEIGHTS, CAPS])
@pytest.mark.parametrize("value", [None, 1, "x", [], {}])
async def test_a_ranking_form_of_the_wrong_shape_is_refused(console, key, value):
    resp = await console.put(key, value)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert "must hold exactly the settings of its form" in resp.json()["detail"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        (DECAY, 1),
        (DECAY, 90),
        (FORYOU, 0),
        (FORYOU, 1),
        (FORYOU, 0.55),
        (CAPS, {"max_per_category": 1, "backfill_max_per_category": 1}),
        (CAPS, {"max_per_category": 5, "backfill_max_per_category": 5}),
    ],
)
async def test_ranking_values_save_up_to_their_bounds(console, key, value):
    resp = await console.put(key, value)
    assert resp.status_code == http.HTTPStatus.OK, resp.text
    assert (resp.json()["state"], resp.json()["value"]) == ("override", value)


_DAYS = "Recency decay must be a whole number from 1 to 90"
_SHARE = "For-you threshold must be a number from 0 to 1"
_CAP = "must be a whole number from 1 to 5"


@pytest.mark.parametrize(
    ("key", "value", "detail"),
    [
        (DECAY, 0, _DAYS),
        (DECAY, 91, _DAYS),
        (DECAY, 21.5, _DAYS),
        (DECAY, "21", _DAYS),
        (DECAY, True, _DAYS),
        (DECAY, None, _DAYS),
        (FORYOU, -0.01, _SHARE),
        (FORYOU, 1.01, _SHARE),
        (FORYOU, "0.4", _SHARE),
        (FORYOU, False, _SHARE),
        (
            CAPS,
            {"max_per_category": 0, "backfill_max_per_category": 3},
            f"Daily 5 category caps Max per category {_CAP}",
        ),
        (
            CAPS,
            {"max_per_category": 2, "backfill_max_per_category": 6},
            f"Daily 5 category caps Backfill max per category {_CAP}",
        ),
        (
            CAPS,
            {"max_per_category": 3, "backfill_max_per_category": 2},
            "Daily 5 category caps Backfill max per category must be at least "
            "Max per category",
        ),
    ],
)
async def test_ranking_values_out_of_bounds_are_refused(
    db, console, key, value, detail
):
    resp = await console.put(key, value)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == detail
    assert await _audit(db) == []


async def test_the_log_line_names_the_key_and_no_value(console, caplog):
    with caplog.at_level(logging.DEBUG, logger="app"):
        saved = await console.save(NAME, "Näide OÜ")
        await console.delete(NAME, saved["updated_at"], totp_code=console.code(1))
    lines = [r for r in caplog.records if getattr(r, "event", None) == "admin_action"]
    assert [(r.action, r.target) for r in lines] == [
        ("runtime_value.set", NAME),
        ("runtime_value.reset", NAME),
    ]
    app_records = [r for r in caplog.records if r.name.startswith("app")]
    assert "Näide" not in " ".join(str(r.__dict__) for r in app_records)


async def test_the_log_line_says_whether_the_value_is_private(db, console, caplog):
    db.add(RuntimeOverride(key="retired.thing", value={"a": 1}, default_hash="abc"))
    await db.commit()
    body = (await console.client.get("/admin/runtime-config")).json()
    [orphan] = body["orphaned"]

    with caplog.at_level(logging.INFO, logger="app"):
        name = await console.save(NAME, "Näide OÜ")
        await console.delete(NAME, name["updated_at"], totp_code=console.code(1))
        off = await console.save(FIENTA, False)
        await console.save(FIENTA, True, off["updated_at"])
        off = await console.save(FIENTA, False)
        await console.delete(FIENTA, off["updated_at"])
        await console.delete("retired.thing", orphan["updated_at"])

    lines = [r for r in caplog.records if getattr(r, "event", None) == "admin_action"]
    assert [(r.action, r.target, r.private_value) for r in lines] == [
        ("runtime_value.set", NAME, True),
        ("runtime_value.reset", NAME, True),
        ("runtime_value.set", FIENTA, False),
        ("runtime_value.reset", FIENTA, False),
        ("runtime_value.set", FIENTA, False),
        ("runtime_value.reset", FIENTA, False),
        ("runtime_value.delete", "retired.thing", False),
    ]
    # The old and new values stay in the audit row.
    assert not any(hasattr(r, "result") for r in lines)


async def test_a_failed_cache_reload_does_not_fail_the_save(
    console, caplog, monkeypatch
):
    async def _fail(*_: Any) -> None:
        raise OperationalError("SELECT", {}, Exception("down"))

    monkeypatch.setattr("app.routers.utils.runtime_config.reload_runtime_config", _fail)
    saved = await console.save(NAME, "Näide OÜ")
    assert (await console.row(NAME))["updated_at"] == saved["updated_at"]
    assert any(NAME in r.getMessage() for r in caplog.records if r.levelname == "ERROR")


async def test_a_database_failure_logs_no_value(db, console, caplog, monkeypatch):
    async def _fail(*_: Any, **__: Any) -> None:
        raise OperationalError("INSERT", {"value": "Näide OÜ"}, Exception("down"))

    monkeypatch.setattr(db, "flush", _fail)
    monkeypatch.setattr(db, "commit", _fail)
    with caplog.at_level(logging.DEBUG):
        resp = await console.put(NAME, "Näide OÜ", totp_code=console.code())
    assert resp.status_code == http.HTTPStatus.INTERNAL_SERVER_ERROR
    assert any(NAME in r.getMessage() for r in caplog.records)
    assert "Näide" not in caplog.text
