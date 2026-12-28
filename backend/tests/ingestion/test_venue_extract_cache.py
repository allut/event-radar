"""The venue extract pass reads its answers back from `llm_calls`."""

from unittest.mock import AsyncMock

from sqlalchemy import select

from app.ingestion.geocode import venue_extract
from app.ingestion.geocode.venue_extract import extract_address_from_venue_name
from app.llm.router import content_hash
from app.models.events import Event
from app.models.llm import LlmCall


async def test_a_cached_list_is_asked_again(db, make, monkeypatch):
    """Rows cached before `llm_json` refused a list would skip the venue forever."""
    await make.event(venue_name="Kopli 116")
    answer = {"venue_name": None, "venue_address": "Kopli 116"}
    monkeypatch.setattr(venue_extract, "llm_available", lambda: True)
    monkeypatch.setattr(
        venue_extract, "llm_json", AsyncMock(return_value=(answer, "groq/m"))
    )
    db.add(
        LlmCall(
            task="venue_extract",
            content_hash=content_hash(venue_extract._build_prompt("Kopli 116")),
            provider="groq",
            model="m",
            response_json=[answer],
        )
    )
    await db.flush()

    await extract_address_from_venue_name(db)

    assert await db.scalar(select(Event.venue_address)) == "Kopli 116"
