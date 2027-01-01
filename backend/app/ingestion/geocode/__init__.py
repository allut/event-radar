"""Geocoding pipeline: backfill lat/lng for events with an address but no coords.

Sub-passes live in their own modules; ``geocode_pending`` orchestrates them:
self-heal out-of-bbox coords -> organizer-Venue pass + coord sync
(venue_pass.py) -> venue_extract (LLM address mining) -> sibling_copy ->
Nominatim lookup (nominatim.py).
"""

import asyncio
import logging
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Literal, cast

import httpx
from sqlalchemy import and_, case, false, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.constants.core import TALLINN_TZ
from app.constants.events import EVENT_STATUS_CLASSIFIED, EVENT_STATUS_PUBLISHED
from app.constants.http import HTTP_TIMEOUT_SECONDS
from app.constants.jobs import JOB_ID_GEOCODE_PENDING
from app.constants.ingestion import (
    GEOCODE_COMMIT_INTERVAL_SECONDS,
    GEOCODE_DONOR_LOOKBACK_DAYS,
    GEOCODE_MAX_PER_RUN,
    GEOCODE_REQUEST_DELAY_SECONDS,
    GEOCODE_RETRY_INTERVAL_DAYS,
    TALLINN_REGION_BBOX,
)
from app.events.queries import event_not_ended_filter
from app.ingestion.adapter import coords_in_tallinn
from app.ingestion.geocode.nominatim import (
    GeocodeHit,
    address_names_locality,
    address_names_tallinn,
    geocode_address,
    log_out_of_bbox_discard,
    lookup_address,
    normalize_address_for_geocoding,
)
from app.ingestion.geocode.sibling_copy import (
    canonical_venue_name,
    copy_venue_from_siblings,
)
from app.ingestion.geocode.venue_extract import (
    extract_address_from_venue_name,
    is_suspect_venue_name,
)
from app.ingestion.geocode.venue_pass import geocode_pending_venues
from app.job_health import FailureTally, log_if_degraded, log_left_behind
from app.models.events import Event
from app.models.organizers import Venue

__all__ = [
    "GeocodeHit",
    "address_names_locality",
    "canonical_venue_name",
    "copy_venue_from_siblings",
    "extract_address_from_venue_name",
    "geocode_address",
    "geocode_pending",
    "geocode_pending_venues",
    "is_suspect_venue_name",
    "lookup_address",
    "normalize_address_for_geocoding",
]

log = logging.getLogger(__name__)

# Where one pending event lands in _run_nominatim_pass (see _apply_geocode_hit).
GeocodeOutcome = Literal["geocoded", "failed", "healed", "out_of_area"]


def _coords_out_of_bbox() -> ColumnElement[bool]:
    """SQL: the event has coords and they fall outside ``TALLINN_REGION_BBOX``."""
    return and_(
        Event.lat.is_not(None),
        Event.lng.is_not(None),
        or_(
            ~Event.lat.between(*TALLINN_REGION_BBOX[0:2]),
            ~Event.lng.between(*TALLINN_REGION_BBOX[2:4]),
        ),
    )


async def _self_heal_out_of_bbox_coords(db: AsyncSession, now: datetime) -> int:
    """NULL lat/lng (and reset the cooldown) for address-less events mis-placed
    outside Tallinn.

    Targets only rows where ``is_out_of_area`` is False — the event genuinely
    belongs in the target city, so a stored coord outside ``TALLINN_REGION_BBOX``
    is a wrong match (e.g. a same-named place elsewhere in Estonia), not a
    legitimately out-of-area event (those have ``is_out_of_area`` True and never
    publish anyway, so are left untouched). A row with a venue_address is left
    to the Nominatim pass, which can tell the two apart by the address (#721):
    NULLed here, a coord that was the only sign of an out-of-area event would
    make it publishable. Ended events are skipped too — they
    never publish, and ``events`` rows are never deleted, so the scan would
    otherwise grow forever (``ix_events_live_until``). One bulk UPDATE, no N+1.
    """
    stmt = (
        update(Event)
        .where(
            Event.is_out_of_area == false(),
            Event.venue_address.is_(None),
            event_not_ended_filter(now),
            _coords_out_of_bbox(),
        )
        .values(lat=None, lng=None, geocode_attempted_at=None)
    )
    result = await db.execute(stmt)
    healed = cast(CursorResult, result).rowcount
    if healed:
        log.info("self-healed %d event(s) with out-of-bbox coords", healed)
    return healed


