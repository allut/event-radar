"""LLM provider chain: Groq → Cloudflare Workers AI → Mistral.

Entry point: ``llm_json(task, prompt, db)``

- Tries providers in priority order; skips any whose API key is empty.
- Falls through on 429 (rate limit) and network/parse errors.
- Caches successful responses by content_hash in ``llm_calls`` so identical
  prompts are never re-sent to the LLM.
- Records every attempt (success and failure) for audit.
- Raises ``LLMError`` if all available providers fail.
"""

import hashlib
import http
import json
import logging
from collections.abc import Iterable
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.constants.core import SQL_IN_CHUNK_SIZE
from app.constants.http import AUTHORIZATION_HEADER, BEARER_PREFIX
from app.constants.llm import (
    LLM_FAILURE_BAD_SHAPE,
    LLM_FAILURE_HTTP_ERROR,
    LLM_FAILURE_NETWORK_ERROR,
    LLM_FAILURE_PARSE_ERROR,
    LLM_FAILURE_RATE_LIMITED,
    LLM_FAILURE_TRUNCATED,
    LLM_FINISH_REASON_LENGTH,
    LLM_LOG_CONTENT_EXCERPT_CHARS,
    LLM_MAX_TOKENS,
    LLM_PROVIDERS,
    LLM_REQUEST_TIMEOUT_SECONDS,
)
from app.constants.log_events import LOG_EVENT_LLM_DEGRADED
from app.ingestion.http_client import AsyncRateLimiter

log = logging.getLogger(__name__)


# Per-provider pacing gates, created lazily for providers that set
# ``min_interval_seconds``. Safe as module state: one process runs every job.
_provider_limiters: dict[str, AsyncRateLimiter] = {}


def _provider_limiter(provider: dict[str, Any]) -> AsyncRateLimiter | None:
    interval = provider.get("min_interval_seconds")
    if not interval:
        return None
    limiter = _provider_limiters.get(provider["name"])
    if limiter is None:
        limiter = _provider_limiters[provider["name"]] = AsyncRateLimiter(interval)
    return limiter


class LLMError(Exception):
    """Raised when all configured LLM providers fail."""


