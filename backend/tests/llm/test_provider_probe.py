"""scripts/llm_provider_probe.py: one call per configured provider, summarised."""

import http
import importlib.util
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.constants.llm import LLM_PROVIDERS

_SCRIPT = Path(__file__).parents[2] / "scripts" / "llm_provider_probe.py"
_spec = importlib.util.spec_from_file_location("llm_provider_probe", _SCRIPT)
assert _spec is not None and _spec.loader is not None
probe_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe_mod)

GROQ = next(p for p in LLM_PROVIDERS if p["name"] == "groq")


def _resp(
    status: int, body: dict | None = None, text: str = "", headers=None
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.headers = httpx.Headers(headers or {})
    resp.json.return_value = body
    resp.text = text
    return resp


@pytest.fixture
def groq_only():
    with patch("app.llm.router.settings") as s:
        s.GROQ_API_KEY = "gsk_test"
        s.CLOUDFLARE_WORKERS_AI_API_KEY = ""
        s.CLOUDFLARE_WORKERS_AI_BASE_URL = ""
        s.MISTRAL_API_KEY = ""
        yield


def _client(resp_or_exc) -> MagicMock:
    client = MagicMock()
    if isinstance(resp_or_exc, Exception):
        client.post = AsyncMock(side_effect=resp_or_exc)
    else:
        client.post = AsyncMock(return_value=resp_or_exc)
    return client


async def test_unconfigured_provider_is_skipped():
    with patch("app.llm.router.settings") as s:
        s.GROQ_API_KEY = ""
        assert await probe_mod.probe(GROQ, _client(_resp(200))) is None


async def test_sends_the_router_request(groq_only):
    client = _client(_resp(200, {"choices": [{"message": {"content": "{}"}}]}))
    await probe_mod.probe(GROQ, client)
    url = client.post.call_args.args[0]
    payload = client.post.call_args.kwargs["json"]
    assert url == "https://api.groq.com/openai/v1/chat/completions"
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["reasoning_effort"] == "low"


async def test_success_reports_content_reasoning_and_limits(groq_only):
    body = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"content": '{"ok": true}', "reasoning": "short thought"},
            }
        ]
    }
    headers = {
        "x-ratelimit-remaining-requests": "29",
        "content-type": "application/json",
    }
    result = await probe_mod.probe(GROQ, _client(_resp(200, body, headers=headers)))
    assert result.status == http.HTTPStatus.OK
    assert result.finish_reason == "stop"
    assert result.content == '{"ok": true}'
    assert result.reasoning_chars == len("short thought")
    assert result.limits == {"x-ratelimit-remaining-requests": "29"}
    text = probe_mod.format_result(result)
    assert (
        "groq" in text
        and "200" in text
        and "x-ratelimit-remaining-requests: 29" in text
    )


async def test_error_status_reports_body_excerpt(groq_only):
    body_text = '{"message": "You need a subscription", "type": "billing_no_api_budget_configured"}'
    resp = _resp(402, text=body_text, headers={"x-ratelimit-limit-req-minute": "0"})
    result = await probe_mod.probe(GROQ, _client(resp))
    assert result.status == http.HTTPStatus.PAYMENT_REQUIRED
    assert "billing_no_api_budget_configured" in result.error
    assert result.limits == {"x-ratelimit-limit-req-minute": "0"}
    assert "billing_no_api_budget_configured" in probe_mod.format_result(result)


async def test_network_error_is_reported_not_raised(groq_only):
    result = await probe_mod.probe(GROQ, _client(httpx.ConnectError("refused")))
    assert result.status is None
    assert "refused" in result.error
