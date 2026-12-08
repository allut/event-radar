"""#722 cleanup: published Piletilevi events placed outside the Tallinn area."""

from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy import select

from app._generated.shared_constants import CLAIM_STATUS_PENDING
from app.constants.core import TALLINN_TZ
from app.constants.ingestion import SOURCE_SLUG_PILETILEVI
from app.constants.promotions import PROMOTION_STATUS_UNPAID, PROMOTION_STATUS_VOID
from app.ingestion.out_of_area_cleanup import (
    find_out_of_area_piletilevi,
    unpublish_out_of_area,
)
from app.models.events import Event, EventClassification, EventSource
from app.models.ingestion import Source
from app.models.promotions import Promotion
from app.publish import publish_pending
from tests.conftest import Factory, at_tallinn, count_statements

TARTU = "Vanemuise 6, Tartu"


async def source(make: Factory, slug: str) -> Source:
    found = await make.db.scalar(select(Source).where(Source.slug == slug))
    if found is not None:
        return found
    created = Source(slug=slug, kind="html", config={})
    make.db.add(created)
    await make.db.flush()
    return created


async def listed(make: Factory, slug: str = SOURCE_SLUG_PILETILEVI, **kw: Any) -> Event:
    ev = await make.event(**kw)
    make.db.add(EventSource(event_id=ev.id, source_id=(await source(make, slug)).id))
    await make.db.flush()
    return ev


def now() -> datetime:
    return datetime.now(TALLINN_TZ)


@pytest.mark.asyncio
async def test_finds_published_live_piletilevi_events_placed_outside_tallinn(make):
    tartu = await listed(make, venue_address=TARTU)
    no_city_no_coords = await listed(make, venue_address="Paldiski mnt 165")
    tartu_coords = await listed(make, venue_address=None, lat=58.38, lng=26.72)
    venue_only = await listed(make, venue_address=None, venue_name="Vanemuine")
    kept = [
        await listed(make, venue_address="Narva mnt 7, 10117 Tallinn"),
        # A suburb: the address doesn't name Tallinn but the coords are in the bbox.
        await listed(make, venue_address="Randvere tee 9, Viimsi", lat=59.5, lng=24.85),
        await listed(make, venue_address=None, venue_name="Alexela, Tallinn"),
        await listed(make, "fienta", venue_address=TARTU),
        await listed(make, venue_address=TARTU, status="classified"),
        await listed(
            make,
            venue_address=TARTU,
            starts_at=at_tallinn(2020, 1, 1),
            ends_at=at_tallinn(2020, 1, 2),
        ),
    ]

    found = await find_out_of_area_piletilevi(make.db, now())

    misses = {c.event_id: c.miss for c in found}
    assert misses[tartu.id] == "address_not_tallinn"
    assert misses[no_city_no_coords.id] == "address_not_tallinn"
    assert misses[tartu_coords.id] == "coords_outside"
    assert misses[venue_only.id] == "venue_not_tallinn"
    assert not misses.keys() & {e.id for e in kept}


@pytest.mark.asyncio
async def test_query_count_is_fixed_whatever_the_row_count(make):
    async def run(n: int) -> int:
        for _ in range(n):
            ev = await listed(make, venue_address=TARTU)
            await make.publisher_claim(ev, await make.organizer())
            await promote(make, ev, PROMOTION_STATUS_UNPAID)
        with count_statements(make.db) as statements:
            await find_out_of_area_piletilevi(make.db, now())
        return len(statements)

    assert await run(1) == await run(3)


async def promote(make: Factory, ev: Event, status: str) -> None:
    org = await make.organizer()
    make.db.add(
        Promotion(
            event_id=ev.id,
            organizer_id=org.id,
            status=status,
            start_date=date(2090, 1, 1),
            end_date=date(2090, 1, 5),
            days=5,
            net_price_cents=0,
            vat_rate_percent=24,
            advertiser_legal_name="Acme OÜ",
            advertiser_registry_code="12345678",
        )
    )
    await make.db.flush()


@pytest.mark.asyncio
async def test_blocks_claimed_and_promoted_events(make):
    claimed = await listed(make, venue_address=TARTU)
    await make.publisher_claim(claimed, await make.organizer())
    dormant_claimed = await listed(make, venue_address=TARTU)
    await make.publisher_claim(dormant_claimed, await make.organizer(), dormant=True)
    promoted = await listed(make, venue_address=TARTU)
    await promote(make, promoted, PROMOTION_STATUS_UNPAID)
    voided = await listed(make, venue_address=TARTU)
    await promote(make, voided, PROMOTION_STATUS_VOID)
    pending_claim = await listed(make, venue_address=TARTU)
    await make.publisher_claim(
        pending_claim, await make.organizer(), status=CLAIM_STATUS_PENDING
    )

    found = {c.event_id: c for c in await find_out_of_area_piletilevi(make.db, now())}

    assert found[claimed.id].blocked
    assert found[dormant_claimed.id].blocked
    assert found[promoted.id].blocked
    assert not found[voided.id].blocked
    assert not found[pending_claim.id].blocked


async def classified_well(make: Factory, ev: Event) -> Event:
    make.db.add(EventClassification(event_id=ev.id, quality_score=1.0))
    await make.db.flush()
    return ev


@pytest.mark.asyncio
async def test_unpublished_events_stay_off_the_feed(make):
    target = await classified_well(make, await listed(make, venue_address=TARTU))
    # Control: the same event, only demoted, is published again by the gate.
    control = await classified_well(
        make, await listed(make, venue_address=TARTU, status="classified")
    )

    assert await unpublish_out_of_area(make.db, [target.id]) == 1
    await publish_pending(make.db, event_ids=[target.id, control.id], diagnostics=False)

    for ev in (target, control):
        await make.db.refresh(ev)
    assert (target.status, target.is_out_of_area) == ("classified", True)
    assert control.status == "published"
    assert target.id not in {
        c.event_id for c in await find_out_of_area_piletilevi(make.db, now())
    }
