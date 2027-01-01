import logging
import re
import sys
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings
from app.constants.core import APP_ENV_DEVELOPMENT
from app.constants.log_events import LOG_EVENT_SCHEMA_DRIFT
from app.constants.ops import (
    MASK_DB_URL_PASSWORD_RE,
    ALEMBIC_DIR_NAME,
    DB_POOL_RECYCLE_SECONDS,
    ERROR_SCHEMA_DRIFT,
    ERROR_SCHEMA_MISSING,
    PG_SQLSTATE_DEADLOCK_DETECTED,
)

log = logging.getLogger(__name__)

engine = create_async_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=DB_POOL_RECYCLE_SECONDS,
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_ALEMBIC_INI_PATH = _BACKEND_DIR / "alembic.ini"


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def assert_schema_at_head() -> None:
    """Compare the DB's current alembic revision against the migration
    head; raise in production rather than let a stale schema serve traffic
    (the admin_actions/0030 incident: prod code shipped ahead of a DB still
    on an older revision, and every audited admin action 500'd instead of
    failing loudly at boot). Development only warns, so a local setup with
    a half-migrated DB still boots. A never-migrated one can't, so it stops
    with the fix."""
    alembic_cfg = Config(str(_ALEMBIC_INI_PATH))
    # script_location ("alembic") in alembic.ini is cwd-relative by alembic's
    # own resolution — pin it absolute so this guard doesn't depend on the
    # process's working directory matching backend/.
    alembic_cfg.set_main_option("script_location", str(_BACKEND_DIR / ALEMBIC_DIR_NAME))
    script = ScriptDirectory.from_config(alembic_cfg)
    head_revision = script.get_current_head()

    async with engine.begin() as conn:
        current_revision = await conn.run_sync(
            lambda sync_conn: MigrationContext.configure(
                sync_conn
            ).get_current_revision()
        )

    if current_revision == head_revision:
        return

    message = ERROR_SCHEMA_DRIFT.format(
        db_revision=current_revision, head_revision=head_revision
    )
    log_extra = {
        "event": LOG_EVENT_SCHEMA_DRIFT,
        "db_revision": current_revision,
        "head_revision": head_revision,
    }
    if settings.APP_ENV != APP_ENV_DEVELOPMENT:
        log.error(message, extra=log_extra)
        raise RuntimeError(message)
    if current_revision is None:
        # uvicorn logs a failed startup's whole traceback, which buries the message.
        # The process exits next, so dropping the frames hides nothing else.
        sys.tracebacklimit = 0
        raise RuntimeError(ERROR_SCHEMA_MISSING)
    log.warning(message, extra=log_extra)


async def run_in_session(
    func: Callable[[AsyncSession], Awaitable[dict]], *, commit: bool
) -> dict:
    """Run a session-scoped job: open a session, run ``func(db)``, commit when
    asked, roll back and re-raise on failure.

    Shared by every scheduler/admin entry point that needs its own session
    (app/scheduler.py's scheduled jobs and app/routers/admin_jobs.py's manual triggers).
    """
    async with AsyncSessionLocal() as db:
        try:
            result = await func(db)
            if commit:
                await db.commit()
            return result
        except Exception:
            await db.rollback()
            raise


def is_deadlock(exc: BaseException) -> bool:
    """True when ``exc`` is Postgres aborting the transaction as a deadlock
    victim. The whole transaction rolled back, so re-running it from the top is
    safe for a job that re-reads its own work list."""
    return (
        isinstance(exc, DBAPIError)
        and getattr(exc.orig, "sqlstate", None) == PG_SQLSTATE_DEADLOCK_DETECTED
    )


def mask_db_url(url: str) -> str:
    """Redact the password in a DB URL for safe logging (``user:pass@host`` ->
    ``user:***@host``). Shared by the maintenance scripts in ``backend/scripts``."""
    return re.sub(MASK_DB_URL_PASSWORD_RE, ":***@", url)
