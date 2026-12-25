"""Runtime config writes: commit one with its audit row, shared by the admin
router and the dev script."""

import logging

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.routers.utils.admin import log_admin_action
from app.runtime_config.store import reload_runtime_config
from app.runtime_config.write import Change

log = logging.getLogger(__name__)


async def commit_change(db: AsyncSession, change: Change) -> None:
    """Commit `change` and its audit row together, log it without its values,
    and reload the cache so the next read sees it. The change is stored by then,
    so a failed reload is logged and left to the scheduled one."""
    emit_admin_log = log_admin_action(
        db,
        change.action,
        change.key,
        {"old": change.old, "new": change.new, "default_hash": change.default_hash},
        log_result=False,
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
