"""Unit tests for app.llm.router — all LLM HTTP calls are mocked."""

import http
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.llm import router
from app.llm.classifier import classify_event
from app.llm.router import LLMError, _content_hash, content_hash, llm_json
from app.models.events import Event, EventClassification
from app.models.llm import LlmCall


def _make_openai_response(content: dict, provider_name: str = "groq") -> MagicMock:
    """Build a mock httpx.Response that looks like an OpenAI JSON response."""
    body = {
        "choices": [{"message": {"content": json.dumps(content)}}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 30},
    }
    mock_resp = MagicMock()
    mock_resp.status_code = http.HTTPStatus.OK
    mock_resp.json.return_value = body
    mock_resp.raise_for_status = MagicMock()
    return mock_resp


class TestContentHash:
    def test_deterministic(self):
        assert _content_hash("hello") == _content_hash("hello")

    def test_different_inputs_differ(self):
        assert _content_hash("hello") != _content_hash("world")

    def test_public_delegate_matches_private(self):
        # The dedup layer derives cache keys via the public `content_hash`
        # delegate — it must match `llm_json`'s internal `_content_hash`.
        assert content_hash("hello") == _content_hash("hello")


class TestLlmJsonCacheHit:
    async def test_returns_cached_response(self, mock_db):
        cached_record = MagicMock()
        cached_record.response_json = {"same": True, "confidence": 0.9}
        cached_record.provider = "groq"
        cached_record.model = "openai/gpt-oss-120b"
        mock_db.scalar = AsyncMock(return_value=cached_record)

        result, model_label = await llm_json("dedup", "some prompt", mock_db)
        assert result == {"same": True, "confidence": 0.9}
        assert model_label == "groq/openai/gpt-oss-120b"


