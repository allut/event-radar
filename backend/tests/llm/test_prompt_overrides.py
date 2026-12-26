"""Each LLM task sends the prompt that applies now, so an admin's override reaches
the model without a deploy, and a running job from its next item."""

import http
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.constants.core import TALLINN_TZ
from app.dedup.llm_tiebreaker import run_dedup_pass_llm
from app.ingestion.geocode.venue_extract import extract_address_from_venue_name
from app.llm import router
from app.llm.classifier import classify_event, classify_pending
from app.llm.newsletter_extractor import extract_events_from_email
from app.models.events import Event
from app.promotions.restriction import assess_events
from app.runtime_config.registry import RUNTIME_VALUES

ADDED = "Added by an admin."
Override = Callable[[str], None]


@pytest.fixture
def post(patch_client, monkeypatch) -> AsyncMock:
    """The mocked LLM HTTP call: every provider answers with an empty object."""
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_test")
    response = MagicMock(status_code=http.HTTPStatus.OK)
    response.json.return_value = {
        "choices": [{"message": {"content": json.dumps({})}}],
        "usage": {},
    }
    return patch_client(router, response)


@pytest.fixture
def add_to_prompt(override_runtime_value) -> Override:
    """Factory: override a task's prompt with its repo default plus a line."""

    def _add(task: str) -> None:
        key = f"prompts.{task}"
        override_runtime_value(key, f"{RUNTIME_VALUES[key].default}\n{ADDED}")

    return _add


def sent(post: AsyncMock) -> list[str]:
    return [
        call.kwargs["json"]["messages"][0]["content"] for call in post.await_args_list
    ]


async def _events(db: AsyncSession) -> list[Event]:
    """Every event with its venue, which the prompts read."""
    rows = await db.scalars(
        select(Event).options(selectinload(Event.venue)).order_by(Event.id)
    )
    return list(rows.all())


async def test_classify(db, make, post, add_to_prompt):
    await make.event(title_orig="Jazz Night", status="draft")
    [event] = await _events(db)
    add_to_prompt("classify")
    await classify_event(event, db)
    [prompt] = sent(post)
    assert prompt.endswith(ADDED)
    assert "<title>\nJazz Night\n</title>" in prompt


async def test_dedup(db, make, post, add_to_prompt):
    tomorrow = datetime.now(TALLINN_TZ) + timedelta(days=1)  # inside its window
    for title in ("Jazz Night 1", "Jazz Night 2"):
        await make.event(
            title_orig=title, starts_at=tomorrow, venue_name="Hall", status="draft"
        )
    add_to_prompt("dedup")
    await run_dedup_pass_llm(db)
    [prompt] = sent(post)
    assert prompt.endswith(ADDED)
    assert "<title_a>Jazz Night 1</title_a>" in prompt


async def test_venue_extract(db, make, post, add_to_prompt):
    await make.event(venue_name="Kopli 116")
    add_to_prompt("venue_extract")
    await extract_address_from_venue_name(db)
    [prompt] = sent(post)
    assert prompt.endswith(ADDED)
    assert "<venue>\nKopli 116\n</venue>" in prompt


async def test_newsletter_extract(db, post, add_to_prompt):
    add_to_prompt("newsletter_extract")
    await extract_events_from_email(
        db, email_id=1, subject="This week", text_body="Jazz on Friday"
    )
    [prompt] = sent(post)
    assert prompt.endswith(ADDED)
    assert "<email_body>\nJazz on Friday\n</email_body>" in prompt


async def test_promotion_restriction(db, make, post, add_to_prompt):
    await make.event(title_orig="Poker Night")
    add_to_prompt("promo_restriction")
    await assess_events(db, await _events(db))
    [prompt] = sent(post)
    assert prompt.endswith(ADDED)
    assert "<title>\nPoker Night\n</title>" in prompt


def _change_during_first_call(post: AsyncMock, change: Callable[[], None]) -> None:
    answer = post.return_value

    def _answer(*_, **__) -> MagicMock:
        change()
        return answer

    post.side_effect = _answer


async def _classify_batch(db: AsyncSession) -> None:
    await classify_pending(db)


async def _extract_venues(db: AsyncSession) -> None:
    await extract_address_from_venue_name(db)


async def _assess(db: AsyncSession) -> None:
    await assess_events(db, await _events(db))


@pytest.mark.parametrize(
    ("task", "job"),
    [
        ("classify", _classify_batch),
        ("venue_extract", _extract_venues),
        ("promo_restriction", _assess),
    ],
)
async def test_a_running_job_uses_a_new_prompt_from_its_next_item(
    db, make, post, add_to_prompt, task, job
):
    for street in ("Kopli 116", "Kopli 118"):
        await make.event(venue_name=street, status="draft")
    _change_during_first_call(post, lambda: add_to_prompt(task))
    await job(db)
    first, second = sent(post)
    assert ADDED not in first
    assert second.endswith(ADDED)


async def test_a_running_dedup_pass_uses_a_new_prompt_from_its_next_pair(
    db, make, post, add_to_prompt
):
    now = datetime.now(TALLINN_TZ)
    for days, title in ((1, "Jazz Night"), (10, "Poker Evening")):
        for n in (1, 2):
            await make.event(
                title_orig=f"{title} {n}",
                starts_at=now + timedelta(days=days),
                venue_name="Hall",
                status="draft",
            )
    _change_during_first_call(post, lambda: add_to_prompt("dedup"))
    await run_dedup_pass_llm(db)
    first, second = sent(post)
    assert ADDED not in first
    assert second.endswith(ADDED)
