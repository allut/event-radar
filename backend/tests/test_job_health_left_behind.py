"""log_left_behind: a run that hits its cap says how many due rows it left."""

import logging

import pytest
from sqlalchemy import select

from app.job_health import log_left_behind
from app.models.organizers import Venue
from tests.conftest import Factory, count_statements


@pytest.mark.asyncio
async def test_counts_the_rows_past_the_cap(db, make: Factory, caplog) -> None:
    organizer = await make.organizer()
    for _ in range(3):
        await make.venue(organizer)
    query = (
        select(Venue)
        .where(Venue.organizer_id == organizer.id)
        .order_by(Venue.created_at)
        .limit(2)
    )
    taken = len((await db.scalars(query)).all())

    with caplog.at_level(logging.INFO, logger="app.job_health"):
        assert await log_left_behind(db, "venue geocode", query, taken, 2) == 1

    assert [r.getMessage() for r in caplog.records] == [
        "venue geocode: cap (2) reached, 1 due row(s) left behind"
    ]


@pytest.mark.asyncio
async def test_a_run_below_its_cap_asks_nothing_more(db) -> None:
    with count_statements(db) as statements:
        assert await log_left_behind(db, "x", select(Venue).limit(2), 1, 2) == 0
    assert statements == []
