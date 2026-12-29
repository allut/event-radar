"""Trying draft LLM provider settings over the admin API: what each recent classify
input gets back from that one provider, and what a run leaves behind."""

import asyncio
import http
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from typing import Any

import httpx
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.constants.core import TALLINN_TZ
from app.llm import provider_dry_run, router
from app.llm.classifier import classify_event
from app.models.audit import AdminAction
from app.models.events import Event
from app.models.llm import LlmCall
from app.models.runtime_config import RuntimeOverride

GROQ, CLOUDFLARE = "api.groq.com", "cf.test"
MUSIC = {"categories": ["music"], "quality": 0.5, "language": "et"}
DRAFT = {"model": "draft-model", "max_tokens": 700, "reasoning_effort": "high"}
DAILY_QUOTA_SPENT = 864


def answered(answer: Any = MUSIC, tokens: int = 379, **headers: str) -> Response:
    content = answer if isinstance(answer, str) else json.dumps(answer)
    choice = {"message": {"content": content}, "finish_reason": "stop"}
    body = {"choices": [choice], "usage": {"completion_tokens": tokens}}
    return Response(200, json=body, headers=headers)


def cut_off(tokens: int, content: str = '{"categories": ["mu') -> Response:
    choice = {"message": {"content": content}, "finish_reason": "length"}
    body = {"choices": [choice], "usage": {"completion_tokens": tokens}}
    return Response(200, json=body)


def refused_as_invalid_json(failed_generation: str) -> Response:
    """Groq's answer in JSON mode when what the model wrote is no complete JSON."""
    error = {"code": "json_validate_failed", "failed_generation": failed_generation}
    return Response(400, json={"error": error})


def rate_limited(seconds: float | None) -> Response:
    headers = {} if seconds is None else {"Retry-After": str(seconds)}
    return Response(429, headers=headers)


class Llm:
    """The mocked providers. The live settings always get MUSIC; the draft gets
    `replies` in turn, then MUSIC."""

    def __init__(self) -> None:
        self.replies: list[Response | Exception] = []
        self.model_info = Response(404)
        self.requests: list[httpx.Request] = []
        self.takes = 0.0
        self.on_answer: Callable[[], None] = lambda: None

    async def handle(self, request: httpx.Request) -> Response:
        if request.method == "GET":
            self.requests.append(request)
            return self.model_info
        if json.loads(request.content)["reasoning_effort"] != DRAFT["reasoning_effort"]:
            return answered()
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else answered()
        if isinstance(reply, Exception):
            raise reply
        await asyncio.sleep(self.takes)
        self.on_answer()
        return reply

    @property
    def drafts(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.method == "POST"]

    @property
    def hosts(self) -> set[str]:
        return {request.url.host for request in self.requests}


@pytest.fixture
def llm(monkeypatch) -> Llm:
    for name, value in {
        "GROQ_API_KEY": "gsk_test",
        "CLOUDFLARE_WORKERS_AI_API_KEY": "cfut_test",
        "CLOUDFLARE_WORKERS_AI_BASE_URL": f"https://{CLOUDFLARE}/v1",
    }.items():
        monkeypatch.setattr(router.settings, name, value)
    fake = Llm()
    transport = httpx.MockTransport(fake.handle)
    monkeypatch.setattr(
        router.httpx, "AsyncClient", partial(AsyncClient, transport=transport)
    )
    return fake


class Clock:
    """The run's time. Only a pause or a test moves it."""

    def __init__(self) -> None:
        self.now = 0.0
        self.pauses: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(provider_dry_run, "sleep", fake.sleep)
    monkeypatch.setattr(provider_dry_run, "monotonic", lambda: fake.now)
    return fake


@pytest.fixture
def try_draft(runtime_config_client: AsyncClient, clock):
    """Factory: try draft settings on a provider."""

    async def _try(provider: str = "groq", **changes: Any) -> Response:
        return await runtime_config_client.post(
            f"/admin/runtime-config/llm.provider.{provider}/dry-run",
            json={"value": {**DRAFT, **changes}},
        )

    return _try


