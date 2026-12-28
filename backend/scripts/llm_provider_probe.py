"""Send one tiny call to each configured LLM provider and print what came back.

Answers "is this key alive, and on what limits?" for every LLM_PROVIDERS entry,
in the chain or not, with the settings that apply now:
the HTTP status, the response's rate-limit headers, an error body excerpt, and on
success the finish_reason, content and how long the separate reasoning field is
(reasoning in `content` instead is what broke Cloudflare's answers in #727).

The request is router.provider_request's, so a probe answer is what llm_json gets.
Keys come from the environment or backend/.env through app.config; run it in the
Render shell to probe the production keys. One short completion per provider.

Run from backend/ with the venv active:
    python scripts/llm_provider_probe.py
"""

import asyncio
import sys
from dataclasses import dataclass, field
from pathlib import Path

# backend/ must be on sys.path so `from app.*` resolves regardless of CWD.
sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx

from app.constants.llm import (
    LLM_PROBE_BODY_EXCERPT_CHARS,
    LLM_PROBE_LIMIT_HEADER_MARKERS,
    LLM_PROBE_REASONING_FIELDS,
    LLM_PROVIDERS,
    LLM_REQUEST_TIMEOUT_SECONDS,
)
from app.llm.prompts import LLM_PROBE_PROMPT
from app.llm.router import provider_request, provider_settings
from app.runtime_config.store import load_runtime_config


@dataclass
class ProbeResult:
    provider: str
    status: int | None  # None: the request never got an HTTP answer
    limits: dict[str, str] = field(default_factory=dict)
    finish_reason: str | None = None
    content: str | None = None
    reasoning_chars: int = 0
    error: str | None = None


def _limit_headers(headers: httpx.Headers) -> dict[str, str]:
    return {
        k.lower(): v
        for k, v in headers.items()
        if any(m in k.lower() for m in LLM_PROBE_LIMIT_HEADER_MARKERS)
    }


async def probe(name: str, client: httpx.AsyncClient) -> ProbeResult | None:
    """One call to the provider ``name``; None when its key or base URL is unset.

    Sent once, outside http_post's retries: a retry would hide the first answer,
    which is the one the router's fallback chain acts on.
    """
    request = provider_request(name, provider_settings(name), LLM_PROBE_PROMPT)
    if request is None:
        return None
    url, headers, payload = request
    try:
        resp = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        return ProbeResult(name, None, error=f"{type(exc).__name__}: {exc}")
    result = ProbeResult(name, resp.status_code, limits=_limit_headers(resp.headers))
    if resp.status_code != httpx.codes.OK:
        result.error = resp.text[:LLM_PROBE_BODY_EXCERPT_CHARS]
        return result
    try:
        choice = resp.json()["choices"][0]
        message = choice["message"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        result.error = (
            f"unexpected shape ({exc!r}): {resp.text[:LLM_PROBE_BODY_EXCERPT_CHARS]}"
        )
        return result
    result.finish_reason = choice.get("finish_reason")
    result.content = message.get("content")
    result.reasoning_chars = max(
        (len(message.get(f) or "") for f in LLM_PROBE_REASONING_FIELDS), default=0
    )
    return result


def format_result(result: ProbeResult) -> str:
    lines = [f"{result.provider}: status={result.status}"]
    if result.error is not None:
        lines.append(f"  error: {result.error}")
    else:
        lines.append(
            f"  finish_reason={result.finish_reason} reasoning_chars={result.reasoning_chars}"
        )
        lines.append(f"  content: {result.content!r}")
    lines.extend(f"  {k}: {v}" for k, v in sorted(result.limits.items()))
    return "\n".join(lines)


async def main() -> None:
    await load_runtime_config()
    async with httpx.AsyncClient(timeout=LLM_REQUEST_TIMEOUT_SECONDS) as client:
        for name in LLM_PROVIDERS:
            result = await probe(name, client)
            if result is None:
                print(f"{name}: skipped, no key or base URL")
            else:
                print(format_result(result))


if __name__ == "__main__":
    asyncio.run(main())