class _TruncatedResponse(Exception):
    """A completion stopped at ``max_tokens`` (``finish_reason == "length"``)."""


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def strict_bool(value: Any, default: bool) -> bool:
    """Parse an LLM boolean field. Only real booleans and the strings
    "true"/"false" are understood; a missing key (None) takes ``default``, and
    any other value ALSO takes ``default`` — ``bool("false")`` is True, so the
    old ``bool(raw.get(...))`` turned a stringified "false" into a MERGE in the
    dedup tiebreaker (OWASP audit L-4). Callers pass the fail-safe default for
    their field (explicit/non_event -> True, same -> False)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    return default


def _parse_json_content(content: str) -> dict[str, Any]:
    """``json.loads`` tolerant of a code fence or prose around the object.

    Tries the raw text first, then the outermost ``{...}`` span (which also
    strips a surrounding fence). Raises ``json.JSONDecodeError`` if neither parses.
    """
    try:
        return json.loads(content)  # type: ignore[no-any-return]
    except json.JSONDecodeError as exc:
        start, end = content.find("{"), content.rfind("}")
        if start == -1 or end <= start:
            raise
        try:
            return json.loads(content[start : end + 1])  # type: ignore[no-any-return]
        except json.JSONDecodeError:
            raise exc from None


def _content_excerpt(content: str) -> tuple[str, str]:
    """``(head, tail)`` of an unparseable response for the failure log.

    The tail shows whether an answer followed leaked reasoning or the text
    just stopped (#727). Content short enough to log whole is the head alone.
    """
    n = LLM_LOG_CONTENT_EXCERPT_CHARS
    if len(content) <= 2 * n:
        return content, ""
    return content[:n], content[-n:]


def content_hash(text: str) -> str:
    """Public delegate for ``_content_hash`` — lets other modules derive the
    identical cache key ``llm_json`` stores in ``llm_calls.content_hash``."""
    return _content_hash(text)


async def prefetch_llm_cache(
    db: AsyncSession, prompts: Iterable[str]
) -> dict[str, tuple[dict[str, Any], str]]:
    """Bulk-load the ``llm_calls`` cache for a batch of prompts, keyed by
    content hash, newest successful row winning — the ``prefetched_cache`` a
    fan-out caller hands ``llm_json``. Without it each concurrent ``llm_json``
    runs its own cache ``SELECT`` on the shared session, which an
    ``AsyncSession`` refuses. One query per ``SQL_IN_CHUNK_SIZE`` hashes."""
    from app.models.llm import LlmCall

    hashes = list(dict.fromkeys(_content_hash(p) for p in prompts))
    cache: dict[str, tuple[dict[str, Any], str]] = {}
    for i in range(0, len(hashes), SQL_IN_CHUNK_SIZE):
        rows = (
            await db.execute(
                select(
                    LlmCall.content_hash,
                    LlmCall.response_json,
                    LlmCall.provider,
                    LlmCall.model,
                )
                .where(
                    LlmCall.content_hash.in_(hashes[i : i + SQL_IN_CHUNK_SIZE]),
                    LlmCall.response_json.is_not(None),
                )
                .order_by(LlmCall.created_at)
            )
        ).all()
        for row_hash, response_json, provider, model in rows:
            cache[row_hash] = (response_json, f"{provider}/{model}")
    return cache


def _provider_base_url(provider: dict[str, Any]) -> str:
    """Provider base URL — a literal, or a settings attr when it's deployment-specific
    (Cloudflare Workers AI embeds the account id in the path)."""
    attr = provider.get("base_url_attr")
    if attr:
        return str(getattr(settings, attr, ""))
    return str(provider["base_url"])


def provider_request(
    provider: dict[str, Any], prompt: str
) -> tuple[str, dict[str, str], dict[str, Any]] | None:
    """``(url, headers, json_body)`` of one chat call to ``provider``, or None
    when its key or base URL is unset. ``scripts/llm_provider_probe.py`` sends
    the same request, so a probe answer is what ``llm_json`` would get."""
    api_key: str = getattr(settings, provider["key_attr"], "")
    base_url = _provider_base_url(provider)
    if not api_key or not base_url:
        return None
    payload: dict[str, Any] = {
        "model": provider["model"],
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "max_tokens": provider.get("max_tokens", LLM_MAX_TOKENS),
    }
    payload.update(provider.get("params", {}))
    headers = {AUTHORIZATION_HEADER: f"{BEARER_PREFIX}{api_key}"}
    return f"{base_url}/chat/completions", headers, payload


def llm_http_client() -> httpx.AsyncClient:
    """Build an ``httpx.AsyncClient`` configured for LLM calls, for a batch
    caller (``classify_pending``, ``run_dedup_pass_llm``) to open once and
    reuse across its loop via ``llm_json``'s ``http_client`` param — instead
    of a fresh connection pool + TLS context per event/pair."""
    return httpx.AsyncClient(timeout=LLM_REQUEST_TIMEOUT_SECONDS)


def llm_available() -> bool:
    """True if at least one provider in the chain has an API key configured.

    Lets callers degrade to a non-LLM path (e.g. the dedup pass falling back to
    rule-only clustering) instead of issuing calls that would all fail when no
    key is set — local dev, or lapsed keys in production.
    """
    return any(
        getattr(settings, p["key_attr"], "") and _provider_base_url(p)
        for p in LLM_PROVIDERS
    )


async def llm_json(
    task: str,
    prompt: str,
    db: AsyncSession,
    *,
    event_id: int | None = None,
    prefetched_cache: dict[str, tuple[dict[str, Any], str]] | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[dict[str, Any], str]:
    """Call the LLM provider chain and return ``(result_dict, model_label)``.

    ``model_label`` is ``"{provider}/{model}"`` (e.g. ``"groq/openai/gpt-oss-120b"``).
    On a cache hit the label reflects the provider that originally answered.

    Checks the ``llm_calls`` cache first — either a caller-supplied
    ``prefetched_cache`` dict (keyed by content hash, a plain in-memory lookup
    with no round trip) when a batch caller has already bulk-loaded the cache
    for its whole run, or a per-call ``SELECT`` when it hasn't. On a cache
    miss, tries each provider in order, records the attempt, and returns the
    first successful result.

    Args:
        task: Short label stored in ``llm_calls.task`` (``"dedup"`` or ``"classify"``).
        prompt: Full prompt text (keep ≤600 tokens per project constraints).
        db: Active async DB session. Caller is responsible for committing.
        event_id: Optional event FK for audit traceability.
        prefetched_cache: Optional bulk-loaded cache map from a batch caller —
            when provided, skips the per-call cache ``SELECT`` entirely (see
            ``prefetch_llm_cache``). Required under ``asyncio.gather`` on one session.
        http_client: Optional shared ``httpx.AsyncClient`` from a batch caller —
            when provided, reused instead of opening a fresh connection pool /
            TLS context per call.

    Returns:
        Tuple of (parsed JSON dict, model_label string).

    Raises:
        LLMError: If every available provider fails.
    """
    from app.models.llm import LlmCall

    content_hash = _content_hash(prompt)

    if prefetched_cache is not None:
        hit = prefetched_cache.get(content_hash)
        if hit is not None:
            log.debug(
                "llm cache hit (prefetched): task=%s hash=%.8s", task, content_hash
            )
            return hit
    else:
        # Cache lookup — only consider rows with a successful response; newest first
        cached: LlmCall | None = await db.scalar(
            select(LlmCall)
            .where(
                LlmCall.content_hash == content_hash,
                LlmCall.response_json.is_not(None),
            )
            .order_by(LlmCall.created_at.desc())
            .limit(1)
        )
        if cached is not None:
            log.debug("llm cache hit: task=%s hash=%.8s", task, content_hash)
            model_label = f"{cached.provider}/{cached.model}"
            return cached.response_json, model_label  # type: ignore[return-value]

    errors: list[str] = []

    def _record_attempt_failure(record: LlmCall, reason: str, msg: str) -> None:
        record.failure_reason = reason
        db.add(record)
        errors.append(msg)

    for provider in LLM_PROVIDERS:
        request = provider_request(provider, prompt)
        if request is None:
            continue
        url, headers, payload = request

        record = LlmCall(
            task=task,
            event_id=event_id,
            content_hash=content_hash,
            provider=provider["name"],
            model=provider["model"],
        )

        limiter = _provider_limiter(provider)
        if limiter is not None:
            await limiter.acquire()

        try:
            # Not routed through the shared retrying http_post: the provider
            # fallback chain (LLM_PROVIDERS, tried in order below) IS the retry
            # strategy for this call — tenacity backoff on each provider would
            # fight the chain by delaying the fallback to the next one instead
            # of failing fast into it.
            if http_client is not None:
                resp = await http_client.post(url, headers=headers, json=payload)
            else:
                async with httpx.AsyncClient(
                    timeout=LLM_REQUEST_TIMEOUT_SECONDS
                ) as client:
                    resp = await client.post(url, headers=headers, json=payload)

            if resp.status_code == http.HTTPStatus.TOO_MANY_REQUESTS:
                log.warning(
                    "llm rate-limited: provider=%s task=%s", provider["name"], task
                )
                _record_attempt_failure(
                    record,
                    LLM_FAILURE_RATE_LIMITED,
                    f"{provider['name']}: 429 rate-limited",
                )
                continue

            resp.raise_for_status()
            data = resp.json()
            usage = data.get("usage", {})
            choice = data["choices"][0]
            finish_reason = choice.get("finish_reason")
            content = choice["message"].get("content")
            record.prompt_tokens = usage.get("prompt_tokens")
            record.completion_tokens = usage.get("completion_tokens")
            truncated = finish_reason == LLM_FINISH_REASON_LENGTH
            if not content:
                if truncated:
                    raise _TruncatedResponse("no content before max_tokens")
                raise KeyError("content")
            try:
                result: dict[str, Any] = _parse_json_content(content)
            except json.JSONDecodeError as exc:
                head, tail = _content_excerpt(content)
                log.warning(
                    "llm response parse failed: provider=%s finish_reason=%s "
                    "error=%s len=%d head=%r tail=%r",
                    provider["name"],
                    finish_reason,
                    exc,
                    len(content),
                    head,
                    tail,
                )
                if truncated:
                    raise _TruncatedResponse(str(exc)) from exc
                _record_attempt_failure(
                    record,
                    LLM_FAILURE_PARSE_ERROR,
                    f"{provider['name']}: JSON parse error — {exc}",
                )
                continue

            record.response_json = result
            db.add(record)
            model_label = f"{provider['name']}/{provider['model']}"
            log.debug(
                "llm success: provider=%s task=%s tokens=%s+%s",
                provider["name"],
                task,
                record.prompt_tokens,
                record.completion_tokens,
            )
            return result, model_label

        except _TruncatedResponse as exc:
            log.warning(
                "llm response truncated: provider=%s task=%s completion_tokens=%s",
                provider["name"],
                task,
                record.completion_tokens,
            )
            _record_attempt_failure(
                record, LLM_FAILURE_TRUNCATED, f"{provider['name']}: truncated — {exc}"
            )
        except httpx.HTTPStatusError as exc:
            log.warning(
                "llm HTTP error: provider=%s status=%s",
                provider["name"],
                exc.response.status_code,
            )
            _record_attempt_failure(
                record,
                LLM_FAILURE_HTTP_ERROR,
                f"{provider['name']}: HTTP {exc.response.status_code}",
            )
        except httpx.HTTPError as exc:
            log.warning(
                "llm network error: provider=%s error=%s", provider["name"], exc
            )
            _record_attempt_failure(
                record,
                LLM_FAILURE_NETWORK_ERROR,
                f"{provider['name']}: network error — {exc}",
            )
        except (KeyError, IndexError) as exc:
            log.warning(
                "llm response shape error: provider=%s error=%s", provider["name"], exc
            )
            _record_attempt_failure(
                record,
                LLM_FAILURE_BAD_SHAPE,
                f"{provider['name']}: unexpected response shape — {exc}",
            )

    raise LLMError(
        f"All LLM providers failed for task={task!r}: {'; '.join(errors) or 'no providers configured'}"
    )


async def llm_json_or_none(
    task: str,
    prompt: str,
    db: AsyncSession,
    *,
    event_id: int | None = None,
    context: str,
    prefetched_cache: dict[str, tuple[dict[str, Any], str]] | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[dict[str, Any], str] | None:
    """``llm_json`` for callers that degrade gracefully on total LLM failure.

    Returns None (after logging a warning prefixed with ``context``) instead of
    raising ``LLMError``. Shared by the classifier, dedup tiebreaker, and
    newsletter extractor so each doesn't hand-roll the same try/except.
    """
    try:
        return await llm_json(
            task,
            prompt,
            db,
            event_id=event_id,
            prefetched_cache=prefetched_cache,
            http_client=http_client,
        )
    except LLMError as exc:
        log.warning("%s: %s", context, exc, extra={"event": LOG_EVENT_LLM_DEGRADED})
        return None
