"""A provider dry run: tries an admin's draft settings for one LLM provider on the newest
classify inputs, to show that the model answers and that max tokens is enough.

It asks that provider alone, whether the chain lists it or not. Its `llm_calls` rows
have a task label of their own, which no cache lookup returns.
"""

import logging
from asyncio import sleep, timeout
from dataclasses import dataclass
from time import monotonic
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app._generated.shared_constants import (
    DRY_RUN_VERDICT_FAIL,
    DRY_RUN_VERDICT_PASS,
    DRY_RUN_VERDICT_TRUNCATED,
)
from app.constants.http import HEADER_RETRY_AFTER
from app.constants.llm import (
    GROQ_LIMIT_HEADER,
    GROQ_LIMIT_UNITS,
    GROQ_REMAINING_HEADER,
    GROQ_UNIT_REQUESTS,
    GROQ_UNIT_TOKENS,
    LLM_DRY_RUN_ERROR_NO_CATEGORY,
    LLM_DRY_RUN_ERROR_UNEXPECTED,
    LLM_DRY_RUN_ERROR_OUT_OF_TIME,
    LLM_DRY_RUN_FACTS_TIMEOUT_SECONDS,
    LLM_DRY_RUN_MAX_SECONDS,
    LLM_FAILURE_RATE_LIMITED,
    LLM_FAILURE_TRUNCATED,
    LLM_PROVIDER_GROQ,
    LLM_PROVIDERS,
    LLM_TASK_CLASSIFY,
    LLM_TASK_PROVIDER_DRY_RUN,
)
from app.constants.runtime_config import (
    ERROR_PROVIDER_DRY_RUN_NO_KEY,
    RUNTIME_KEY_LLM_PROVIDER,
    RUNTIME_KEY_PROMPT,
)
from app.ingestion.http_client import parse_retry_after, read_json
from app.llm.prompt_dry_run import Sample, load_samples
from app.llm.prompts import prompt_template
from app.llm.router import (
    ProviderReply,
    ask_provider,
    chain_available,
    llm_http_client,
    model_info_request,
)
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.llm import ProviderSettings
from app.runtime_config.registry import RUNTIME_VALUES

log = logging.getLogger(__name__)


class ProviderHasNoKey(Exception):
    """The provider can't be asked anything here."""


@dataclass(frozen=True)
class _Verdict:
    verdict: str
    error: str | None
    completion_tokens: int | None = None


