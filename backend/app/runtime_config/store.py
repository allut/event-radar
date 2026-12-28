"""The stored overrides, and the in-process cache callers read them from.

The cache relies on the single-process topology: it loads at startup and on a
short schedule, which covers the deploy overlap when two instances run.
"""

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.log_events import (
    LOG_EVENT_RUNTIME_VALUE_INVALID,
    LOG_EVENT_RUNTIME_VALUE_ORPHANED,
    LOG_EVENT_RUNTIME_VALUE_STALE,
)
from app._generated.shared_constants import (
    RUNTIME_KIND_PRIVATE,
    RUNTIME_STATE_INVALID,
    RUNTIME_STATE_NOT_SUPPLIED,
    RUNTIME_STATE_OVERRIDE,
    RUNTIME_STATE_REPO_DEFAULT,
    RUNTIME_STATE_STALE,
    RUNTIME_STATE_SUPPLIED,
)
from app.db import run_in_session
from app.models.runtime_config import RuntimeOverride
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.registry import RUNTIME_VALUES

log = logging.getLogger(__name__)

# Parsed values of the overrides that apply, by key.
_applied: dict[str, Any] = {}
# (event, key) problems the last reload found, so the next one logs only new ones.
_logged: set[tuple[str, str]] = set()
# Drafts being tried, parsed, by key: only the dry run that set them reads them.
_drafts: ContextVar[Mapping[str, Any]] = ContextVar(
    "runtime_config_drafts", default=MappingProxyType({})
)


@dataclass(frozen=True)
class Resolved:
    """A runtime value's state, what applies now in JSON form, and parsed."""

    state: str
    value: Any
    parsed: Any


def runtime_value(key: str) -> Any:
    """The parsed value that applies now: the override, else the repo default
    (None for a private value). Works before the cache is loaded."""
    drafts = _drafts.get()
    if key in drafts:
        return drafts[key]
    if key in _applied:
        return _applied[key]
    return RUNTIME_VALUES[key].parsed_default()


@contextmanager
def draft_applied(key: str, parsed: Any) -> Iterator[None]:
    """Make `runtime_value(key)` return a parsed draft inside this block, for this
    task and those it starts. A job running at the same time keeps the value that
    applies."""
    token = _drafts.set({**_drafts.get(), key: parsed})
    try:
        yield
    finally:
        _drafts.reset(token)


def resolve(entry: RuntimeValue, row: RuntimeOverride | None) -> Resolved:
    """What `row` does to `entry`."""
    private = entry.kind == RUNTIME_KIND_PRIVATE
    if row is None:
        state = RUNTIME_STATE_NOT_SUPPLIED if private else RUNTIME_STATE_REPO_DEFAULT
        return Resolved(state, entry.default, entry.parsed_default())
    try:
        parsed = entry.checked(row.value)
    except Exception:  # one bad row must never stop the others from loading
        return Resolved(RUNTIME_STATE_INVALID, entry.default, entry.parsed_default())
    if private:
        state = RUNTIME_STATE_SUPPLIED
    elif row.default_hash != entry.default_hash:
        state = RUNTIME_STATE_STALE
    else:
        state = RUNTIME_STATE_OVERRIDE
    return Resolved(state, row.value, parsed)


def _log_new(problems: dict[tuple[str, str], tuple[int, str]]) -> None:
    """Log each problem the previous reload didn't have, and remember them all."""
    global _logged
    for (event, key), (level, message) in problems.items():
        if (event, key) not in _logged:
            # Only the key: the value may be private.
            log.log(level, message, key, extra={"event": event, "key": key})
    _logged = set(problems)


async def load_overrides(db: AsyncSession) -> dict[str, RuntimeOverride]:
    rows = await db.scalars(select(RuntimeOverride).order_by(RuntimeOverride.key))
    return {row.key: row for row in rows.all()}


async def reload_runtime_config(db: AsyncSession) -> dict[str, int]:
    """Replace the cache with what the store holds now."""
    global _applied
    applied: dict[str, Any] = {}
    problems: dict[tuple[str, str], tuple[int, str]] = {}
    overrides = await load_overrides(db)
    for key, row in overrides.items():
        entry = RUNTIME_VALUES.get(key)
        if entry is None:
            problems[LOG_EVENT_RUNTIME_VALUE_ORPHANED, key] = (
                logging.WARNING,
                "runtime config: %s is no longer defined, its override is ignored",
            )
            continue
        resolved = resolve(entry, row)
        if resolved.state == RUNTIME_STATE_INVALID:
            problems[LOG_EVENT_RUNTIME_VALUE_INVALID, key] = (
                logging.ERROR,
                "runtime config: the override of %s fails its checks and does not apply",
            )
            continue
        if resolved.state == RUNTIME_STATE_STALE:
            problems[LOG_EVENT_RUNTIME_VALUE_STALE, key] = (
                logging.WARNING,
                "runtime config: the repo default of %s changed after its override was written",
            )
        applied[key] = resolved.parsed
    _applied = applied
    _log_new(problems)
    return {"overrides": len(overrides), "applied": len(applied)}


async def load_runtime_config() -> None:
    """Load the cache on a session of its own, for a script's start."""
    await run_in_session(reload_runtime_config, commit=False)