class TestLlmJsonProviderFallback:
    @pytest.fixture(autouse=True)
    def _cache_miss(self, mock_db):
        # Ensure cache lookup returns None (cache miss) so llm_json makes real provider calls.
        # Any new test class that exercises provider fallback must include this autouse fixture.
        mock_db.scalar.return_value = None

    async def test_uses_groq_when_configured(self, mock_db):
        mock_resp = _make_openai_response({"same": False, "confidence": 0.1})

        with (
            patch("app.llm.router.settings") as mock_settings,
            patch("httpx.AsyncClient") as mock_client_cls,
        ):
            mock_settings.GROQ_API_KEY = "gsk_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = ""
            mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = ""

            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = AsyncMock(return_value=mock_resp)
            mock_client_cls.return_value = mock_client

            result, model_label = await llm_json("dedup", "test prompt", mock_db)

        assert result == {"same": False, "confidence": 0.1}
        assert model_label.startswith("groq/")

    async def test_falls_back_to_cloudflare_on_429(self, mock_db):
        groq_resp = MagicMock()
        groq_resp.status_code = http.HTTPStatus.TOO_MANY_REQUESTS
        groq_resp.raise_for_status = MagicMock()

        cloudflare_resp = _make_openai_response({
            "categories": ["music"],
            "vibes": ["indie"],
        })
        cloudflare_resp.status_code = http.HTTPStatus.OK

        call_count = {"n": 0}

        async def mock_post(*args, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return groq_resp
            return cloudflare_resp

        with (
            patch("app.llm.router.settings") as mock_settings,
            patch("httpx.AsyncClient") as mock_client_cls,
        ):
            mock_settings.GROQ_API_KEY = "gsk_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = "cfut_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = (
                "https://api.cloudflare.com/client/v4/accounts/acct/ai/v1"
            )

            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = mock_post
            mock_client_cls.return_value = mock_client

            result, model_label = await llm_json("classify", "test prompt", mock_db)

        assert result == {"categories": ["music"], "vibes": ["indie"]}
        assert model_label.startswith("cloudflare/")
        assert call_count["n"] == 2

    async def test_cloudflare_skipped_when_base_url_empty(self, mock_db):
        # Key set but base URL empty — provider is skipped entirely (never posted to),
        # so a rate-limited Groq leaves no provider to fall back to.
        groq_resp = MagicMock(status_code=http.HTTPStatus.TOO_MANY_REQUESTS)

        with (
            patch("app.llm.router.settings") as mock_settings,
            patch("httpx.AsyncClient") as mock_client_cls,
        ):
            mock_settings.GROQ_API_KEY = "gsk_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = "cfut_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = ""

            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = AsyncMock(return_value=groq_resp)
            mock_client_cls.return_value = mock_client

            with pytest.raises(LLMError):
                await llm_json("classify", "test prompt", mock_db)

        assert mock_client.post.call_count == 1
        assert "api.groq.com" in mock_client.post.call_args.args[0]

    async def test_raises_llm_error_when_no_providers(self, mock_db):
        with patch("app.llm.router.settings") as mock_settings:
            mock_settings.GROQ_API_KEY = ""
            mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = ""
            mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = ""

            with pytest.raises(LLMError):
                await llm_json("dedup", "test prompt", mock_db)

    async def test_groq_request_uses_reasoning_params(self, mock_db):
        mock_resp = _make_openai_response({"same": False, "confidence": 0.1}, "groq")

        with (
            patch("app.llm.router.settings") as mock_settings,
            patch("httpx.AsyncClient") as mock_client_cls,
        ):
            mock_settings.GROQ_API_KEY = "gsk_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = ""
            mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = ""

            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = AsyncMock(return_value=mock_resp)
            mock_client_cls.return_value = mock_client

            result, model_label = await llm_json("dedup", "test prompt", mock_db)

        assert result == {"same": False, "confidence": 0.1}
        assert model_label.startswith("groq/")
        payload = mock_client.post.call_args.kwargs["json"]
        assert payload["reasoning_effort"] == "low"
        assert payload["max_tokens"] == 900

    async def test_cloudflare_request_uses_reasoning_params(self, mock_db):
        mock_resp = _make_openai_response(
            {"same": False, "confidence": 0.1}, "cloudflare"
        )

        with (
            patch("app.llm.router.settings") as mock_settings,
            patch("httpx.AsyncClient") as mock_client_cls,
        ):
            mock_settings.GROQ_API_KEY = ""
            mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = "cfut_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = (
                "https://api.cloudflare.com/client/v4/accounts/acct/ai/v1"
            )

            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = AsyncMock(return_value=mock_resp)
            mock_client_cls.return_value = mock_client

            result, model_label = await llm_json("dedup", "test prompt", mock_db)

        assert result == {"same": False, "confidence": 0.1}
        assert model_label.startswith("cloudflare/")
        payload = mock_client.post.call_args.kwargs["json"]
        assert payload["reasoning_effort"] == "low"
        assert payload["max_tokens"] == 900

    async def test_null_content_falls_through_to_next_provider(self, mock_db):
        empty_content_resp = MagicMock()
        empty_content_resp.status_code = http.HTTPStatus.OK
        empty_content_resp.json.return_value = {
            "choices": [{"message": {}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 600},
        }
        empty_content_resp.raise_for_status = MagicMock()

        cloudflare_resp = _make_openai_response({
            "categories": ["music"],
            "vibes": ["indie"],
        })

        call_count = {"n": 0}

        async def mock_post(*args, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return empty_content_resp
            return cloudflare_resp

        with (
            patch("app.llm.router.settings") as mock_settings,
            patch("httpx.AsyncClient") as mock_client_cls,
        ):
            mock_settings.GROQ_API_KEY = "gsk_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = "cfut_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = (
                "https://api.cloudflare.com/client/v4/accounts/acct/ai/v1"
            )

            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = mock_post
            mock_client_cls.return_value = mock_client

            result, model_label = await llm_json("classify", "test prompt", mock_db)

        assert result == {"categories": ["music"], "vibes": ["indie"]}
        assert model_label.startswith("cloudflare/")
        assert call_count["n"] == 2

    async def test_raises_llm_error_when_all_providers_fail(self, mock_db):
        import httpx

        with (
            patch("app.llm.router.settings") as mock_settings,
            patch("httpx.AsyncClient") as mock_client_cls,
        ):
            mock_settings.GROQ_API_KEY = "gsk_test"
            mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = ""
            mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = ""

            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = AsyncMock(side_effect=httpx.ConnectError("refused"))
            mock_client_cls.return_value = mock_client

            with pytest.raises(LLMError):
                await llm_json("classify", "test prompt", mock_db)


def _raw_response(content: str | None, finish_reason: str | None = "stop") -> MagicMock:
    choice: dict = {"message": {"content": content}}
    if finish_reason is not None:
        choice["finish_reason"] = finish_reason
    resp = MagicMock()
    resp.status_code = http.HTTPStatus.OK
    resp.json.return_value = {
        "choices": [choice],
        "usage": {"prompt_tokens": 50, "completion_tokens": 600},
    }
    resp.raise_for_status = MagicMock()
    return resp


async def _call_groq_only(mock_db, resp: MagicMock):
    with (
        patch("app.llm.router.settings") as mock_settings,
        patch("httpx.AsyncClient") as mock_client_cls,
    ):
        mock_settings.GROQ_API_KEY = "gsk_test"
        mock_settings.CLOUDFLARE_WORKERS_AI_API_KEY = ""
        mock_settings.CLOUDFLARE_WORKERS_AI_BASE_URL = ""
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.post = AsyncMock(return_value=resp)
        mock_client_cls.return_value = mock_client
        return await llm_json("classify", "test prompt", mock_db)


class TestLlmJsonTolerantParsing:
    @pytest.fixture(autouse=True)
    def _cache_miss(self, mock_db):
        mock_db.scalar.return_value = None

    @pytest.mark.parametrize(
        "content",
        [
            '```json\n{"a": 1}\n```',
            '```\n{"a": 1}\n```',
            'Here is the JSON:\n{"a": 1}',
            '{"a": 1}\n\nHope that helps!',
            'Thinking...\n```json\n{"a": 1}\n```\nDone.',
        ],
    )
    async def test_fenced_or_prefixed_json_parses(self, mock_db, content):
        result, _ = await _call_groq_only(mock_db, _raw_response(content))
        assert result == {"a": 1}

    async def test_plain_json_still_parses(self, mock_db):
        result, _ = await _call_groq_only(mock_db, _raw_response('{"a": {"b": 2}}'))
        assert result == {"a": {"b": 2}}

    async def test_truncated_json_labelled_truncated(self, mock_db):
        resp = _raw_response('{"categories": ["music"], "why_go": "cut o', "length")
        with pytest.raises(LLMError, match="truncated"):
            await _call_groq_only(mock_db, resp)
        failed = mock_db.add.call_args.args[0]
        assert failed.completion_tokens == 600
        assert failed.response_json is None
        assert failed.failure_reason == "truncated"

    async def test_empty_content_with_length_labelled_truncated(self, mock_db):
        with pytest.raises(LLMError, match="truncated"):
            await _call_groq_only(mock_db, _raw_response("", "length"))

    async def test_parse_failure_logs_finish_reason_and_snippet(self, mock_db, caplog):
        resp = _raw_response("I cannot comply " + "x" * 300, "stop")
        with caplog.at_level("WARNING", logger="app.llm.router"):
            with pytest.raises(LLMError, match="JSON parse error"):
                await _call_groq_only(mock_db, resp)
        assert mock_db.add.call_args.args[0].failure_reason == "parse_error"
        text = caplog.text
        assert "finish_reason=stop" in text
        assert "I cannot comply" in text
        assert "x" * 200 not in text

    async def test_parse_failure_logs_tail_and_length_of_long_content(
        self, mock_db, caplog
    ):
        # #727: Cloudflare leaked its reasoning into content ("analysis: ..."),
        # and a head-only snippet could not show whether an answer followed it.
        content = "analysis: compare titles " + "m" * 500 + ' {"same": tru'
        with caplog.at_level("WARNING", logger="app.llm.router"):
            with pytest.raises(LLMError, match="JSON parse error"):
                await _call_groq_only(mock_db, _raw_response(content, "stop"))
        text = caplog.text
        assert f"len={len(content)}" in text
        assert "analysis: compare titles" in text
        assert '{"same": tru' in text
        assert "m" * 300 not in text

    async def test_parse_failure_logs_short_content_once(self, mock_db, caplog):
        with caplog.at_level("WARNING", logger="app.llm.router"):
            with pytest.raises(LLMError, match="JSON parse error"):
                await _call_groq_only(mock_db, _raw_response("not json", "stop"))
        assert caplog.text.count("not json") == 1


CHAIN = "llm.provider_order"
GROQ = "llm.provider.groq"
CLOUDFLARE = "llm.provider.cloudflare"
GROQ_DEFAULT = {
    "model": "openai/gpt-oss-120b",
    "max_tokens": 900,
    "reasoning_effort": "low",
}


def _http_200(body: str) -> httpx.Response:
    """A real 200, so reading a body that is no JSON fails as it does live."""
    return httpx.Response(200, text=body, request=httpx.Request("POST", "https://t"))


class TestLlmJsonNonObjectAnswer:
    """Every task reads its answer as an object. A list that parses is a failure:
    cached as an answer, it was replayed to the parser on every later run. So is a 200
    whose body holds no answer at all (#747)."""

    @pytest.fixture
    def client(self, monkeypatch) -> MagicMock:
        for name, value in {
            "GROQ_API_KEY": "gsk_test",
            "CLOUDFLARE_WORKERS_AI_API_KEY": "cfut_test",
            "CLOUDFLARE_WORKERS_AI_BASE_URL": "https://cf.test/v1",
        }.items():
            monkeypatch.setattr(router.settings, name, value)
        return MagicMock(post=AsyncMock())

    @pytest.mark.parametrize("content", ['[{"a": 1}]', "[]", '"music"', "3", "null"])
    async def test_is_recorded_as_a_bad_shape(self, db, client, content):
        client.post.side_effect = [
            _raw_response(content),
            _make_openai_response({"a": 1}),
        ]
        await llm_json("classify", "p", db, http_client=client)
        await db.flush()
        failed = await db.scalar(select(LlmCall).where(LlmCall.provider == "groq"))
        assert failed.response_json is None
        assert failed.failure_reason == "bad_shape"

    @pytest.mark.parametrize(
        "content",
        [
            '[{"a": 2}]',
            "null",
            '```json\n[{"a": 2}]\n```',
            'Here:\n[\n  {"a": 2}\n]',
            '```json\n[{"a": 2}, {"a": 3}]\n```',
        ],
    )
    async def test_falls_through_to_the_next_provider(self, db, client, content):
        client.post.side_effect = [
            _raw_response(content),
            _make_openai_response({"a": 1}),
        ]
        result, label = await llm_json("classify", "p", db, http_client=client)
        await db.flush()
        assert result == {"a": 1}
        assert label.startswith("cloudflare/")

    @pytest.mark.parametrize(
        "body",
        [
            "<html>Bad gateway</html>",
            "",
            "[]",
            "null",
            '{"choices": null}',
            '{"choices": [null]}',
            '{"choices": [{"message": null}]}',
            '{"choices": [{"message": {"content": [{"text": "{}"}]}}]}',
        ],
    )
    async def test_a_200_without_a_completion_falls_through(
        self, db, client, caplog, body
    ):
        client.post.side_effect = [_http_200(body), _make_openai_response({"a": 1})]
        with caplog.at_level("WARNING", logger="app.llm.router"):
            result, label = await llm_json("classify", "p", db, http_client=client)
        await db.flush()
        assert result == {"a": 1}
        assert label.startswith("cloudflare/")
        failed = await db.scalar(select(LlmCall).where(LlmCall.provider == "groq"))
        assert failed.response_json is None
        assert failed.failure_reason == "bad_shape"
        [warning] = caplog.messages
        assert "provider=groq" in warning
        assert "task=classify" in warning

    async def test_an_answer_without_token_counts_is_kept(self, db, client):
        client.post.return_value = _http_200(
            '{"choices": [{"message": {"content": "{\\"a\\": 1}"}}], "usage": null}'
        )
        result, label = await llm_json("classify", "p", db, http_client=client)
        assert result == {"a": 1}
        assert label.startswith("groq/")

    async def test_no_completion_from_any_provider_is_an_llm_error(self, db, client):
        client.post.side_effect = [_http_200("<html>"), _http_200("[]")]
        with pytest.raises(LLMError, match="groq: .*; cloudflare: "):
            await llm_json("classify", "p", db, http_client=client)

    @pytest.mark.parametrize("prefetch", [True, False])
    async def test_a_list_already_cached_is_asked_again(self, db, client, prefetch):
        db.add(
            LlmCall(
                task="classify",
                content_hash=content_hash("p"),
                provider="groq",
                model="m",
                response_json=[{"a": 1}],
            )
        )
        await db.flush()
        client.post.return_value = _make_openai_response({"a": 2})
        cache = await router.prefetch_llm_cache(db, ["p"]) if prefetch else None
        result, _ = await llm_json(
            "classify", "p", db, http_client=client, prefetched_cache=cache
        )
        assert result == {"a": 2}


class TestLlmJsonRuntimeConfig:
    """The chain and each provider's settings are runtime values, read on every call."""

    @pytest.fixture
    def client(self, monkeypatch) -> MagicMock:
        """Both providers have a key; each call succeeds unless a test says not."""
        for name, value in {
            "GROQ_API_KEY": "gsk_test",
            "CLOUDFLARE_WORKERS_AI_API_KEY": "cfut_test",
            "CLOUDFLARE_WORKERS_AI_BASE_URL": "https://cf.test/v1",
        }.items():
            monkeypatch.setattr(router.settings, name, value)
        return MagicMock(post=AsyncMock(return_value=_make_openai_response({"a": 1})))

    @staticmethod
    def _hosts(client: MagicMock) -> list[str]:
        return [call.args[0].split("/")[2] for call in client.post.call_args_list]

    async def test_follows_the_chains_order(
        self, mock_db, client, override_runtime_value
    ):
        mock_db.scalar.return_value = None
        client.post.side_effect = [
            MagicMock(status_code=http.HTTPStatus.TOO_MANY_REQUESTS),
            _make_openai_response({"a": 1}),
        ]
        override_runtime_value(CHAIN, ["cloudflare", "groq"])
        _, label = await llm_json("classify", "p", mock_db, http_client=client)
        assert self._hosts(client) == ["cf.test", "api.groq.com"]
        assert label == "groq/openai/gpt-oss-120b"

    async def test_never_calls_a_dropped_provider(
        self, mock_db, client, override_runtime_value
    ):
        mock_db.scalar.return_value = None
        client.post.return_value = MagicMock(
            status_code=http.HTTPStatus.TOO_MANY_REQUESTS
        )
        override_runtime_value(CHAIN, ["cloudflare"])
        with pytest.raises(LLMError):
            await llm_json("classify", "p", mock_db, http_client=client)
        assert self._hosts(client) == ["cf.test"]

    async def test_is_unavailable_when_only_a_dropped_provider_has_a_key(
        self, client, monkeypatch, override_runtime_value
    ):
        monkeypatch.setattr(router.settings, "CLOUDFLARE_WORKERS_AI_API_KEY", "")
        assert router.llm_available() is True
        override_runtime_value(CHAIN, ["cloudflare"])
        assert router.llm_available() is False

    async def test_sends_the_providers_settings(
        self, mock_db, client, override_runtime_value
    ):
        mock_db.scalar.return_value = None
        override_runtime_value(
            GROQ,
            {"model": "new/model", "max_tokens": 1234, "reasoning_effort": "high"},
        )
        _, label = await llm_json("classify", "p", mock_db, http_client=client)
        payload = client.post.call_args.kwargs["json"]
        assert payload["model"] == "new/model"
        assert payload["max_tokens"] == 1234
        assert payload["reasoning_effort"] == "high"
        assert label == "groq/new/model"
        assert mock_db.add.call_args.args[0].model == "new/model"

    async def test_no_reasoning_effort_leaves_it_out_of_the_payload(
        self, mock_db, client, override_runtime_value
    ):
        mock_db.scalar.return_value = None
        override_runtime_value(GROQ, {**GROQ_DEFAULT, "reasoning_effort": None})
        await llm_json("classify", "p", mock_db, http_client=client)
        assert "reasoning_effort" not in client.post.call_args.kwargs["json"]

    async def test_a_change_applies_from_the_next_provider_tried(
        self, mock_db, client, override_runtime_value
    ):
        """An admin fixes Cloudflare's model while a slow Groq call is failing."""
        mock_db.scalar.return_value = None

        async def _post(url: str, **_):
            if "groq" in url:
                override_runtime_value(CLOUDFLARE, {**GROQ_DEFAULT, "model": "@cf/new"})
                return MagicMock(status_code=http.HTTPStatus.TOO_MANY_REQUESTS)
            return _make_openai_response({"a": 1})

        client.post.side_effect = _post
        _, label = await llm_json("classify", "p", mock_db, http_client=client)
        assert label == "cloudflare/@cf/new"


@pytest.mark.parametrize("prefetch", [True, False])
async def test_a_settings_change_keeps_cached_answers(
    db, monkeypatch, override_runtime_value, prefetch
):
    monkeypatch.setattr(router.settings, "GROQ_API_KEY", "gsk_test")
    client = MagicMock(post=AsyncMock(return_value=_make_openai_response({"a": 1})))
    first = await llm_json("classify", "p", db, http_client=client)
    await db.flush()

    override_runtime_value(CHAIN, ["cloudflare", "groq"])
    override_runtime_value(GROQ, {**GROQ_DEFAULT, "model": "new/model"})
    cache = await router.prefetch_llm_cache(db, ["p"]) if prefetch else None
    again = await llm_json(
        "classify", "p", db, http_client=client, prefetched_cache=cache
    )
    assert again == first == ({"a": 1}, "groq/openai/gpt-oss-120b")
    assert client.post.await_count == 1


@pytest.mark.parametrize("provider", ["groq", "cloudflare"])
async def test_the_longest_model_an_admin_can_save_is_recorded(
    db, make, monkeypatch, override_runtime_value, provider
):
    """A label too long for its column would roll back the whole classify batch."""
    monkeypatch.setattr(router.settings, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(router.settings, "CLOUDFLARE_WORKERS_AI_API_KEY", "cfut_test")
    monkeypatch.setattr(
        router.settings, "CLOUDFLARE_WORKERS_AI_BASE_URL", "https://cf.test/v1"
    )
    longest = "m" * 100
    override_runtime_value(CHAIN, [provider])
    override_runtime_value(
        f"llm.provider.{provider}", {**GROQ_DEFAULT, "model": longest}
    )
    await make.event(title_orig="Jazz Night", status="draft")
    event = await db.scalar(select(Event).options(selectinload(Event.venue)))
    client = MagicMock(post=AsyncMock(return_value=_make_openai_response({})))

    await classify_event(event, db, http_client=client)
    await db.flush()

    assert await db.scalar(select(EventClassification.model_used)) == (
        f"{provider}/{longest}"
    )