class _Run:
    """One draft on its way through the samples: when it must end, and what Groq's
    headers last said about the account."""

    def __init__(
        self,
        db: AsyncSession,
        provider: str,
        tuned: ProviderSettings,
        http_client: httpx.AsyncClient,
    ) -> None:
        self._db = db
        self._provider = provider
        self._tuned = tuned
        self._http_client = http_client
        self._deadline = monotonic() + LLM_DRY_RUN_MAX_SECONDS
        self._left: dict[str, dict[str, int] | None] = {}

    def _time_left(self) -> float:
        return self._deadline - monotonic()

    async def _ask(self, prompt: str, event_id: int | None) -> ProviderReply:
        reply = await ask_provider(
            self._provider,
            self._tuned,
            prompt,
            task=LLM_TASK_PROVIDER_DRY_RUN,
            event_id=event_id,
            http_client=self._http_client,
        )
        if reply is None:  # the key was there when the run began
            raise ProviderHasNoKey
        self._db.add(reply.record)
        for unit in GROQ_LIMIT_UNITS:
            self._left[unit] = _quota(reply.headers, unit) or self._left.get(unit)
        return reply

    def _pause(self, reply: ProviderReply) -> float | None:
        """How long to wait before trying a rate-limited sample again, or None when
        the run would end first."""
        if reply.record.failure_reason != LLM_FAILURE_RATE_LIMITED:
            return None
        pause = parse_retry_after(reply.headers.get(HEADER_RETRY_AFTER))
        return pause if pause is not None and pause < self._time_left() else None

    async def _verdict(self, sample: Sample, prompt: str) -> _Verdict:
        reply = await self._ask(prompt, sample.source.event_id)
        pause = self._pause(reply)
        if pause is not None:
            await sleep(pause)
            reply = await self._ask(prompt, sample.source.event_id)
        return _judged(sample, self._tuned, reply)

    async def try_sample(self, sample: Sample, prompt: str) -> dict[str, Any]:
        verdict = _Verdict(DRY_RUN_VERDICT_FAIL, LLM_DRY_RUN_ERROR_OUT_OF_TIME)
        time_left = self._time_left()
        try:
            if time_left > 0:
                async with timeout(time_left):
                    verdict = await self._verdict(sample, prompt)
        except TimeoutError:
            log.warning("provider dry run out of time: provider=%s", self._provider)
        except Exception:
            log.exception("provider dry run raised: provider=%s", self._provider)
            verdict = _Verdict(DRY_RUN_VERDICT_FAIL, LLM_DRY_RUN_ERROR_UNEXPECTED)
        return {
            "id": sample.call_id,
            "label": sample.source.label,
            "verdict": verdict.verdict,
            "completion_tokens": verdict.completion_tokens,
            "max_tokens": self._tuned.max_tokens,
            "error": verdict.error,
        }

    async def _context_window(self) -> int | None:
        request = model_info_request(self._provider, self._tuned.model)
        if request is None:
            return None
        url, headers = request
        try:
            # One attempt, not http_get's retries: the admin is waiting for the samples.
            resp = await self._http_client.get(
                url, headers=headers, timeout=LLM_DRY_RUN_FACTS_TIMEOUT_SECONDS
            )
            resp.raise_for_status()
            return int(read_json(resp)["context_window"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return None

    async def facts(self) -> dict[str, Any]:
        """What the provider says about the model and the account. Groq only: Cloudflare
        reports none of it."""
        if self._provider != LLM_PROVIDER_GROQ or not self._left:
            return _facts()
        return _facts(
            await self._context_window(),
            self._left[GROQ_UNIT_REQUESTS],
            self._left[GROQ_UNIT_TOKENS],
        )


def _facts(
    context_window: int | None = None,
    requests_today: dict[str, int] | None = None,
    tokens_this_minute: dict[str, int] | None = None,
) -> dict[str, Any]:
    return {
        "context_window": context_window,
        "requests_today": requests_today,
        "tokens_this_minute": tokens_this_minute,
    }


def _quota(headers: httpx.Headers, unit: str) -> dict[str, int] | None:
    try:
        return {
            "left": int(headers[GROQ_REMAINING_HEADER.format(unit=unit)]),
            "limit": int(headers[GROQ_LIMIT_HEADER.format(unit=unit)]),
        }
    except (KeyError, ValueError):
        return None


def _judged(sample: Sample, tuned: ProviderSettings, reply: ProviderReply) -> _Verdict:
    tokens = reply.record.completion_tokens
    if reply.answer is None:
        if reply.record.failure_reason != LLM_FAILURE_TRUNCATED:
            return _Verdict(DRY_RUN_VERDICT_FAIL, reply.error, tokens)
        # Groq gives no count with a cut-off answer, but the model used all it had.
        used = tuned.max_tokens if tokens is None else tokens
        return _Verdict(DRY_RUN_VERDICT_TRUNCATED, reply.error, used)
    # Classify's parser reads any object, with defaults for what is missing. The prompt
    # asks for at least one category, so an answer without one didn't follow it.
    if not sample.source.read(reply.answer)["categories"]:
        return _Verdict(DRY_RUN_VERDICT_FAIL, LLM_DRY_RUN_ERROR_NO_CATEGORY, tokens)
    return _Verdict(DRY_RUN_VERDICT_PASS, None, tokens)


async def dry_run_provider(
    db: AsyncSession, entry: RuntimeValue, draft: dict[str, Any]
) -> dict[str, Any]:
    """Send the classify prompt that applies now for each sample to the provider, with
    the settings `draft`. One at a time: Groq counts the prompt and max tokens against
    its budget for the minute, so the samples together would go over it. Commits the
    calls' `llm_calls` rows, and nothing else."""
    provider = next(
        p for p in LLM_PROVIDERS if RUNTIME_KEY_LLM_PROVIDER.format(name=p) == entry.key
    )
    if not chain_available([provider]):
        raise ProviderHasNoKey(ERROR_PROVIDER_DRY_RUN_NO_KEY.format(label=entry.label))
    prompt_entry = RUNTIME_VALUES[RUNTIME_KEY_PROMPT.format(task=LLM_TASK_CLASSIFY)]
    samples = await load_samples(db, prompt_entry, LLM_TASK_CLASSIFY)
    # Give the connection back: the provider may take a minute to answer.
    await db.commit()
    template = prompt_template(LLM_TASK_CLASSIFY)
    async with llm_http_client() as http_client:
        run = _Run(db, provider, entry.checked(draft), http_client)
        judged = [
            await run.try_sample(sample, template.format(**sample.source.fields))
            for sample in samples
        ]
        facts = await run.facts()
    await db.commit()
    return {"samples": judged, **facts}
