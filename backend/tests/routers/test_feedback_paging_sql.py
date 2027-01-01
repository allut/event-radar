"""Tie-breaker stability for Saved events (spec #551), against real Postgres.

Seeds signals that share one ``created_at`` and walks GET /feedback/events
page by page: nothing may repeat or go missing.
"""

from datetime import datetime, timezone

import pytest

from app.constants.ranking import SIGNAL_BOOKMARK
from app.models.feeds import UserEventFeedback
from app.models.users import User
from app.routers.feedback import list_feedback_events
from tests.conftest import Factory

SEEDED = 5
PAGE = 2


@pytest.mark.asyncio
async def test_equal_created_at_walks_every_row_once(
    db, make: Factory, make_request
) -> None:
    user = User(email="paging-559@example.test")
    db.add(user)
    await db.flush()
    same_instant = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)
    signals = [
        UserEventFeedback(
            user_id=user.id,
            event_id=(await make.event()).id,
            signal=SIGNAL_BOOKMARK,
            created_at=same_instant,
        )
        for _ in range(SEEDED)
    ]
    db.add_all(signals)
    await db.flush()
    await db.refresh(user)

    walked: list[int] = []
    offset = 0
    while True:
        page = await list_feedback_events(
            request=make_request(method="GET", path="/feedback/events"),
            signal=SIGNAL_BOOKMARK,
            limit=PAGE,
            offset=offset,
            locale=None,
            current_user=user,
            db=db,
        )
        assert page["total"] == SEEDED
        walked += [e["id"] for e in page["events"]]
        if not page["has_more"]:
            break
        offset += PAGE

    # Every row exactly once, newest feedback id first on the tie.
    newest_first = sorted(signals, key=lambda s: s.id, reverse=True)
    assert walked == [s.event_id for s in newest_first]
