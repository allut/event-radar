"""Tell a degraded scheduled job from a healthy one (#733).

A batch job catches each item's failure so one bad item can't stop the rest,
which also means it reports ``job_run`` ok when every item failed. The job counts
its attempts in a ``FailureTally`` and hands it to ``log_if_degraded``. The
unclassified-events alert reports its stuck events the same way, as failed attempts.
"""

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.jobs import JOB_DEGRADED_FAILURE_RATIO, JOB_DEGRADED_MIN_ATTEMPTS
from app.constants.log_events import LOG_EVENT_JOB_DEGRADED

log = logging.getLogger(__name__)


@dataclass
class FailureTally:
    """Attempts one job run made against something that can fail, and how many did."""

    attempted: int = 0
    failed: int = 0

    def record(self, *, ok: bool) -> None:
        self.attempted += 1
        if not ok:
            self.failed += 1


def log_if_degraded(
    job: str,
    tally: FailureTally,
    *,
    min_attempts: int = JOB_DEGRADED_MIN_ATTEMPTS,
    host: str | None = None,
    detail: str | None = None,
) -> None:
    """Log one ``job_degraded`` line when at least half the attempts failed. Call it
    once per run (or per host), since the monitor sends one email per line. ``job`` is the job's
    ``job_run`` label; ``host`` names the upstream when a run covers several;
    ``detail`` ends the message, to say which items failed."""
    if tally.attempted < min_attempts:
        return
    if tally.failed < tally.attempted * JOB_DEGRADED_FAILURE_RATIO:
        return
    extra: dict[str, object] = {
        "event": LOG_EVENT_JOB_DEGRADED,
        "job": job,
        "failed": tally.failed,
        "attempted": tally.attempted,
    }
    if host is not None:
        extra["host"] = host
    log.error(
        "%s degraded%s: %d of %d failed%s",
        job,
        f" host={host}" if host is not None else "",
        tally.failed,
        tally.attempted,
        f" ({detail})" if detail is not None else "",
        extra=extra,
    )


async def log_left_behind(
    db: AsyncSession, label: str, query: Select[Any], taken: int, cap: int
) -> int:
    """Log how many due rows a run's cap left for a later one, and return the count.
    ``query`` is the capped ``SELECT`` that returned ``taken`` rows. Without this line
    a job that never catches up looks like a healthy run. A run below its cap took
    every due row, so it costs no extra query."""
    if taken < cap:
        return 0
    due = await db.scalar(
        query
        .with_only_columns(func.count(), maintain_column_froms=True)
        .order_by(None)
        .limit(None)
    )
    left = max((due or 0) - taken, 0)
    if left:
        log.info("%s: cap (%d) reached, %d due row(s) left behind", label, cap, left)
    return left