async def _sync_venue_linked_coords(db: AsyncSession, now: datetime) -> int:
    """Copy a linked Venue's resolved coords onto its Events (#179).

    Covers two cases with one bulk UPDATE...FROM (fixed query count, no N+1):
    an event submitted before its venue's geocode resolved (event.lat IS NULL),
    and a later venue address correction (organizer_venues.py clears the
    venue's own lat/lng/geocode_attempted_at on edit, then geocode_pending_venues
    re-resolves them to a new coord) propagating forward onto already-published
    events at that venue. The one deliberate, scoped exception to this feature's
    otherwise forward-only/no-backfill behavior — it only touches events already
    linked via venue_id, never retroactively links unlinked ones. Rows already
    matching the venue's coords are excluded from the WHERE clause so the
    rowcount reflects only rows actually changed.
    """
    stmt = (
        update(Event)
        .where(
            Event.venue_id == Venue.id,
            event_not_ended_filter(now),
            Venue.lat.is_not(None),
            Venue.lng.is_not(None),
            or_(
                Event.lat.is_(None),
                Event.lng.is_(None),
                Event.lat != Venue.lat,
                Event.lng != Venue.lng,
            ),
        )
        .values(lat=Venue.lat, lng=Venue.lng)
    )
    result = await db.execute(stmt)
    synced = cast(CursorResult, result).rowcount
    if synced:
        log.info("synced venue-linked coords onto %d event(s)", synced)
    return synced


async def _build_geocode_cache(
    db: AsyncSession,
    now: datetime,
) -> dict[str, GeocodeHit | None]:
    """Seed a normalized-query → coords cache from recently-geocoded events.

    Avoids re-hitting Nominatim for venues we already know, including
    spelling/unit variants (the key is the normalized query). Most-common
    coord wins per key (lex tie-break). Donors outside the Tallinn bbox are
    dropped so a bad stored coord can't seed the cache for a sibling address
    (belt-and-suspenders alongside the self-heal pass).

    Bounded to the last GEOCODE_DONOR_LOOKBACK_DAYS — events rows are never
    deleted, so an unbounded scan here grows with all-time ingestion volume.
    Grouped in SQL (not hauled into Python row-by-row) so a venue with many
    events costs one row here, not one per event.
    """
    cutoff = now - timedelta(days=GEOCODE_DONOR_LOOKBACK_DAYS)
    donor_rows = (
        await db.execute(
            select(Event.venue_address, Event.lat, Event.lng, func.count())
            .where(
                Event.venue_address.is_not(None),
                Event.lat.is_not(None),
                Event.starts_at >= cutoff,
            )
            .group_by(Event.venue_address, Event.lat, Event.lng)
        )
    ).all()
    coords_by_query: dict[str, Counter[tuple[float, float]]] = defaultdict(Counter)
    for address, lat, lng, count in donor_rows:
        if not coords_in_tallinn(lat, lng):
            continue
        coords_by_query[normalize_address_for_geocoding(address)][(lat, lng)] += count
    return {
        query: GeocodeHit(*min(counter.items(), key=lambda kv: (-kv[1], kv[0]))[0])
        for query, counter in coords_by_query.items()
    }


def _mark_out_of_area(event: Event) -> None:
    """Flag an event out of area and pull it from the feed if it was live,
    as refetch does when it flags an event explicit."""
    event.is_out_of_area = True
    if event.status == EVENT_STATUS_PUBLISHED:
        event.status = EVENT_STATUS_CLASSIFIED


