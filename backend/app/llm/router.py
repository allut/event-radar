"""The LLM provider chain, in the order an admin set (app/runtime_config/llm.py).

Entry point: ``llm_json(task, prompt, db)``

- Reads the chain and each provider's settings on every call.
- Tries providers in chain order; skips any whose API key is empty.
- Falls through on 429 (rate limit), network/parse errors and unreadable bodies.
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
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.constants.core import SQL_IN_CHUNK_SIZE
from app.constants.http import AUTHORIZATION_HEADER, BEARER_PREFIX
from app.constants.llm import (
    GROQ_CUT_OFF_PREFIX,
    GROQ_ERROR_NO_JSON,
    LLM_FAILURE_BAD_SHAPE,
    LLM_FAILURE_HTTP_ERROR,
    LLM_FAILURE_NETWORK_ERROR,
    LLM_FAILURE_PARSE_ERROR,
    LLM_FAILURE_RATE_LIMITED,
    LLM_FAILURE_TRUNCATED,
    LLM_FINISH_REASON_LENGTH,
    LLM_LOG_CONTENT_EXCERPT_CHARS,
    LLM_PROVIDERS,
    LLM_REQUEST_TIMEOUT_SECONDS,
    LLM_TASK_PROVIDER_DRY_RUN,
)
from app.constants.log_events import LOG_EVENT_LLM_DEGRADED
from app.constants.runtime_config import (
    RUNTIME_KEY_LLM_PROVIDER,
    RUNTIME_KEY_PROVIDER_CHAIN,
)
from app.ingestion.http_client import read_json
from app.models.llm import LlmCall
from app.runtime_config.llm import ProviderSettings
from app.runtime_config.store import runtime_value

log = logging.getLogger(__name__)


class LLMError(Exception):
    """Raised when all configured LLM providers fail."""


class _TruncatedResponse(Exception):
    """A completion stopped at ``max_tokens`` (``finish_reason == "length"``)."""


class _BadShape(Exception):
    """A 200 whose body holds no completion, such as a gateway's error page."""


@dataclass(frozen=True)
class _Completion:
    content: str | None
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None


def _read_completion(resp: httpx.Response) -> _Completion:
    """The completion in a 200's body. Raises ``_BadShape`` when the body is no JSON
    or has another shape."""
    try:
        body = read_json(resp)
        usage = body.get("usage") or {}
        choice = body["choices"][0]
        content = choice["message"].get("content")
        if not isinstance(content, str | None):
            raise TypeError(f"content is a {type(content).__name__}")
        return _Completion(
            content=content,
            finish_reason=choice.get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        raise _BadShape(f"{type(exc).__name__}: {exc}") from exc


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


def _parse_json_content(content: str) -> Any:
    """``json.loads`` tolerant of a code fence or prose around the object. The
    caller checks that the answer is one.

    Tries the raw text first, then the outermost ``{...}`` span (which also
    strips a surrounding fence) unless that is an item of a list. Raises ``json.JSONDecodeError`` if neither parses.
    """
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        start, end = content.find("{"), content.rfind("}")
        in_list = content[: max(start, 0)].rstrip().endswith("[")
        if start == -1 or end <= start or in_list:
            raise
        try:
            return json.loads(content[start : end + 1])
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


def cached_answer_filter() -> ColumnElement[bool]:
    """The ``llm_calls`` rows whose answer may be reused: only an object, and never a
    provider dry run's. A list cached before ``llm_json`` refused one would fail its
    task on every run."""
    return and_(
        func.jsonb_typeof(LlmCall.response_json) == "object",
        LlmCall.task != LLM_TASK_PROVIDER_DRY_RUN,
    )


async def prefetch_llm_cache(
    db: AsyncSession, prompts: Iterable[str]
) -> dict[str, tuple[dict[str, Any], str]]:
    """Bulk-load the ``llm_calls`` cache for a batch of prompts, keyed by
    content hash, newest successful row winning — the ``prefetched_cache`` a
    fan-out caller hands ``llm_json``. Without it each concurrent ``llm_json``
    runs its own cache ``SELECT`` on the shared session, which an
    ``AsyncSession`` refuses. One query per ``SQL_IN_CHUNK_SIZE`` hashes."""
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
                    cached_answer_filter(),
                )
                .order_by(LlmCall.created_at)
            )
        ).all()
        for row_hash, response_json, provider, model in rows:
            cache[row_hash] = (response_json, f"{provider}/{model}")
    return cache


