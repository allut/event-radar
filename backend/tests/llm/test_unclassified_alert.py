"""#743: one daily alert while an event the classifier would pick stays a draft."""

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app.llm.unclassified import alert_unclassified_events
from app.models.events import Event
from tests.conftest import Factory, at_tallinn, count_statements, degraded_records


async def draft(make: Factory, *, age: timedelta, **kw: Any) -> Event:
    created_at = datetime.now(timezone.utc) - age
    return await make.event(status="draft", created_at=created_at, **kw)


@pytest.mark.asyncio
async def test_an_event_still_a_draft_after_two_days_gives_one_line(make, caplog):
    stuck = await draft(make, age=timedelta(days=2, hours=1))

    await alert_unclassified_events(make.db)

    [record] = degraded_records(caplog)
    assert record.job == "alert_unclassified_events"
    assert (record.failed, record.attempted) == (1, 1)
    assert str(stuck.id) in record.getMessage()


@pytest.mark.asyncio
async def test_events_the_classifier_would_not_be_stuck_on_give_no_line(make, caplog):
    old = timedelta(days=30)
    await draft(make, age=timedelta(days=1, hours=23))
    await draft(
        make, age=old, starts_at=at_tallinn(2020, 1, 1), ends_at=at_tallinn(2020, 1, 2)
    )
    representative = await make.event()
    await draft(make, age=old, dedup_group_id=representative.id)
    await make.event(status="classified", created_at=datetime.now(timezone.utc) - old)

    await alert_unclassified_events(make.db)

    assert degraded_records(caplog) == []


@pytest.mark.asyncio
async def test_several_stuck_events_give_one_line_naming_the_oldest(make, caplog):
    await draft(make, age=timedelta(days=3))  # one more than the line names
    waiting = [await draft(make, age=timedelta(days=d)) for d in (20, 19, 18, 17, 16)]

    await alert_unclassified_events(make.db)

    [record] = degraded_records(caplog)
    assert (record.failed, record.attempted) == (6, 6)
    oldest_first = ", ".join(str(event.id) for event in waiting)
    assert record.getMessage().endswith(f"oldest ids {oldest_first})")


@pytest.mark.asyncio
async def test_query_count_is_fixed_whatever_the_number_of_stuck_events(make):
    async def run(n: int) -> int:
        for _ in range(n):
            await draft(make, age=timedelta(days=3))
        with count_statements(make.db) as statements:
            await alert_unclassified_events(make.db)
        return len(statements)

    assert await run(1) == await run(8)
