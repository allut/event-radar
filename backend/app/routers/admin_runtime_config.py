"""Admin runtime config: every runtime value, its state and what applies now."""

from typing import Any

from fastapi import APIRouter, Depends, Request

from app.auth.dependencies import get_current_admin
from app.constants.rate_limits import RATE_LIMIT_BROWSE, RATE_LIMIT_SCOPE_ADMIN_READ
from app._generated.shared_constants import RUNTIME_STATE_STALE
from app.db import AsyncSessionLocal
from app.models.runtime_config import RuntimeOverride
from app.rate_limit import limiter
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.registry import RUNTIME_VALUES
from app.runtime_config.store import load_overrides, resolve

router = APIRouter(prefix="/admin")


def _serialize(entry: RuntimeValue, row: RuntimeOverride | None) -> dict[str, Any]:
    resolved = resolve(entry, row)
    stale = row is not None and resolved.state == RUNTIME_STATE_STALE
    return {
        "key": entry.key,
        "area": entry.area,
        "label": entry.label,
        "kind": entry.kind,
        "type": entry.type,
        "state": resolved.state,
        "value": resolved.value,
        "default": entry.default,
        "override": row.value if row else None,
        "written_against": row.default_value if row and stale else None,
        "updated_at": row.updated_at.isoformat() if row else None,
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
