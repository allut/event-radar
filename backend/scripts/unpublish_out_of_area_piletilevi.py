"""One-off cleanup (#722): unpublish live Piletilevi events placed outside the
Tallinn area, and mark them out of area so the publish gate keeps them off.

Review the dry-run list first: an address that names no place ("Paldiski mnt
165") may still be a Tallinn venue. Pass those ids to --keep. A claimed or
promoted event is listed as blocked and never changed; settle it by hand.

Run from backend/ with the backend's Python:
    python scripts/unpublish_out_of_area_piletilevi.py                   # dry run: the list
    python scripts/unpublish_out_of_area_piletilevi.py --keep 12,34      # dry run, reviewed
    python scripts/unpublish_out_of_area_piletilevi.py --keep 12,34 --yes --expect FP

--expect is the fingerprint of the ids the approved dry run would unpublish; the
run aborts without writing if that list has changed since. Afterwards, settle
the blocked events, then re-run the prerender or wait for its next cycle so the
pages leave the sitemap.
"""

import argparse
import asyncio
import hashlib
import sys
from pathlib import Path

# backend/ must be on sys.path so `from app.*` resolves regardless of CWD.
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.constants.core import TALLINN_TZ
from app.db import mask_db_url
from app.ingestion.out_of_area_cleanup import OutOfAreaCandidate

REVIEW = "REVIEW"


def reason(c: OutOfAreaCandidate) -> str:
    if c.miss == "coords_outside":
        return "coords outside the Tallinn area"
    if c.miss == "venue_not_tallinn":
        return f"{REVIEW}: no address, venue text doesn't name Tallinn"
    # address_not_tallinn: a part after the street with a word in it names a
    # place ("Vanemuise 6, Tartu"); a bare street or postcode names none.
    later_parts = (c.venue_address or "").split(",")[1:]
    if any(any(ch.isalpha() for ch in part) for part in later_parts):
        return "address names a place other than Tallinn"
    return f"{REVIEW}: address names no place"


def fingerprint(candidates: list[OutOfAreaCandidate]) -> str:
    """Count plus a digest of the sorted ids, so --yes writes only the
    reviewed list."""
    ids = ",".join(str(i) for i in sorted(c.event_id for c in candidates))
    return f"{len(candidates)}-{hashlib.sha256(ids.encode()).hexdigest()[:10]}"


def line(c: OutOfAreaCandidate) -> str:
    coords = f"{c.lat},{c.lng}" if c.lat is not None else "-"
    text = (
        f"{c.event_id:>7}  {c.starts_at.astimezone(TALLINN_TZ):%Y-%m-%d}  "
        f"{c.title[:60]}  |  {c.venue_name or '-'}  |  {c.venue_address or '-'}  |  {coords}"
    )
    if c.owner_id is not None:
        text += f"  [owner organizer {c.owner_id}]"
    if c.promotion_ids:
        text += f"  [promotions {', '.join(map(str, c.promotion_ids))}]"
    return text


def print_groups(title: str, candidates: list[OutOfAreaCandidate]) -> None:
    print(f"\n== {title}: {len(candidates)}")
    groups: dict[str, list[OutOfAreaCandidate]] = {}
    for c in candidates:
        groups.setdefault(reason(c), []).append(c)
    # Groups needing a human look first.
    for name in sorted(groups, key=lambda n: (not n.startswith(REVIEW), n)):
        print(f"\n-- {name}: {len(groups[name])}")
        for c in groups[name]:
            print(line(c))


async def main(keep: set[int], confirm: bool, expect: str | None) -> int:
    from app.config import settings
    from app.db import AsyncSessionLocal, engine
    from app.ingestion.out_of_area_cleanup import (
        find_out_of_area_piletilevi,
        unpublish_out_of_area,
    )
    from app.promotions.windows import now_tallinn
    from app.runtime_config.store import load_runtime_config

    print(f"DB: {mask_db_url(settings.DATABASE_URL)}")
    await load_runtime_config()
    try:
        async with AsyncSessionLocal() as db:
            found = await find_out_of_area_piletilevi(db, now_tallinn())
            kept = [c for c in found if c.event_id in keep]
            blocked = [c for c in found if c.event_id not in keep and c.blocked]
            todo = [c for c in found if c.event_id not in keep and not c.blocked]

            print_groups("Would unpublish", todo)
            print_groups("Blocked (claimed or promoted, left as is)", blocked)
            print_groups("Kept (--keep)", kept)
            unknown = keep - {c.event_id for c in found}
            if unknown:
                print(f"\n--keep ids not in the list: {sorted(unknown)}")

            summary = (
                f"{len(found)} out of area: {len(todo)} to unpublish, "
                f"{len(blocked)} blocked, {len(kept)} kept."
            )
            approved = fingerprint(todo)
            if not confirm:
                print(f"\nDry run: {summary} Pass --yes --expect {approved}.")
                return 0
            if expect != approved:
                print(
                    f"\nAborted, nothing written: the list is now {approved}, "
                    f"--expect {expect}. Re-run the dry run and review again."
                )
                return 1
            unpublished = await unpublish_out_of_area(db, [c.event_id for c in todo])
            await db.commit()
            print(f"\n{summary} Unpublished {unpublished}.")
            if blocked:
                print(f"Settle the {len(blocked)} blocked events by hand.")
            print("Re-run the prerender or wait for its next cycle.")
            return 0
    finally:
        await engine.dispose()


def id_list(value: str) -> set[int]:
    return {int(part) for part in value.split(",") if part.strip()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Unpublish live Piletilevi events outside the Tallinn area."
    )
    parser.add_argument(
        "--keep",
        type=id_list,
        default=set(),
        help="Comma-separated event ids the review placed in Tallinn.",
    )
    parser.add_argument("--yes", action="store_true", help="Confirm and unpublish.")
    parser.add_argument(
        "--expect",
        help="With --yes: the fingerprint the approved dry run printed.",
    )
    args = parser.parse_args()
    if args.yes and args.expect is None:
        parser.error("--yes needs --expect, the approved dry run's fingerprint")
    sys.exit(asyncio.run(main(args.keep, confirm=args.yes, expect=args.expect)))
