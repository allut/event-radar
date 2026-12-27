"""GET /explore follows the For-you threshold an admin sets, end to end against a
real Postgres."""

from collections.abc import AsyncIterator
from typing import Any

import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app._generated.shared_constants import RUNTIME_KEY_FORYOU_MIN_AFFINITY
from app.auth.dependencies import get_optional_user
from app.db import get_db
from app.models.events import EventClassification
from app.routers import browse

# Unique, so rows other tests leave behind never reach the results.
TOKEN = "zqx699"


@pytest_asyncio.fixture
async def client(db) -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    app.include_router(browse.router)

    async def _db() -> AsyncIterator[Any]:
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_optional_user] = lambda: None
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _found(client: AsyncClient, for_you: bool) -> list[int]:
    # The ranked ids are cached for a few seconds, and a write clears no cache.
    browse._score_cache.clear()
    resp = await client.get("/explore", params={"q": TOKEN, "for_you": for_you})
    assert resp.status_code == 200, resp.text
    return [event["id"] for event in resp.json()["events"]]


async def test_for_you_hides_what_falls_below_the_threshold(
    client, make, override_runtime_value
):
    event = await make.event(title=f"{TOKEN} show")
    make.db.add(EventClassification(event_id=event.id, categories=["music"], vibes=[]))
    await make.db.flush()

    # With no persona every event matches at a neutral 0.5; the default is 0.4.
    assert await _found(client, for_you=True) == [event.id]
    override_runtime_value(RUNTIME_KEY_FORYOU_MIN_AFFINITY, 0.5)
    assert await _found(client, for_you=True) == [event.id]
    override_runtime_value(RUNTIME_KEY_FORYOU_MIN_AFFINITY, 0.51)
    assert await _found(client, for_you=True) == []
    # The threshold filters For you only.
    assert await _found(client, for_you=False) == [event.id]
