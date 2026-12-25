"""Changes to the stored overrides. Each one runs in the caller's transaction
and returns what to audit; the caller commits, then reloads the cache
(`app/routers/utils/runtime_config.py::commit_change`)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.admin import (
    ADMIN_ACTION_RUNTIME_VALUE_DELETE,
    ADMIN_ACTION_RUNTIME_VALUE_RESET,
    ADMIN_ACTION_RUNTIME_VALUE_SET,
)
from app.constants.runtime_config import RUNTIME_CONFIG_LOCK_KEY
from app.models.runtime_config import RuntimeOverride
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.registry import RUNTIME_VALUES


@dataclass(frozen=True)
class Change:
    """One write, as its audit row records it. None means "no override"."""

    action: str
    key: str
    old: Any
    new: Any
    default_hash: str | None


class OverrideChanged(Exception):
    """The stored override isn't the one the caller last saw."""

    def __init__(self, current: RuntimeOverride | None) -> None:
        super().__init__("the override changed")
        self.current = current


async def lock_override(
    db: AsyncSession, key: str, expected_updated_at: datetime | None
) -> RuntimeOverride | None:
    """The stored override of `key`, held until the transaction ends. Raises
    OverrideChanged unless it was last written at `expected_updated_at` (None:
    there was no override)."""
    # An advisory lock, because a first save has no row to lock.
    await db.execute(select(func.pg_advisory_xact_lock(RUNTIME_CONFIG_LOCK_KEY)))
    row = await db.get(RuntimeOverride, key, populate_existing=True)
    if (row.updated_at if row else None) != expected_updated_at:
        raise OverrideChanged(row)
    return row


async def set_override(
    db: AsyncSession, entry: RuntimeValue, row: RuntimeOverride | None, value: Any
) -> tuple[RuntimeOverride, Change]:
    """Store `value`, which the caller has checked, over the locked `row`."""
    old = row.value if row else None
    if row is None:
        row = RuntimeOverride(key=entry.key)
        db.add(row)
    row.value = value
    row.default_hash = entry.default_hash
    row.default_value = entry.default
    # Not the column's now(), which is when the transaction started: it could
    # predate the write that this one waited for.
    row.updated_at = func.clock_timestamp()
    await db.flush()
    await db.refresh(row, ["updated_at"])
    return row, Change(
        ADMIN_ACTION_RUNTIME_VALUE_SET, entry.key, old, value, entry.default_hash
    )


async def remove_override(db: AsyncSession, row: RuntimeOverride) -> Change:
    """Delete the locked `row`: a reset of a registered value, or the end of an
    orphaned override."""
    orphaned = row.key not in RUNTIME_VALUES
    await db.delete(row)
    await db.flush()
    return Change(
        ADMIN_ACTION_RUNTIME_VALUE_DELETE
        if orphaned
        else ADMIN_ACTION_RUNTIME_VALUE_RESET,
        row.key,
        row.value,
        None,
        row.default_hash if orphaned else RUNTIME_VALUES[row.key].default_hash,
    )
