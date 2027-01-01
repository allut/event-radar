"""app/db.py::assert_schema_at_head at boot."""

import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

from app import db as app_db
from app.config import settings
from app.constants.core import APP_ENV_DEVELOPMENT
from app.constants.ops import ERROR_SCHEMA_MISSING


def _stub_revision(monkeypatch: pytest.MonkeyPatch, revision: str | None) -> None:
    # The shared engine's pool belongs to another test's event loop, so stub it.
    engine = MagicMock()
    conn = engine.begin.return_value.__aenter__.return_value
    conn.run_sync = AsyncMock(return_value=revision)
    monkeypatch.setattr(app_db, "engine", engine)
    # Registered so that monkeypatch undoes what the guard sets.
    monkeypatch.setattr(sys, "tracebacklimit", 1000, raising=False)


async def test_a_never_migrated_dev_database_stops_with_the_fix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", APP_ENV_DEVELOPMENT)
    _stub_revision(monkeypatch, None)
    with pytest.raises(RuntimeError) as exc:
        await app_db.assert_schema_at_head()
    limit = sys.tracebacklimit
    sys.tracebacklimit = 1000
    assert str(exc.value) == ERROR_SCHEMA_MISSING
    assert limit == 0


async def test_a_dev_database_that_is_behind_still_boots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", APP_ENV_DEVELOPMENT)
    _stub_revision(monkeypatch, "0001")
    await app_db.assert_schema_at_head()


@pytest.mark.parametrize("revision", [None, "0001"])
async def test_production_refuses_any_drift(
    monkeypatch: pytest.MonkeyPatch, revision: str | None
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    _stub_revision(monkeypatch, revision)
    with pytest.raises(RuntimeError, match="schema drift"):
        await app_db.assert_schema_at_head()
