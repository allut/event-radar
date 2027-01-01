"""Admin runtime config: every runtime value with its state, saving and
removing overrides, trying a draft, and each value's history."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app._generated.shared_constants import (
    RUNTIME_KIND_PRIVATE,
    RUNTIME_STATE_STALE,
    RUNTIME_TYPE_LLM_PROVIDER,
    RUNTIME_TYPE_LONG_TEXT,
    RUNTIME_TYPE_SELECTORS,
)
from app.auth.admin_step_up import require_admin_step_up
from app.auth.dependencies import get_current_admin
from app.constants.admin import RUNTIME_VALUE_ADMIN_ACTIONS
from app.constants.rate_limits import (
    RATE_LIMIT_ADMIN,
    RATE_LIMIT_ADMIN_DRY_RUN,
    RATE_LIMIT_BROWSE,
    RATE_LIMIT_SCOPE_ADMIN,
    RATE_LIMIT_SCOPE_ADMIN_DRY_RUN,
    RATE_LIMIT_SCOPE_ADMIN_READ,
)
from app.constants.runtime_config import (
    ERROR_RUNTIME_VALUE_CHANGED,
    ERROR_RUNTIME_VALUE_INVALID,
    ERROR_RUNTIME_VALUE_NO_DRY_RUN,
    ERROR_RUNTIME_VALUE_NO_OVERRIDE,
    ERROR_RUNTIME_VALUE_UNKNOWN,
    ERROR_RUNTIME_VALUE_WRITE_FAILED,
)
from app.db import AsyncSessionLocal
from app.ingestion.selector_dry_run import PageUnavailable, dry_run_selectors
from app.llm.prompt_dry_run import dry_run_prompt
from app.llm.provider_dry_run import ProviderHasNoKey, dry_run_provider
from app.models.audit import AdminAction
from app.models.runtime_config import RuntimeOverride
from app.rate_limit import admin_key, limiter
from app.routers.utils.runtime_config import commit_change, runtime_warning
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.registry import RUNTIME_VALUES
from app.runtime_config.store import load_overrides, resolve
from app.runtime_config.write import (
    OverrideChanged,
    lock_override,
    remove_override,
    set_override,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin")


class _RemoveBody(BaseModel):
    # The override's updated_at when the admin opened it; null for none.
    expected_updated_at: AwareDatetime | None
    totp_code: str | None = None


class _SaveBody(_RemoveBody):
    value: Any


class _DryRunBody(BaseModel):
    value: Any


# How to try a draft of a value, by its type, for a type that can.
_DRY_RUNS: dict[
    str, Callable[[AsyncSession, RuntimeValue, Any], Awaitable[dict[str, Any]]]
] = {
    RUNTIME_TYPE_LONG_TEXT: dry_run_prompt,
    RUNTIME_TYPE_SELECTORS: dry_run_selectors,
    RUNTIME_TYPE_LLM_PROVIDER: dry_run_provider,
}


def _entry_or_404(key: str) -> RuntimeValue:
    entry = RUNTIME_VALUES.get(key)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_RUNTIME_VALUE_UNKNOWN
        )
    return entry


def _check_or_422(entry: RuntimeValue, value: Any) -> None:
    try:
        entry.checked(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=ERROR_RUNTIME_VALUE_INVALID.format(label=entry.label, reason=exc),
        ) from None


def _serialize(entry: RuntimeValue, row: RuntimeOverride | None) -> dict[str, Any]:
    resolved = resolve(entry, row)
    stale = row is not None and resolved.state == RUNTIME_STATE_STALE
    return {
        "key": entry.key,
        "area": entry.area,
        "label": entry.label,
        "kind": entry.kind,
        "type": entry.type,
        "fields": [asdict(spec) for spec in entry.fields],
        "state": resolved.state,
        "value": resolved.value,
        "default": entry.default,
        "override": row.value if row else None,
        "written_against": row.default_value if row and stale else None,
        "updated_at": row.updated_at.isoformat() if row else None,
        "warning": runtime_warning(entry, resolved),
    }


@router.get("/runtime-config", dependencies=[Depends(get_current_admin)])
@limiter.shared_limit(RATE_LIMIT_BROWSE, scope=RATE_LIMIT_SCOPE_ADMIN_READ)
async def admin_runtime_config(request: Request) -> dict[str, Any]:
    """Reads the store, not the cache, so it shows a row the last reload missed."""
    async with AsyncSessionLocal() as db:
        overrides = await load_overrides(db)
    return {
        "values": [
            _serialize(entry, overrides.get(entry.key))
            for entry in RUNTIME_VALUES.values()
        ],
        "orphaned": [
            {
                "key": row.key,
                "override": row.value,
                "updated_at": row.updated_at.isoformat(),
            }
            for row in overrides.values()
            if row.key not in RUNTIME_VALUES
        ],
    }


@asynccontextmanager
async def _write_session(key: str, label: str) -> AsyncIterator[AsyncSession]:
    """A session for one write. Turns a lost update into a 409 holding the
    current value, and a database error into a 500 whose log names only the key:
    SQLAlchemy's message would quote the value, which may be private."""
    async with AsyncSessionLocal() as db:
        try:
            yield db
        except OverrideChanged as changed:
            current = changed.current
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": ERROR_RUNTIME_VALUE_CHANGED.format(label=label),
                    "current": {
                        "value": current.value if current else None,
                        "updated_at": current.updated_at.isoformat()
                        if current
                        else None,
                    },
                },
            ) from None
        except SQLAlchemyError as exc:
            log.error("runtime config: writing %s failed: %s", key, type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=ERROR_RUNTIME_VALUE_WRITE_FAILED,
            ) from None