def _provider_base_url(provider: dict[str, str]) -> str:
    """Provider base URL — a literal, or a settings attr when it's deployment-specific
    (Cloudflare Workers AI embeds the account id in the path)."""
    attr = provider.get("base_url_attr")
    if attr:
        return str(getattr(settings, attr, ""))
    return str(provider["base_url"])


def _provider_connection(name: str) -> tuple[str, dict[str, str]] | None:
    """``(base_url, auth headers)`` of one provider, or None when its base URL or key
    is unset."""
    provider = LLM_PROVIDERS[name]
    api_key: str = getattr(settings, provider["key_attr"], "")
    base_url = _provider_base_url(provider)
    if not (api_key and base_url):
        return None
    return base_url, {AUTHORIZATION_HEADER: f"{BEARER_PREFIX}{api_key}"}


def provider_settings(name: str) -> ProviderSettings:
    """The model and limits that apply to one provider now."""
    current: ProviderSettings = runtime_value(
        RUNTIME_KEY_LLM_PROVIDER.format(name=name)
    )
    return current


def provider_request(
    name: str, tuned: ProviderSettings, prompt: str
) -> tuple[str, dict[str, str], dict[str, Any]] | None:
    """``(url, headers, json_body)`` of one chat call to the provider ``name``,
    or None when its key or base URL is unset. ``scripts/llm_provider_probe.py``
    sends the same request, so a probe answer is what ``llm_json`` would get."""
    connection = _provider_connection(name)
    if connection is None:
        return None
    base_url, headers = connection
    payload: dict[str, Any] = {
        "model": tuned.model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "max_tokens": tuned.max_tokens,
    }
    if tuned.reasoning_effort is not None:
        payload["reasoning_effort"] = tuned.reasoning_effort
    return f"{base_url}/chat/completions", headers, payload


def model_info_request(name: str, model: str) -> tuple[str, dict[str, str]] | None:
    """``(url, headers)`` of what the provider ``name`` says about one model, or None
    when its key or base URL is unset. Of the providers here, only Groq answers it."""
    connection = _provider_connection(name)
    if connection is None:
        return None
    base_url, headers = connection
    return f"{base_url}/models/{quote(model)}", headers


def llm_http_client() -> httpx.AsyncClient:
    """Build an ``httpx.AsyncClient`` configured for LLM calls, for a batch
    caller (``classify_pending``, ``run_dedup_pass_llm``) to open once and
    reuse across its loop via ``llm_json``'s ``http_client`` param — instead
    of a fresh connection pool + TLS context per event/pair."""
    return httpx.AsyncClient(timeout=LLM_REQUEST_TIMEOUT_SECONDS)


def chain_available(chain: Iterable[str]) -> bool:
    """True if at least one provider of ``chain`` has an API key configured."""
    return any(_provider_connection(name) is not None for name in chain)


def llm_available() -> bool:
    """True if at least one provider in the current chain has an API key configured.

    Lets callers degrade to a non-LLM path (e.g. the dedup pass falling back to
    rule-only clustering) instead of issuing calls that would all fail when no
    key is set — local dev, or lapsed keys in production.
    """
    return chain_available(runtime_value(RUNTIME_KEY_PROVIDER_CHAIN))


