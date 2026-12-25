"""What each stored row does to the value that applies, the logs and the admin
listing. Every test writes a crafted `runtime_values` row and runs the real loader."""

import http
import logging
from typing import Any
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app import main
from app.auth.dependencies import get_current_admin
from app.models.runtime_config import RuntimeOverride
from app.ingestion.source_switch import source_enabled
from app.routers import admin_runtime_config
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.store import reload_runtime_config, runtime_value
from app.seeds import seed_sources
from tests.conftest import LIMIT_KEY, count_statements, session_factory

NAME_KEY = "operator.name"


@pytest_asyncio.fixture
async def listing(db: AsyncSession, monkeypatch):
    """Calls `GET /admin/runtime-config` as a signed-in admin, on the test session."""
    app = FastAPI()
    app.include_router(admin_runtime_config.router)
    app.dependency_overrides[get_current_admin] = lambda: None
    monkeypatch.setattr(admin_runtime_config, "AsyncSessionLocal", session_factory(db))

    async def _get() -> dict[str, Any]:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/admin/runtime-config")
        assert resp.status_code == http.HTTPStatus.OK
        return resp.json()

    return _get


async def _store(db: AsyncSession, key: str, value: Any, **kw: Any) -> None:
    db.add(RuntimeOverride(key=key, value=value, **kw))
    await db.flush()


def _row(body: dict[str, Any], key: str) -> dict[str, Any]:
    return next(v for v in body["values"] if v["key"] == key)


def _events(caplog, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == event]


async def test_no_rows_leaves_operator_details_not_supplied(db, listing):
    await reload_runtime_config(db)
    body = await listing()
    operator = [v for v in body["values"] if v["area"] == "operator"]
    assert [v["key"] for v in operator] == [
        "operator.name",
        "operator.registry_code",
        "operator.seat",
        "operator.vat_number",
    ]
    for value in operator:
        assert runtime_value(value["key"]) is None
        assert value["kind"] == "private"
        assert value["state"] == "not_supplied"
        assert value["value"] is None
        assert value["updated_at"] is None
    assert body["orphaned"] == []


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("operator.name", "Näide OÜ"),
        ("operator.registry_code", "12345678"),
        ("operator.seat", "Tallinn, Harju maakond"),
        ("operator.vat_number", "EE123456789"),
    ],
)
async def test_valid_private_row_is_supplied(db, listing, key, value):
    await _store(db, key, value)
    await reload_runtime_config(db)
    assert runtime_value(key) == value
    row = _row(await listing(), key)
    assert row["state"] == "supplied"
    assert row["value"] == value
    assert row["updated_at"] is not None


async def test_tunable_without_a_row_takes_its_repo_default(db, listing, limit_value):
    await reload_runtime_config(db)
    assert runtime_value(LIMIT_KEY) == 5
    row = _row(await listing(), LIMIT_KEY)
    assert (row["state"], row["value"], row["default"]) == ("repo_default", 5, 5)
    assert row["override"] is None


async def test_override_against_the_current_default(
    db, listing, limit_value: RuntimeValue
):
    await _store(db, LIMIT_KEY, 9, default_hash=limit_value.default_hash)
    await reload_runtime_config(db)
    assert runtime_value(LIMIT_KEY) == 9
    row = _row(await listing(), LIMIT_KEY)
    assert (row["state"], row["value"], row["default"]) == ("override", 9, 5)
    assert row["override"] == 9
    assert row["written_against"] is None


async def test_stale_override_applies_and_warns_once(db, listing, limit_value, caplog):
    await _store(db, LIMIT_KEY, 9, default_hash="not-the-hash", default_value=3)
    with caplog.at_level(logging.WARNING):
        await reload_runtime_config(db)
        await reload_runtime_config(db)
    assert runtime_value(LIMIT_KEY) == 9
    [record] = _events(caplog, "runtime_value_stale")
    assert record.levelno == logging.WARNING
    assert record.key == LIMIT_KEY
    row = _row(await listing(), LIMIT_KEY)
    assert (row["state"], row["value"], row["default"]) == ("stale", 9, 5)
    assert row["override"] == 9
    assert row["written_against"] == 3


async def test_invalid_tunable_falls_back_to_the_repo_default(
    db, listing, limit_value, caplog
):
    await _store(db, LIMIT_KEY, -1, default_hash=limit_value.default_hash)
    with caplog.at_level(logging.WARNING):
        await reload_runtime_config(db)
        await reload_runtime_config(db)
    assert runtime_value(LIMIT_KEY) == 5
    # One line, not one per reload: the monitor emails on every match.
    [record] = _events(caplog, "runtime_value_invalid")
    assert record.levelno == logging.ERROR
    assert record.key == LIMIT_KEY
    row = _row(await listing(), LIMIT_KEY)
    assert (row["state"], row["value"], row["override"]) == ("invalid", 5, -1)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("operator.name", "   "),
        ("operator.name", 12),
        ("operator.name", " Näide OÜ "),
        ("operator.registry_code", "1234"),
        ("operator.seat", ""),
        ("operator.vat_number", "123456789"),
    ],
)
async def test_invalid_private_row_reads_as_none(db, listing, caplog, key, value):
    await _store(db, key, value)
    with caplog.at_level(logging.WARNING):
        await reload_runtime_config(db)
    assert runtime_value(key) is None
    [record] = _events(caplog, "runtime_value_invalid")
    assert record.key == key
    row = _row(await listing(), key)
    assert (row["state"], row["value"]) == ("invalid", None)


