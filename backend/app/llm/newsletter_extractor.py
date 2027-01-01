"""LLM extractor: inbound newsletter email → raw events."""

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.core import TALLINN_TZ
from app.constants.ingestion import SOURCE_KIND_INBOUND_EMAIL, SOURCE_SLUG_NEWSLETTER
from app.constants.llm import (
    LLM_TASK_NEWSLETTER,
    NEWSLETTER_BODY_MAX_LEN,
    NEWSLETTER_SUBJECT_MAX_LEN,
)
from app.llm.prompts import escape_prompt_delimiters, prompt_template
from app.llm.router import llm_json_or_none
from app.models.ingestion import RawEvent, RawInboundEmail, Source

log = logging.getLogger(__name__)


async def _get_or_create_newsletter_source(db: AsyncSession) -> Source:
    # Use INSERT ... ON CONFLICT DO NOTHING to avoid race conditions under concurrency.
    stmt = (
        pg_insert(Source)
        .values(
            slug=SOURCE_SLUG_NEWSLETTER,
            kind=SOURCE_KIND_INBOUND_EMAIL,
            config={},
        )
        .on_conflict_do_nothing(index_elements=["slug"])
    )
    await db.execute(stmt)
    await db.flush()
    source = await db.scalar(
        select(Source).where(Source.slug == SOURCE_SLUG_NEWSLETTER)
    )
    assert source is not None, f"Source {SOURCE_SLUG_NEWSLETTER!r} missing after upsert"
    return source


def is_valid_event(item: Any) -> bool:
    return isinstance(item, dict) and bool(item.get("title"))


def newsletter_prompt_fields(subject: str, text_body: str) -> dict[str, str]:
    """What the newsletter template's placeholders take for one email."""
    return {
        "subject": escape_prompt_delimiters(subject[:NEWSLETTER_SUBJECT_MAX_LEN]),
        "body": escape_prompt_delimiters(text_body[:NEWSLETTER_BODY_MAX_LEN]),
    }


def read_newsletter_events(raw: dict[str, Any]) -> list[Any]:
    """The items in an LLM answer; the caller skips an invalid one. No ``events`` key
    means no items. Raises ValueError when ``events`` is not a list."""
    events = raw.get("events", [])
    if not isinstance(events, list):
        raise ValueError("events is not a list")
    return events


async def extract_events_from_email(
    db: AsyncSession,
    *,
    email_id: int,
    subject: str,
    text_body: str,
) -> int:
    """Extract structured events from email via LLM; persist as RawEvents.

    Returns the number of events extracted.
    """
    prompt = prompt_template(LLM_TASK_NEWSLETTER).format(
        **newsletter_prompt_fields(subject, text_body)
    )

    response = await llm_json_or_none(
        LLM_TASK_NEWSLETTER,
        prompt,
        db,
        context=f"Newsletter LLM extraction failed for email {email_id}",
    )
    if response is None:
        await _mark_processed(db, email_id)
        return 0
    raw, _model = response

    try:
        events = read_newsletter_events(raw)
    except ValueError:
        log.warning("LLM returned non-list events for email %d", email_id)
        await _mark_processed(db, email_id)
        return 0

    source = await _get_or_create_newsletter_source(db)
    count = 0
    for idx, item in enumerate(events):
        if not is_valid_event(item):
            continue
        raw_event = RawEvent(
            source_id=source.id,
            external_id=f"email-{email_id}-{idx}",
            payload={"inbound_email_id": email_id, **item},
        )
        db.add(raw_event)
        count += 1

    await _mark_processed(db, email_id)
    await db.flush()
    log.info("Extracted %d event(s) from newsletter email %d", count, email_id)
    return count


async def _mark_processed(db: AsyncSession, email_id: int) -> None:
    email = await db.get(RawInboundEmail, email_id)
    if email:
        email.processed_at = datetime.now(TALLINN_TZ)
