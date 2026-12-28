"""Runtime config: commit a write with its audit row, shared by the admin router
and the dev script, and warn about a value that can't work here."""

import logging

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app._generated.shared_constants import RUNTIME_KIND_PRIVATE
from app.constants.runtime_config import (
    RUNTIME_KEY_PROVIDER_CHAIN,
    WARNING_PROVIDER_CHAIN_NO_KEY,
)
from app.llm.router import chain_available
from app.routers.utils.admin import log_admin_action
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.registry import RUNTIME_VALUES
from app.runtime_config.store import Resolved, reload_runtime_config
from app.runtime_config.write import Change

log = logging.getLogger(__name__)


def runtime_warning(entry: RuntimeValue, resolved: Resolved) -> str | None:
    """Why the value that applies can't work in this environment, or None. It is
    advice: the validator accepted the value, and a save goes through."""
    if entry.key == RUNTIME_KEY_PROVIDER_CHAIN and not chain_available(resolved.parsed):
        return WARNING_PROVIDER_CHAIN_NO_KEY
    return None


async def commit_change(db: AsyncSession, change: Change) -> None:
    """Commit `change` and its audit row together, log it without its values,
    and reload the cache so the next read sees it. The change is stored by then,
    so a failed reload is logged and left to the scheduled one.

    The log line's `private_value` lets the write alert match private values
    only. It is False for an orphaned override, which nothing reads."""
    entry = RUNTIME_VALUES.get(change.key)
    emit_admin_log = log_admin_action(
        db,
        change.action,
        change.key,
        {"old": change.old, "new": change.new, "default_hash": change.default_hash},
        log_result=False,
        log_extra={
            "private_value": entry is not None and entry.kind == RUNTIME_KIND_PRIVATE
        },
    )
    await db.commit()
    emit_admin_log()
    try:
        await reload_runtime_config(db)
    except SQLAlchemyError as exc:
        log.error(
            "runtime config: the reload after writing %s failed: %s",
            change.key,
            type(exc).__name__,
        )