@pytest.fixture
def classified(db: AsyncSession, make):
    """Factory: classify a new event for each title with the live settings, in order."""

    async def _classify(*titles: str) -> None:
        for title in titles:
            await make.event(title_orig=title, status="draft")
        rows = await db.scalars(
            select(Event).options(selectinload(Event.venue)).order_by(Event.id)
        )
        for event in rows.all()[-len(titles) :]:
            assert await classify_event(event, db)
            await db.flush()

    return _classify


NO_FACTS = dict.fromkeys(("context_window", "requests_today", "tokens_this_minute"))


def result_of(resp: Response) -> dict[str, Any]:
    assert resp.status_code == http.HTTPStatus.OK, resp.text
    return resp.json()


async def test_a_readable_answer_passes_with_its_tokens(llm, classified, try_draft):
    await classified("Jazz Night")
    [sample] = result_of(await try_draft())["samples"]
    assert sample.pop("id") > 0
    assert sample == {
        "label": "Jazz Night",
        "verdict": "pass",
        "completion_tokens": 379,
        "max_tokens": 700,
        "error": None,
    }
    [sent] = llm.drafts
    assert (sent["model"], sent["max_tokens"]) == ("draft-model", 700)
    assert sent["reasoning_effort"] == "high"
    assert "<title>\nJazz Night\n</title>" in sent["messages"][0]["content"]


async def test_an_answer_cut_off_at_max_tokens_is_truncated(llm, classified, try_draft):
    llm.replies = [cut_off(700)]
    await classified("Jazz Night")
    [sample] = result_of(await try_draft())["samples"]
    assert (sample["verdict"], sample["completion_tokens"]) == ("truncated", 700)


async def test_reasoning_that_leaves_no_room_for_an_answer_is_truncated(
    llm, classified, try_draft
):
    llm.replies = [cut_off(700, content="")]
    await classified("Jazz Night")
    [sample] = result_of(await try_draft())["samples"]
    assert sample["verdict"] == "truncated"


@pytest.mark.parametrize(
    "written",
    ["", "max completion tokens reached before generating a valid document"],
)
async def test_groq_refusing_a_cut_off_answer_is_truncated(
    llm, classified, try_draft, written
):
    """Groq checks the JSON itself, so a cut-off answer comes back as a 400 without a
    token count. The model used all it had."""
    llm.replies = [refused_as_invalid_json(written)]
    await classified("Jazz Night")
    [sample] = result_of(await try_draft())["samples"]
    assert (sample["verdict"], sample["completion_tokens"]) == ("truncated", 700)


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (Response(404), "groq: HTTP 404"),
        (refused_as_invalid_json("Sure! Here it is"), "groq: HTTP 400"),
        (Response(400, text="<html>"), "groq: HTTP 400"),
        (httpx.ReadTimeout("slow"), "groq: network error — slow"),
        (answered("no JSON here"), "groq: JSON parse error"),
        (answered([MUSIC]), "groq: answered with a JSON list"),
        # A 200 whose body is no JSON, such as a gateway's error page.
        (Response(200, text="<html>"), "groq: unexpected response shape"),
        (RuntimeError("a bug"), "The run failed; see server logs."),
        (answered({}), "The answer names no known category"),
        (answered({**MUSIC, "categories": ["fun"]}), "The answer names no known"),
    ],
)
async def test_no_usable_answer_fails(llm, classified, try_draft, reply, error):
    await classified("Jazz Night", "Poker Night")
    llm.replies = [reply]
    failed, passed = result_of(await try_draft())["samples"]
    assert (failed["label"], failed["verdict"]) == ("Poker Night", "fail")
    assert failed["error"].startswith(error)
    assert (passed["label"], passed["verdict"]) == ("Jazz Night", "pass")


async def _new_answer(db: AsyncSession, prompt: str, prefetch: bool) -> dict[str, Any]:
    cache = await router.prefetch_llm_cache(db, [prompt]) if prefetch else None
    answer, _ = await router.llm_json("classify", prompt, db, prefetched_cache=cache)
    return answer