def _apply_geocode_hit(
    event: Event, hit: GeocodeHit | None, query: str, now: datetime
) -> GeocodeOutcome:
    """Settle one pending event against its Nominatim answer.

    An in-bbox match is stored, replacing any out-of-bbox coord. An out-of-bbox
    match the event's address names ("Vanemuise 6, Tartu" → Tartu) marks the
    event out of area and keeps its coords (#721). An out-of-bbox coord the
    event already had is NULLed (healed) when the answer contradicts it: a
    match the address doesn't name (a same-named place), or an address naming
    Tallinn. With no match and no such address, nothing says the coord is
    wrong, so it stays and keeps the event out of the publish gate.
    """
    address = event.venue_address
    assert address is not None  # guaranteed by the pending query
    event.geocode_attempted_at = now
    if hit is not None and coords_in_tallinn(hit.lat, hit.lng):
        event.lat, event.lng = hit.lat, hit.lng
        return "geocoded"
    if hit is not None and address_names_locality(address, hit.localities):
        _mark_out_of_area(event)
        return "out_of_area"
    if hit is not None:
        log_out_of_bbox_discard(query, address, hit)
    has_coord = event.lat is not None or event.lng is not None
    if has_coord and (hit is not None or address_names_tallinn(address)):
        event.lat = event.lng = None
        return "healed"
    return "failed"


async def _run_nominatim_pass(
    db: AsyncSession,
    pending: list[Event],
    cache: dict[str, GeocodeHit | None],
    now: datetime,
    lookups: FailureTally,
) -> Counter[GeocodeOutcome]:
    """Geocode pending events serially (Nominatim policy: max 1 req/s).

    Returns per-outcome counts (see ``_apply_geocode_hit``) and records each
    Nominatim request in ``lookups``. A transient HTTP
    failure counts as failed and changes nothing on the event: it neither
    starts the retry cooldown (geocode_attempted_at), mirroring refetch's
    throttle behavior, nor drops an out-of-bbox coord, which keeps failing the
    publish gate until a later run can judge it. Commits mid-loop on the Neon
    keep-alive cadence.
    """
    counts: Counter[GeocodeOutcome] = Counter()
    transient_failure_queries: set[str] = set()
    last_commit = time.monotonic()
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        for event in pending:
            raw_address = event.venue_address
            assert raw_address is not None  # guaranteed by the pending query
            query = normalize_address_for_geocoding(raw_address)

            if query not in cache:
                try:
                    cache[query] = await lookup_address(
                        client, query, original=raw_address
                    )
                except (httpx.HTTPStatusError, httpx.RequestError) as exc:
                    log.warning("geocode failed address=%s: %s", raw_address, exc)
                    cache[query] = None
                    transient_failure_queries.add(query)
                lookups.record(ok=query not in transient_failure_queries)
                await asyncio.sleep(GEOCODE_REQUEST_DELAY_SECONDS)

            if query in transient_failure_queries:
                counts["failed"] += 1
            else:
                counts[_apply_geocode_hit(event, cache[query], query, now)] += 1
            if time.monotonic() - last_commit >= GEOCODE_COMMIT_INTERVAL_SECONDS:
                await db.commit()
                last_commit = time.monotonic()
    if counts["out_of_area"]:
        log.info(
            "marked %d event(s) out of area from their address", counts["out_of_area"]
        )
    return counts


