"""Tell a degraded scheduled job from a healthy one (#733).

A batch job catches each item's failure so one bad item can't stop the rest,
which also means it reports ``job_run`` ok when every item failed. The job counts
its attempts in a ``FailureTally`` and hands it to ``log_if_degraded``.
"""

import logging
from dataclasses import dataclass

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
) -> None:
    """Log one ``job_degraded`` line when at least half the attempts failed. Call it
    once per run (or per host), since the monitor sends one email per line. ``job`` is the job's
    ``job_run`` label; ``host`` names the upstream when a run covers several."""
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
        "%s degraded%s: %d of %d failed",
        job,
        f" host={host}" if host is not None else "",
        tally.failed,
        tally.attempted,
        extra=extra,
    )