async def test_logs_never_carry_a_private_value(db, caplog):
    await _store(db, "operator.registry_code", "secret-code")
    with caplog.at_level(logging.DEBUG, logger="app"):
        await reload_runtime_config(db)
    assert "secret-code" not in " ".join(
        str(r.__dict__) for r in caplog.records if r.name.startswith("app")
    )


async def test_orphaned_row_is_ignored_and_kept(db, listing, caplog):
    await _store(db, "retired.thing", {"a": 1})
    with caplog.at_level(logging.WARNING):
        await reload_runtime_config(db)
        await reload_runtime_config(db)
    [record] = _events(caplog, "runtime_value_orphaned")
    assert record.key == "retired.thing"
    body = await listing()
    assert "retired.thing" not in [v["key"] for v in body["values"]]
    [orphan] = body["orphaned"]
    assert (orphan["key"], orphan["override"]) == ("retired.thing", {"a": 1})
    assert orphan["updated_at"] is not None
    assert await db.get(RuntimeOverride, "retired.thing") is not None


async def test_only_adapter_backed_sources_have_a_switch(db, listing):
    body = await listing()
    switches = [v for v in body["values"] if v["area"] == "sources"]
    assert {v["key"]: (v["label"], v["type"], v["value"]) for v in switches} == {
        "sources.fienta.enabled": ("Fienta", "boolean", True),
        "sources.kumu.enabled": ("Kumu", "boolean", True),
        "sources.estonia_concert_hall.enabled": (
            "Estonia Concert Hall",
            "boolean",
            True,
        ),
        "sources.piletilevi.enabled": ("Piletilevi", "boolean", True),
    }
    assert {(v["kind"], v["state"]) for v in switches} == {("tunable", "repo_default")}


async def test_a_source_switched_off_stays_off_across_a_restart(db):
    await seed_sources(db)
    await _store(db, "sources.fienta.enabled", False, default_value=True)
    await seed_sources(db)
    await reload_runtime_config(db)
    assert source_enabled("fienta") is False
    assert source_enabled("kumu") is True


async def test_a_retired_sources_override_is_orphaned(db, listing):
    await _store(db, "sources.telliskivi.enabled", True, default_value=False)
    body = await listing()
    assert [o["key"] for o in body["orphaned"]] == ["sources.telliskivi.enabled"]


async def test_reload_drops_an_override_whose_row_is_gone(db):
    await _store(db, NAME_KEY, "Näide OÜ")
    await reload_runtime_config(db)
    await db.delete(await db.get(RuntimeOverride, NAME_KEY))
    await db.flush()
    await reload_runtime_config(db)
    assert runtime_value(NAME_KEY) is None


async def test_a_value_that_breaks_again_is_logged_again(db, limit_value, caplog):
    row = RuntimeOverride(
        key=LIMIT_KEY, value=-1, default_hash=limit_value.default_hash
    )
    db.add(row)
    for value in (-1, 9, -1):
        row.value = value
        await db.flush()
        await reload_runtime_config(db)
    assert len(_events(caplog, "runtime_value_invalid")) == 2


async def test_app_startup_loads_the_cache(db, monkeypatch):
    await _store(db, NAME_KEY, "Näide OÜ")
    monkeypatch.setattr(main, "AsyncSessionLocal", session_factory(db))
    monkeypatch.setattr(main, "assert_schema_at_head", AsyncMock())
    monkeypatch.setattr(main, "start_scheduler", lambda: None)
    monkeypatch.setattr(main, "run_in_session", AsyncMock())
    monkeypatch.setattr(main, "engine", AsyncMock())
    monkeypatch.setattr(main, "shutdown_log_shipping", lambda: None)
    async with main.lifespan(main.app):
        assert runtime_value(NAME_KEY) == "Näide OÜ"


async def test_reload_runs_one_select(db):
    await _store(db, NAME_KEY, "Näide OÜ")
    await _store(db, "operator.seat", "Tallinn")
    with count_statements(db) as statements:
        await reload_runtime_config(db)
    assert len(statements) == 1


async def test_listing_needs_an_admin_session():
    from tests.routers.conftest import patch_admin_settings

    app = FastAPI()
    app.include_router(admin_runtime_config.router)
    with patch_admin_settings() as settings:
        settings.ADMIN_PASSWORD = "s3cret"
        settings.APP_ENV = "production"
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/admin/runtime-config")
    assert resp.status_code == http.HTTPStatus.UNAUTHORIZED