async def geocode_pending(db: AsyncSession) -> dict:
    """Backfill lat/lng for events with a venue_address but no coordinates.

    The Nominatim pass itself is two queries regardless of row count: one for
    pending events (capped at GEOCODE_MAX_PER_RUN), one to seed a
    normalized-query→coords cache from **all** geocoded events (not just
    pending-address matches) — avoids re-hitting
    Nominatim for venues we already know, including spelling/unit variants of an
    address that some other event already resolved. The cache is keyed by the
    *normalized* query so format variants of one venue (e.g. "60a/9" vs "60a / 9")
    share a single Nominatim call.
    Remaining distinct addresses are geocoded serially with a delay between calls
    per Nominatim's usage policy (max 1 req/s).

    Before any of that, self-heals address-less events whose stored coord is
    outside the Tallinn bbox despite being in-area (see
    _self_heal_out_of_bbox_coords). An in-area event *with* an address and an
    out-of-bbox coord is pending instead, and goes first: the Nominatim pass
    judges the coord by the address (see _apply_geocode_hit), and until then,
    cooldown included, the coord keeps it out of the publish gate. The sibling copy and the Nominatim cache take only in-bbox donors, so
    such a coord can't propagate meanwhile.

    Next, resolves any organizer-saved Venue with a pending address
    (geocode_pending_venues, #179) and syncs each linked Venue's resolved coords
    onto its Events (_sync_venue_linked_coords) — a venue-linked event has
    venue_name/venue_address left NULL at write time (#176), so it never enters
    the venue_address-driven passes below; this is its only coordinate path.

    First copies venue data between same-name siblings (copy_venue_from_siblings),
    so copied coords count toward the run; any copied row still missing coords
    falls through to the Nominatim pass below. The sibling copy makes no Nominatim
    calls and sets lat, so copied rows are excluded from the pending query — the
    Nominatim-call ceiling stays GEOCODE_MAX_PER_RUN even though total DB writes
    across both passes (copy + geocode) can reach 2x that on disjoint event sets.

    The pending query also excludes addresses that failed within the last
    GEOCODE_RETRY_INTERVAL_DAYS (geocode_attempted_at), so a permanently
    un-resolvable address isn't re-sent to Nominatim every run, and events
    already known to be out of area, which never publish (#721).

    Commits after each sub-pass that writes ``events`` and before the next
    network call; the Nominatim pass keeps its own in-memory changes until its
    periodic commits (#723).
    """
    now = datetime.now(TALLINN_TZ)
    # Each commit below releases the events row locks taken so far before the
    # next Nominatim or LLM call, so no lock is held over the network (#723).
    healed = await _self_heal_out_of_bbox_coords(db, now)
    await db.commit()
    # Both Nominatim passes share one tally. The summary's ``failed`` can't stand
    # in for it: that also counts addresses Nominatim doesn't know.
    lookups = FailureTally()
    venues_geocoded, venues_failed = await geocode_pending_venues(db, now, lookups)
    synced = await _sync_venue_linked_coords(db, now)
    await db.commit()
    extracted = await extract_address_from_venue_name(db)
    copied = await copy_venue_from_siblings(db, now)
    await db.commit()

    due_before = now - timedelta(days=GEOCODE_RETRY_INTERVAL_DAYS)
    out_of_bbox = _coords_out_of_bbox()
    query = (
        select(Event)
        .where(
            Event.venue_address.is_not(None),
            Event.is_out_of_area == false(),
            # An ended event's map pin is never shown again; retrying it
            # forever would spend this run's slots and Nominatim quota.
            event_not_ended_filter(now),
            or_(Event.lat.is_(None), out_of_bbox),
            or_(
                Event.geocode_attempted_at.is_(None),
                Event.geocode_attempted_at < due_before,
            ),
        )
        .order_by(
            case((out_of_bbox, 0), else_=1),
            Event.geocode_attempted_at.asc().nulls_first(),
        )
        .limit(GEOCODE_MAX_PER_RUN)
    )
    pending = (await db.scalars(query)).all()
    await log_left_behind(
        db, JOB_ID_GEOCODE_PENDING, query, len(pending), GEOCODE_MAX_PER_RUN
    )
    counts: Counter[GeocodeOutcome] = Counter()
    if pending:
        cache = await _build_geocode_cache(db, now)
        counts = await _run_nominatim_pass(db, list(pending), cache, now, lookups)
    # Commit first: a deadlock here re-runs the job, which would log twice.
    await db.commit()
    log_if_degraded(JOB_ID_GEOCODE_PENDING, lookups)

    return {
        "pending": len(pending),
        "geocoded": counts["geocoded"],
        "failed": counts["failed"],
        "copied": copied,
        "extracted": extracted,
        "healed": healed + counts["healed"],
        "out_of_area": counts["out_of_area"],
        "venues_geocoded": venues_geocoded,
        "venues_failed": venues_failed,
        "synced": synced,
    }