@router.put("/runtime-config/{key}", dependencies=[Depends(get_current_admin)])
@limiter.shared_limit(RATE_LIMIT_ADMIN, scope=RATE_LIMIT_SCOPE_ADMIN)
async def admin_save_runtime_value(
    key: str, body: _SaveBody, request: Request
) -> dict[str, Any]:
    """Save an override, and return the value as the listing shows it. Saving a
    tunable's repo default removes its override instead, so the value follows
    later changes to the default."""
    entry = _entry_or_404(key)
    _check_or_422(entry, body.value)
    async with _write_session(key, entry.label) as db:
        row = await lock_override(db, key, body.expected_updated_at)
        if entry.kind == RUNTIME_KIND_PRIVATE:
            require_admin_step_up(request, body.totp_code)
        elif body.value == entry.default:
            if row is not None:
                await commit_change(db, await remove_override(db, row))
            return _serialize(entry, None)
        row, change = await set_override(db, entry, row, body.value)
        await commit_change(db, change)
        return _serialize(entry, row)


@router.delete(
    "/runtime-config/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(get_current_admin)],
)
@limiter.shared_limit(RATE_LIMIT_ADMIN, scope=RATE_LIMIT_SCOPE_ADMIN)
async def admin_remove_runtime_value(
    key: str, body: _RemoveBody, request: Request
) -> None:
    """Remove an override: reset a tunable, clear a private value or delete an
    orphaned override."""
    entry = RUNTIME_VALUES.get(key)
    async with _write_session(key, entry.label if entry else key) as db:
        row = await lock_override(db, key, body.expected_updated_at)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ERROR_RUNTIME_VALUE_NO_OVERRIDE,
            )
        if entry is not None and entry.kind == RUNTIME_KIND_PRIVATE:
            require_admin_step_up(request, body.totp_code)
        await commit_change(db, await remove_override(db, row))


@router.post("/runtime-config/{key}/dry-run", dependencies=[Depends(get_current_admin)])
@limiter.shared_limit(
    RATE_LIMIT_ADMIN_DRY_RUN, scope=RATE_LIMIT_SCOPE_ADMIN_DRY_RUN, key_func=admin_key
)
async def admin_dry_run_runtime_value(
    key: str, body: _DryRunBody, request: Request
) -> dict[str, Any]:
    """Try a draft on real input before saving it. The result's shape depends on the
    value's type. Changes no value, so it leaves no audit row or history."""
    entry = _entry_or_404(key)
    dry_run = _DRY_RUNS.get(entry.type)
    if dry_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_RUNTIME_VALUE_NO_DRY_RUN.format(label=entry.label),
        )
    _check_or_422(entry, body.value)
    async with AsyncSessionLocal() as db:
        try:
            return await dry_run(db, entry, body.value)
        except ProviderHasNoKey as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from None
        except PageUnavailable as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
            ) from None


@router.get("/runtime-config/{key}/history", dependencies=[Depends(get_current_admin)])
@limiter.shared_limit(RATE_LIMIT_BROWSE, scope=RATE_LIMIT_SCOPE_ADMIN_READ)
async def admin_runtime_value_history(key: str, request: Request) -> dict[str, Any]:
    """Every change to one value, newest first. Unpaged: only admins write it,
    by hand."""
    async with AsyncSessionLocal() as db:
        rows = await db.scalars(
            select(AdminAction)
            .where(
                AdminAction.action.in_(RUNTIME_VALUE_ADMIN_ACTIONS),
                AdminAction.target == key,
            )
            .order_by(AdminAction.created_at.desc(), AdminAction.id.desc())
        )
        return {
            "history": [
                {
                    "id": row.id,
                    "old": row.result["old"],
                    "new": row.result["new"],
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows.all()
            ]
        }