@pytest.mark.parametrize("prefetch", [True, False])
async def test_a_dry_run_answer_is_never_served_from_the_cache(
    db, llm, classified, try_draft, prefetch
):
    await classified("Jazz Night")
    # Rows written in one transaction share a time, and the newest answer wins.
    yesterday = datetime.now(TALLINN_TZ) - timedelta(days=1)
    await db.execute(update(LlmCall).values(created_at=yesterday))
    llm.replies = [answered({**MUSIC, "categories": ["theater"]})]
    result_of(await try_draft())
    prompt = llm.drafts[0]["messages"][0]["content"]
    # The stored answer to this prompt is the live one, however new the draft's is.
    assert await _new_answer(db, prompt, prefetch) == MUSIC


async def test_a_dry_run_answer_is_never_a_later_sample(llm, classified, try_draft):
    await classified("Jazz Night")
    first = result_of(await try_draft())["samples"]
    assert [s["id"] for s in result_of(await try_draft())["samples"]] == [
        s["id"] for s in first
    ]
    assert len(llm.drafts) == 2  # asked again, not answered from the first run


async def test_it_records_its_calls_and_nothing_else(db, llm, classified, try_draft):
    await classified("Jazz Night")
    llm.replies = [cut_off(700)]
    result_of(await try_draft())
    calls = (await db.scalars(select(LlmCall).order_by(LlmCall.id))).all()
    assert [(call.model, call.failure_reason) for call in calls[1:]] == [
        ("draft-model", "truncated")
    ]
    assert await db.scalar(select(func.count(AdminAction.id))) == 0
    assert await db.scalar(select(func.count(RuntimeOverride.key))) == 0


async def test_a_provider_left_out_of_the_chain_can_be_tried(
    llm, classified, try_draft, override_runtime_value
):
    await classified("Jazz Night")
    override_runtime_value("llm.provider_order", ["groq"])
    [sample] = result_of(await try_draft("cloudflare"))["samples"]
    assert sample["verdict"] == "pass"
    assert llm.hosts == {CLOUDFLARE}


async def test_only_the_provider_tried_is_asked(llm, classified, try_draft):
    await classified("Jazz Night")
    llm.replies = [Response(500)]
    [sample] = result_of(await try_draft())["samples"]
    assert sample["verdict"] == "fail"
    assert llm.hosts == {GROQ}


async def test_a_provider_without_a_key_says_so(
    llm, classified, try_draft, monkeypatch
):
    await classified("Jazz Night")
    monkeypatch.setattr(router.settings, "GROQ_API_KEY", "")
    resp = await try_draft()
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == (
        "Groq has no API key in this environment, so it can’t be tried."
    )


async def test_settings_that_save_would_reject_make_no_call(llm, classified, try_draft):
    await classified("Jazz Night")
    resp = await try_draft(max_tokens=0)
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert "Max tokens" in resp.json()["detail"]
    assert llm.requests == []


async def test_nothing_stored_costs_no_request(llm, try_draft):
    assert result_of(await try_draft()) == {"samples": [], **NO_FACTS}
    assert llm.requests == []


async def test_the_chain_itself_can_not_be_tried(runtime_config_client):
    resp = await runtime_config_client.post(
        "/admin/runtime-config/llm.provider_order/dry-run", json={"value": ["groq"]}
    )
    assert resp.status_code == http.HTTPStatus.NOT_FOUND


async def test_a_rate_limited_sample_waits_as_asked_and_is_tried_again(
    llm, classified, try_draft, clock
):
    await classified("Jazz Night", "Poker Night")
    llm.replies = [answered(tokens=1), rate_limited(7.5), answered(tokens=2)]
    samples = result_of(await try_draft())["samples"]
    assert [s["completion_tokens"] for s in samples] == [1, 2]
    assert clock.pauses == [7.5]


async def test_a_sample_is_tried_again_only_once(llm, classified, try_draft, clock):
    await classified("Jazz Night")
    llm.replies = [rate_limited(5), rate_limited(5)]
    [sample] = result_of(await try_draft())["samples"]
    assert (sample["verdict"], sample["error"]) == ("fail", "groq: 429 rate-limited")
    assert clock.pauses == [5]


