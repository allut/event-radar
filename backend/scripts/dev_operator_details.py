"""Fill the local dev database with obviously fake Operator details, to try
whatever reads them. Refuses any other database.

Run from backend/ with the venv active:
    python scripts/dev_operator_details.py          # supply the fake values
    python scripts/dev_operator_details.py --clear  # remove them again
"""

import argparse
import asyncio
import sys
from pathlib import Path

# backend/ must be on sys.path so `from app.*` resolves regardless of CWD.
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncSession

from app._generated.shared_constants import (  # noqa: PLC2701 - the documented import point
    RUNTIME_KEY_OPERATOR_NAME,
    RUNTIME_KEY_OPERATOR_REGISTRY_CODE,
    RUNTIME_KEY_OPERATOR_SEAT,
    RUNTIME_KEY_OPERATOR_VAT_NUMBER,
)
from app.constants.ops import DEV_DB_LOCAL_HOSTS, DEV_DB_NAME
from app.db import mask_db_url
from app.routers.utils.runtime_config import commit_change
from app.runtime_config.registry import RUNTIME_VALUES
from app.runtime_config.store import load_overrides
from app.runtime_config.write import lock_override, remove_override, set_override

FAKE_DETAILS = {
    RUNTIME_KEY_OPERATOR_NAME: "Näidis OÜ",
    RUNTIME_KEY_OPERATOR_REGISTRY_CODE: "00000000",
    RUNTIME_KEY_OPERATOR_SEAT: "Näidise tn 1, 00000 Tallinn",
    RUNTIME_KEY_OPERATOR_VAT_NUMBER: "EE000000000",
}


def is_local_dev_database(url: str) -> bool:
    try:
        parsed = make_url(url)
    except ArgumentError:
        return False
    return parsed.host in DEV_DB_LOCAL_HOSTS and parsed.database == DEV_DB_NAME


async def fill(db: AsyncSession) -> None:
    stored = await load_overrides(db)
    for key, value in FAKE_DETAILS.items():
        entry = RUNTIME_VALUES[key]
        entry.checked(value)
        seen = stored.get(key)
        row = await lock_override(db, key, seen.updated_at if seen else None)
        _, change = await set_override(db, entry, row, value)
        await commit_change(db, change)


async def clear(db: AsyncSession) -> None:
    stored = await load_overrides(db)
    for key in FAKE_DETAILS:
        if key in stored:
            row = await lock_override(db, key, stored[key].updated_at)
            if row is not None:
                await commit_change(db, await remove_override(db, row))


async def main(remove: bool) -> None:
    from app.config import settings
    from app.db import AsyncSessionLocal, engine
    from app.runtime_config.store import load_runtime_config

    print(f"DB: {mask_db_url(settings.DATABASE_URL)}")
    if not is_local_dev_database(settings.DATABASE_URL):
        sys.exit(f"Refusing: only the local '{DEV_DB_NAME}' database gets fake values.")
    await load_runtime_config()

    async with AsyncSessionLocal() as db:
        await (clear(db) if remove else fill(db))
    await engine.dispose()

    print("Removed." if remove else "Supplied the fake Operator details.")
    print("Restart the backend: a running one keeps its cached values.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Fill or clear fake Operator details in the local dev database."
    )
    parser.add_argument("--clear", action="store_true", help="Remove the fake values.")
    args = parser.parse_args()
    asyncio.run(main(remove=args.clear))
