"""Daily alert for events the classifier can't get through (#743).

A pass that fails on one event stays under ``JOB_DEGRADED_MIN_ATTEMPTS`` and says
nothing, so an event that fails every pass would wait as a draft until it ends.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.core import TALLINN_TZ
from app.constants.jobs import (
    JOB_ID_ALERT_UNCLASSIFIED_EVENTS,
    UNCLASSIFIED_ALERT_AFTER_DAYS,
    UNCLASSIFIED_ALERT_MAX_IDS,
)
from app.events.queries import awaiting_classification_filter
from app.job_health import FailureTally, log_if_degraded
from app.models.events import Event


async def alert_unclassified_events(db: AsyncSession) -> dict[str, int]:
    """Log one ``job_degraded`` line while any event has waited for classification
    longer than ``UNCLASSIFIED_ALERT_AFTER_DAYS``, naming the oldest few.

    Only ingest sets the draft status, on insert, so ``created_at`` is when the
    wait began. The exception is a duplicate that leaves its dedup group late: it
    may be counted once before its first pass. Returns a summary dict with a
    ``stuck`` key.
    """
    now = datetime.now(TALLINN_TZ)
    rows = (
        await db.execute(
            select(Event.id, func.count().over().label("stuck"))
            .where(
                awaiting_classification_filter(now),
                Event.created_at < now - timedelta(days=UNCLASSIFIED_ALERT_AFTER_DAYS),
            )
            .order_by(Event.created_at, Event.id)
            .limit(UNCLASSIFIED_ALERT_MAX_IDS)
        )
    ).all()
    if not rows:
        return {"stuck": 0}
    stuck = rows[0].stuck
    log_if_degraded(
        JOB_ID_ALERT_UNCLASSIFIED_EVENTS,
        FailureTally(attempted=stuck, failed=stuck),
        min_attempts=1,
        detail=(
            f"events unclassified for over {UNCLASSIFIED_ALERT_AFTER_DAYS} days, "
            f"oldest ids {', '.join(str(row.id) for row in rows)}"
        ),
    )
    return {"stuck": stuck}