def _groq_cut_off(resp: httpx.Response) -> bool:
    """Whether an error response is Groq's for an answer cut off at max_tokens. In JSON
    mode Groq checks the answer itself, so it sends a 400 and not a
    ``finish_reason``. The same code with some text in ``failed_generation`` means the
    model wrote something that is no JSON."""
    try:
        error = read_json(resp)["error"]
        written = error["failed_generation"]
        return error["code"] == GROQ_ERROR_NO_JSON and (
            not written or written.startswith(GROQ_CUT_OFF_PREFIX)
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


@dataclass(frozen=True)
class ProviderReply:
    """What one provider made of one prompt. `record` is its `llm_calls` row, which the
    caller adds. `answer` is None on a failure, and `error` then says why."""

    record: LlmCall
    answer: dict[str, Any] | None = None
    error: str | None = None
    # Empty when no HTTP response came.
    headers: httpx.Headers = field(default_factory=httpx.Headers)


async def ask_provider(
    provider: str,
    tuned: ProviderSettings,
    prompt: str,
    *,
    task: str,
    event_id: int | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> ProviderReply | None:
    """Send ``prompt`` to one provider, once, with the settings ``tuned``. None when
    its key or base URL is unset."""
    request = provider_request(provider, tuned, prompt)
    if request is None:
        return None
    url, headers, payload = request

    record = LlmCall(
        task=task,
        event_id=event_id,
        content_hash=_content_hash(prompt),
        provider=provider,
        model=tuned.model,
    )
    resp: httpx.Response | None = None

    def _failed(reason: str, msg: str) -> ProviderReply:
        record.failure_reason = reason
        return ProviderReply(
            record,
            error=f"{provider}: {msg}",
            headers=resp.headers if resp is not None else httpx.Headers(),
        )

    try:
        # Not routed through the shared retrying http_post: the caller decides what
        # a failure means. For llm_json the fallback chain (each provider tried in
        # order) IS the retry strategy, and tenacity backoff on each provider would
        # delay the fallback instead of failing fast into it.
        if http_client is not None:
            resp = await http_client.post(url, headers=headers, json=payload)
        else:
            async with httpx.AsyncClient(timeout=LLM_REQUEST_TIMEOUT_SECONDS) as client:
                resp = await client.post(url, headers=headers, json=payload)

        if resp.status_code == http.HTTPStatus.TOO_MANY_REQUESTS:
            log.warning("llm rate-limited: provider=%s task=%s", provider, task)
            return _failed(LLM_FAILURE_RATE_LIMITED, "429 rate-limited")

        resp.raise_for_status()
        completion = _read_completion(resp)
        content = completion.content
        record.prompt_tokens = completion.prompt_tokens
        record.completion_tokens = completion.completion_tokens
        truncated = completion.finish_reason == LLM_FINISH_REASON_LENGTH
        if not content:
            if truncated:
                raise _TruncatedResponse("no content before max_tokens")
            raise _BadShape("no content")
        try:
            result = _parse_json_content(content)
        except json.JSONDecodeError as exc:
            head, tail = _content_excerpt(content)
            log.warning(
                "llm response parse failed: provider=%s finish_reason=%s "
                "error=%s len=%d head=%r tail=%r",
                provider,
                completion.finish_reason,
                exc,
                len(content),
                head,
                tail,
            )
            if truncated:
                raise _TruncatedResponse(str(exc)) from exc
            return _failed(LLM_FAILURE_PARSE_ERROR, f"JSON parse error — {exc}")

        if not isinstance(result, dict):
            log.warning(
                "llm response is not a JSON object: provider=%s task=%s type=%s",
                provider,
                task,
                type(result).__name__,
            )
            return _failed(
                LLM_FAILURE_BAD_SHAPE, f"answered with a JSON {type(result).__name__}"
            )

        record.response_json = result
        log.debug(
            "llm success: provider=%s task=%s tokens=%s+%s",
            provider,
            task,
            record.prompt_tokens,
            record.completion_tokens,
        )
        return ProviderReply(record, answer=result, headers=resp.headers)

    except _TruncatedResponse as exc:
        log.warning(
            "llm response truncated: provider=%s task=%s completion_tokens=%s",
            provider,
            task,
            record.completion_tokens,
        )
        return _failed(LLM_FAILURE_TRUNCATED, f"truncated — {exc}")
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if _groq_cut_off(exc.response):
            log.warning("llm response truncated: provider=%s task=%s", provider, task)
            return _failed(LLM_FAILURE_TRUNCATED, "truncated — no complete JSON")
        log.warning("llm HTTP error: provider=%s status=%s", provider, status)
        return _failed(LLM_FAILURE_HTTP_ERROR, f"HTTP {status}")
    except httpx.HTTPError as exc:
        log.warning("llm network error: provider=%s error=%s", provider, exc)
        return _failed(LLM_FAILURE_NETWORK_ERROR, f"network error — {exc}")
    except _BadShape as exc:
        log.warning(
            "llm response shape error: provider=%s task=%s error=%s",
            provider,
            task,
            exc,
        )
        return _failed(LLM_FAILURE_BAD_SHAPE, f"unexpected response shape — {exc}")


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
                cached_answer_filter(),
            )
            .order_by(LlmCall.created_at.desc())
            .limit(1)
        )
        if cached is not None:
            log.debug("llm cache hit: task=%s hash=%.8s", task, content_hash)
            model_label = f"{cached.provider}/{cached.model}"
            return cached.response_json, model_label  # type: ignore[return-value]

    errors: list[str] = []

    for provider in runtime_value(RUNTIME_KEY_PROVIDER_CHAIN):
        tuned = provider_settings(provider)
        reply = await ask_provider(
            provider,
            tuned,
            prompt,
            task=task,
            event_id=event_id,
            http_client=http_client,
        )
        if reply is None:
            continue
        db.add(reply.record)
        if reply.answer is not None:
            return reply.answer, f"{provider}/{tuned.model}"
        errors.append(reply.error or "")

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
