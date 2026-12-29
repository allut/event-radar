"""A prompt dry run: tries an admin's draft prompt on a task's recent inputs, next to
the answers the task stored for them.

`llm_calls` keeps a hash of each prompt, not the prompt. So an input counts as an
answer's own only when it rebuilds that hash with a prompt that was really in force.
That leaves out an event edited since, and the answers of earlier dry runs.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, load_only, selectinload
from sqlalchemy.sql.base import ExecutableOption

from app._generated.shared_constants import (
    DRY_RUN_VERDICT_DIFFERS,
    DRY_RUN_VERDICT_FAIL,
    DRY_RUN_VERDICT_PASS,
    LLM_DRY_RUN_SAMPLES,
)
from app.constants.admin import RUNTIME_VALUE_ADMIN_ACTIONS
from app.constants.core import TALLINN_TZ
from app.constants.llm import (
    LLM_BATCH_FANOUT_CONCURRENCY,
    LLM_DRY_RUN_ERROR_REJECTED,
    LLM_DRY_RUN_ERROR_UNEXPECTED,
    LLM_DRY_RUN_PAST_PROMPTS,
    LLM_DRY_RUN_RAW_EVENT_DAYS,
    LLM_DRY_RUN_SCAN_INPUTS,
    LLM_DRY_RUN_SCAN_PAIRS,
    LLM_DRY_RUN_SCAN_ROWS,
    LLM_TASK_CLASSIFY,
    LLM_TASK_DEDUP,
    LLM_TASK_NEWSLETTER,
    LLM_TASK_PROMOTION_RESTRICTION,
    LLM_TASK_VENUE_EXTRACT,
)
from app.constants.runtime_config import RUNTIME_KEY_PROMPT
from app.dedup.llm_tiebreaker import dedup_prompt_fields, verdict_confirms
from app.dedup.passes import pair_prefilter
from app.ingestion.geocode.venue_extract import (
    is_suspect_venue_name,
    read_venue_answer,
    venue_prompt_fields,
)
from app.llm.classifier import classify_prompt_fields, read_classification
from app.llm.newsletter_extractor import (
    is_valid_event,
    newsletter_prompt_fields,
    read_newsletter_events,
)
from app.llm.prompts import prompt_template
from app.llm.router import (
    LLMError,
    cached_answer_filter,
    content_hash,
    llm_http_client,
    llm_json,
    prefetch_llm_cache,
)
from app.models.audit import AdminAction
from app.models.events import Event
from app.models.ingestion import RawEvent, RawInboundEmail
from app.models.llm import LlmCall
from app.promotions.restriction import (
    read_restriction,
    restriction_prompt_fields,
)
from app.runtime_config.entry import RuntimeValue

log = logging.getLogger(__name__)


@dataclass
class PromptInput:
    """One input of a task. `fields` fill its template, and `read` is the task's own
    parser, which raises on an answer it rejects."""

    label: str
    fields: dict[str, str]
    read: Callable[[dict[str, Any]], dict[str, Any]]
    event_id: int | None = None
    _hashes: set[str] = field(default_factory=set)

    def made(self, call: LlmCall, templates: Sequence[str]) -> bool:
        """Whether this input, in one of `templates`, is what `call` was sent."""
        if not self._hashes:
            self._hashes = {content_hash(t.format(**self.fields)) for t in templates}
        return call.content_hash in self._hashes


@dataclass
class Sample:
    call_id: int
    source: PromptInput
    stored: dict[str, Any]


# Each stored answer with the inputs that may have made it, newest answer first.
_Matches = Iterable[tuple[LlmCall, Iterable[PromptInput]]]


def _event_ids(calls: Sequence[LlmCall]) -> set[int]:
    return {call.event_id for call in calls if call.event_id is not None}


async def _events_by_id(
    db: AsyncSession, ids: set[int], *options: ExecutableOption
) -> dict[int, Event]:
    # The prompts read the linked venue; a lazy load there raises under async.
    rows = await db.scalars(
        select(Event)
        .options(selectinload(Event.venue), *options)
        .where(Event.id.in_(ids))
    )
    return {event.id: event for event in rows}


async def _event_inputs(
    db: AsyncSession,
    calls: Sequence[LlmCall],
    fields: Callable[[Event], dict[str, str]],
    read: Callable[[dict[str, Any], Event], dict[str, Any]],
) -> _Matches:
    """For a task about one event. Builds its input only once an answer about it is
    looked at: a description can take milliseconds to parse."""
    events = await _events_by_id(db, _event_ids(calls))

    @cache
    def _build(event_id: int) -> PromptInput:
        event = events[event_id]
        return PromptInput(
            label=event.title_orig,
            fields=fields(event),
            read=lambda raw: read(raw, event),
            event_id=event_id,
        )

    return (
        (call, [_build(call.event_id)])
        for call in calls
        if call.event_id is not None and call.event_id in events
    )


async def _classify_inputs(db: AsyncSession, calls: Sequence[LlmCall]) -> _Matches:
    def _read(raw: dict[str, Any], event: Event) -> dict[str, Any]:
        parsed = read_classification(raw, event)
        if parsed["why_go_localized"] is not None:
            del parsed["why_go_bullets"]  # its English bullets again
        return parsed

    return await _event_inputs(db, calls, classify_prompt_fields, _read)


async def _restriction_inputs(db: AsyncSession, calls: Sequence[LlmCall]) -> _Matches:
    def _read(raw: dict[str, Any], _event: Event) -> dict[str, Any]:
        restriction = read_restriction(raw)
        if restriction is None:
            raise ValueError("promotion_restriction is not an allowed value")
        return {"promotion_restriction": restriction}

    return await _event_inputs(db, calls, restriction_prompt_fields, _read)


async def _dedup_inputs(db: AsyncSession, calls: Sequence[LlmCall]) -> _Matches:
    """An answer names only the pair's first event, so its partners are looked up the
    way the dedup pass finds them."""
    a, b = aliased(Event), aliased(Event)
    pairs = (
        await db.execute(
            select(a.id, b.id)
            .join(b, pair_prefilter(a, b))
            .where(a.id.in_(_event_ids(calls)))
            .order_by(a.id.desc(), b.id)
            .limit(LLM_DRY_RUN_SCAN_PAIRS)
        )
    ).all()
    partners: dict[int | None, list[int]] = {}
    for a_id, b_id in pairs:
        partners.setdefault(a_id, []).append(b_id)
    events = await _events_by_id(
        db,
        {event_id for pair in pairs for event_id in pair},
        load_only(Event.title_orig, Event.starts_at, Event.venue_id, Event.venue_name),
    )
    fragments: dict[int, tuple[str, str, str]] = {}

    @cache
    def _build(a_id: int) -> list[PromptInput]:
        first = events[a_id]
        return [
            PromptInput(
                label=f"{first.title_orig} / {second.title_orig}",
                fields=dedup_prompt_fields(first, second, fragments),
                read=lambda raw: {"same": verdict_confirms(raw)},
                event_id=a_id,
            )
            for second in (events[b_id] for b_id in partners[a_id])
        ]

    return (
        (call, _build(call.event_id))
        for call in calls
        if call.event_id is not None and call.event_id in partners
    )


async def _venue_inputs(db: AsyncSession, calls: Sequence[LlmCall]) -> _Matches:
    """The pass moves an address it finds out of the event's venue name, so the name
    it read is left only in the raw listing."""
    tried = await db.scalars(
        select(Event.venue_name)
        .where(Event.venue_extract_attempted_at.is_not(None))
        .order_by(Event.venue_extract_attempted_at.desc())
        .limit(LLM_DRY_RUN_SCAN_INPUTS)
    )
    since = datetime.now(TALLINN_TZ) - timedelta(days=LLM_DRY_RUN_RAW_EVENT_DAYS)
    # Fienta's listing holds the venue as an object, the scraped ones as text.
    venue = func.coalesce(
        RawEvent.payload["venue"]["name"].astext, RawEvent.payload["venue"].astext
    )
    listed = await db.scalars(
        select(venue).where(RawEvent.fetched_at >= since).distinct()
    )
    names = {*tried, *listed}

    def _build(name: str) -> PromptInput:
        def _read(raw: dict[str, Any]) -> dict[str, Any]:
            venue_name, venue_address = read_venue_answer(raw, name)
            return {"venue_name": venue_name, "venue_address": venue_address}

        return PromptInput(label=name, fields=venue_prompt_fields(name), read=_read)

    inputs = [_build(name) for name in names if name and is_suspect_venue_name(name)]
    return ((call, inputs) for call in calls)


async def _newsletter_inputs(db: AsyncSession, calls: Sequence[LlmCall]) -> _Matches:
    def _read(raw: dict[str, Any]) -> dict[str, Any]:
        events = read_newsletter_events(raw)
        return {"events": [event for event in events if is_valid_event(event)]}

    emails = await db.execute(
        select(RawInboundEmail.subject, RawInboundEmail.raw_payload["text"].astext)
        .order_by(RawInboundEmail.received_at.desc())
        .limit(LLM_DRY_RUN_SCAN_INPUTS)
    )
    inputs = [
        PromptInput(
            label=subject,
            fields=newsletter_prompt_fields(subject, body or ""),
            read=_read,
        )
        for subject, body in emails
    ]
    return ((call, inputs) for call in calls)


_INPUTS: dict[str, Callable[[AsyncSession, Sequence[LlmCall]], Awaitable[_Matches]]] = {
    LLM_TASK_CLASSIFY: _classify_inputs,
    LLM_TASK_DEDUP: _dedup_inputs,
    LLM_TASK_VENUE_EXTRACT: _venue_inputs,
    LLM_TASK_NEWSLETTER: _newsletter_inputs,
    LLM_TASK_PROMOTION_RESTRICTION: _restriction_inputs,
}


async def _templates_in_force(
    db: AsyncSession, entry: RuntimeValue, task: str
) -> list[str]:
    """The prompts `task` may have sent: the one that applies, the repo default and
    those an admin saved before."""
    results = await db.scalars(
        select(AdminAction.result)
        .where(
            AdminAction.action.in_(RUNTIME_VALUE_ADMIN_ACTIONS),
            AdminAction.target == entry.key,
        )
        .order_by(AdminAction.created_at.desc(), AdminAction.id.desc())
        .limit(LLM_DRY_RUN_PAST_PROMPTS)
    )
    templates = [prompt_template(task), entry.default]
    for result in results:
        for past in (result["new"], result["old"]):
            try:
                templates.append(entry.checked(past))
            except ValueError:  # no override, or one today's code can't fill in
                continue
    return list(dict.fromkeys(templates))


async def load_samples(
    db: AsyncSession, entry: RuntimeValue, task: str
) -> list[Sample]:
    """The inputs behind the task's newest answers, each with its newest one."""
    calls = (
        await db.scalars(
            select(LlmCall)
            .where(LlmCall.task == task, cached_answer_filter())
            .order_by(LlmCall.created_at.desc(), LlmCall.id.desc())
            .limit(LLM_DRY_RUN_SCAN_ROWS)
        )
    ).all()
    templates = await _templates_in_force(db, entry, task)
    samples: list[Sample] = []
    for call, inputs in await _INPUTS[task](db, calls):
        # Let other requests in: a long scan parses many descriptions.
        await asyncio.sleep(0)
        source = next((i for i in inputs if i.made(call, templates)), None)
        if source is None or any(sample.source is source for sample in samples):
            continue
        try:
            stored = source.read(call.response_json or {})
        except Exception:  # an answer the task itself couldn't use
            continue
        samples.append(Sample(call.id, source, stored))
        if len(samples) == LLM_DRY_RUN_SAMPLES:
            break
    return samples