@pytest.mark.parametrize("seconds", [None, DAILY_QUOTA_SPENT])
async def test_a_limit_that_lasts_is_not_waited_for(
    llm, classified, try_draft, clock, seconds
):
    await classified("Jazz Night")
    llm.replies = [rate_limited(seconds)]
    [sample] = result_of(await try_draft())["samples"]
    assert (sample["verdict"], sample["completion_tokens"]) == ("fail", None)
    assert clock.pauses == []


async def test_a_run_never_waits_past_its_time(llm, classified, try_draft, clock):
    await classified(*(f"Show {n}" for n in range(5)))
    llm.replies = [rate_limited(40) for _ in range(10)]
    result_of(await try_draft())
    assert clock.pauses == [40, 40]


OUT_OF_TIME = "The run ran out of time before this answer came"


async def test_samples_left_when_time_runs_out_are_not_sent(
    llm, classified, try_draft, clock
):
    await classified("Jazz Night", "Poker Night")

    def _slow() -> None:
        clock.now += 90

    llm.on_answer = _slow
    first, second = result_of(await try_draft())["samples"]
    assert first["verdict"] == "pass"
    assert (second["verdict"], second["error"]) == ("fail", OUT_OF_TIME)
    assert len(llm.drafts) == 1


async def test_an_answer_that_takes_too_long_is_given_up(
    llm, classified, try_draft, monkeypatch
):
    await classified("Jazz Night")
    monkeypatch.setattr(provider_dry_run, "LLM_DRY_RUN_MAX_SECONDS", 0.05)
    llm.takes = 5
    [sample] = result_of(await try_draft())["samples"]
    assert (sample["verdict"], sample["error"]) == ("fail", OUT_OF_TIME)


async def test_limits_outlast_an_answer_that_has_none(llm, classified, try_draft):
    await classified("Jazz Night", "Poker Night")
    llm.replies = [answered(**LIMITS), Response(502)]
    result = result_of(await try_draft())
    assert result["requests_today"] == {"left": 94, "limit": 100}


LIMITS = {
    "x-ratelimit-limit-requests": "100",
    "x-ratelimit-remaining-requests": "94",
    "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-tokens": "2310",
}


async def test_groq_reports_its_context_window_and_limits(llm, classified, try_draft):
    await classified("Jazz Night", "Poker Night")
    earlier = {**LIMITS, "x-ratelimit-remaining-requests": "95"}
    llm.replies = [answered(**earlier), answered(**LIMITS)]
    llm.model_info = Response(200, json={"id": "draft", "context_window": 131072})
    result = result_of(await try_draft(model="openai/draft model"))
    assert result["context_window"] == 131072
    assert result["requests_today"] == {"left": 94, "limit": 100}
    assert result["tokens_this_minute"] == {"left": 2310, "limit": 8000}
    [info] = [r for r in llm.requests if r.method == "GET"]
    assert info.url.raw_path == b"/openai/v1/models/openai/draft%20model"
    assert info.headers["Authorization"] == "Bearer gsk_test"


@pytest.mark.parametrize(
    "info", [Response(404), Response(200, json=[]), Response(200, text="<html>")]
)
async def test_facts_groq_does_not_report_are_left_out(
    llm, classified, try_draft, info
):
    await classified("Jazz Night")
    llm.model_info = info
    llm.replies = [answered(**{**LIMITS, "x-ratelimit-limit-tokens": "lots"})]
    result = result_of(await try_draft())
    assert result["samples"][0]["verdict"] == "pass"
    assert result["context_window"] is None
    assert result["requests_today"] == {"left": 94, "limit": 100}
    assert result["tokens_this_minute"] is None


async def test_cloudflare_reports_no_facts(llm, classified, try_draft):
    """Its headers would mean something else, and it has no endpoint for one model."""
    await classified("Jazz Night")
    llm.replies = [answered(**LIMITS)]
    result = result_of(await try_draft("cloudflare"))
    assert {name: result[name] for name in NO_FACTS} == NO_FACTS
    assert [r.method for r in llm.requests] == ["POST"]
