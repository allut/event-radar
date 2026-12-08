"""One-off cleanup for #722: while Piletilevi's venue selector was dead (#720)
and the publish gate let address-less placements through (#721), Piletilevi
events from outside the Tallinn area were published. Find the ones still live
and take them off the feed for good.

The area rule is Piletilevi ingest's own (``area_miss``), so this cleanup
removes exactly what ingest now rejects. That rule calls an event with no
coords and an address that doesn't name Tallinn ("Paldiski mnt 165") out of
area, which is wrong for some Tallinn venues, so a human reviews the list first.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.events import EVENT_STATUS_CLASSIFIED, EVENT_STATUS_PUBLISHED
from app.constants.ingestion import SOURCE_SLUG_PILETILEVI
from app.constants.promotions import PROMOTION_HOLDING_STATUSES
from app.events.queries import event_not_ended_filter
from app.ingestion.sources.piletilevi import AreaMiss, area_miss
from app.models.events import Event, EventSource
from app.models.ingestion import Source
from app.models.promotions import Promotion
from app.promotions.owners import resolve_owner_ids


@dataclass(frozen=True)
class OutOfAreaCandidate:
    event_id: int
    title: str
    starts_at: datetime
    venue_name: str | None
    venue_address: str | None
    lat: float | None
    lng: float | None
    miss: AreaMiss
    # The owning Organizer: the submitter or an approved claim's holder,
    # dormant claims included.
    owner_id: int | None
    # Promotions still holding a window (unpaid or paid).
    promotion_ids: tuple[int, ...]

    @property
    def blocked(self) -> bool:
        """An Organizer has a stake in it: left for a human to settle."""
        return self.owner_id is not None or bool(self.promotion_ids)


async def find_out_of_area_piletilevi(
    db: AsyncSession, now: datetime
) -> list[OutOfAreaCandidate]:
    """Published, not-ended events with a Piletilevi listing that Piletilevi's
    area rule places outside the Tallinn area, soonest first. A fixed query
    count whatever the row count."""
    piletilevi_listed = (
        select(EventSource.event_id)
        .join(Source, Source.id == EventSource.source_id)
        .where(Source.slug == SOURCE_SLUG_PILETILEVI)
    )
    events = (
        await db.scalars(
            select(Event)
            .where(
                Event.status == EVENT_STATUS_PUBLISHED,
                event_not_ended_filter(now),
                Event.id.in_(piletilevi_listed),
            )
            .order_by(Event.starts_at, Event.id)
        )
    ).all()
    misses: dict[int, AreaMiss] = {}
    for event in events:
        miss = area_miss(event.venue_address, event.lat, event.lng, event.venue_name)
        if miss is not None:
            misses[event.id] = miss
    out = [event for event in events if event.id in misses]
    owners = await resolve_owner_ids(db, out, include_dormant=True)
    promotion_ids: dict[int, list[int]] = {}
    if out:
        rows = await db.execute(
            select(Promotion.event_id, Promotion.id)
            .where(
                Promotion.event_id.in_(list(misses)),
                Promotion.status.in_(PROMOTION_HOLDING_STATUSES),
            )
            .order_by(Promotion.id)
        )
        for event_id, promotion_id in rows.all():
            promotion_ids.setdefault(event_id, []).append(promotion_id)
    return [
        OutOfAreaCandidate(
            event_id=event.id,
            title=event.title_orig,
            starts_at=event.starts_at,
            venue_name=event.venue_name,
            venue_address=event.venue_address,
            lat=event.lat,
            lng=event.lng,
            miss=misses[event.id],
            owner_id=owners.get(event.id),
            promotion_ids=tuple(promotion_ids.get(event.id, ())),
        )
        for event in out
    ]


async def unpublish_out_of_area(db: AsyncSession, event_ids: Sequence[int]) -> int:
    """Take the given events that are still published off the feed: mark them
    out of area and demote them to classified, as geocoding does when an
    address places an event elsewhere. Nothing resets ``is_out_of_area``, so
    the publish gate keeps them off. Returns how many were unpublished; the
    caller commits."""
    if not event_ids:
        return 0
    result = await db.execute(
        update(Event)
        .where(Event.id.in_(event_ids), Event.status == EVENT_STATUS_PUBLISHED)
        .values(is_out_of_area=True, status=EVENT_STATUS_CLASSIFIED)
    )
    return cast(CursorResult, result).rowcount