def _judged(
    sample: Sample, draft: dict[str, Any] | None, error: str | None
) -> dict[str, Any]:
    changed = (
        [name for name, value in draft.items() if value != sample.stored.get(name)]
        if draft is not None
        else []
    )
    verdict = DRY_RUN_VERDICT_DIFFERS if changed else DRY_RUN_VERDICT_PASS
    return {
        "id": sample.call_id,
        "label": sample.source.label,
        "verdict": DRY_RUN_VERDICT_FAIL if draft is None else verdict,
        "stored": sample.stored,
        "draft": draft,
        "changed": changed,
        "error": error,
    }


async def dry_run_prompt(
    db: AsyncSession, entry: RuntimeValue, draft: str
) -> dict[str, Any]:
    """Send `draft` for each sample through the live provider chain, and compare what
    the task's parser makes of each answer with the stored one. Commits the calls'
    `llm_calls` rows, and nothing else."""
    task = next(t for t in _INPUTS if RUNTIME_KEY_PROMPT.format(task=t) == entry.key)
    samples = await load_samples(db, entry, task)
    prompts = [draft.format(**sample.source.fields) for sample in samples]
    prefetched_cache = await prefetch_llm_cache(db, prompts)
    # Give the connection back: the providers may take a minute to answer.
    await db.commit()
    semaphore = asyncio.Semaphore(LLM_BATCH_FANOUT_CONCURRENCY)

    async def _try(
        sample: Sample, prompt: str, http_client: httpx.AsyncClient
    ) -> dict[str, Any]:
        async with semaphore:
            try:
                raw, _model = await llm_json(
                    task,
                    prompt,
                    db,
                    event_id=sample.source.event_id,
                    prefetched_cache=prefetched_cache,
                    http_client=http_client,
                )
            except LLMError as exc:
                return _judged(sample, None, str(exc))
        try:
            return _judged(sample, sample.source.read(raw), None)
        except Exception as exc:  # the task's parser rejects the answer
            reason = LLM_DRY_RUN_ERROR_REJECTED.format(reason=exc)
            return _judged(sample, None, reason)

    async with llm_http_client() as http_client:
        results = await asyncio.gather(
            *(_try(s, prompt, http_client) for s, prompt in zip(samples, prompts)),
            return_exceptions=True,
        )
    await db.commit()
    judged = []
    for sample, result in zip(samples, results):
        if isinstance(result, BaseException):
            log.error("prompt dry run raised: task=%s", task, exc_info=result)
            result = _judged(sample, None, LLM_DRY_RUN_ERROR_UNEXPECTED)
        judged.append(result)
    return {"samples": judged}
