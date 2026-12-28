"""Trying a draft LLM prompt over the admin API: which stored inputs it runs on, the
verdict on each, and what a dry run leaves behind.

Each stored answer comes from running the real task against a mocked LLM."""

import http
import json
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.dependencies import get_current_admin
from app.constants.core import TALLINN_TZ
from app.dedup.llm_tiebreaker import run_dedup_pass_llm
from app.ingestion.geocode.venue_extract import extract_address_from_venue_name
from app.llm import router
from app.llm.classifier import classify_event
from app.llm.newsletter_extractor import extract_events_from_email
from app.models.audit import AdminAction
from app.models.events import Event, EventClassification
from app.models.ingestion import RawEvent, RawInboundEmail, Source
from app.models.llm import LlmCall
from app.models.runtime_config import RuntimeOverride
from app.promotions.restriction import assess_events
from app.routers import admin_runtime_config
from app.runtime_config.registry import RUNTIME_VALUES
from tests.conftest import router_client, session_factory

DRAFTED = "Added in the draft."
MUSIC = {"categories": ["music"], "quality": 0.5, "language": "et"}


def draft_of(task: str) -> str:
    return f"{RUNTIME_VALUES[f'prompts.{task}'].default}\n{DRAFTED}"


class Llm:
    """The mocked LLM: `stored` answers the live prompt, `drafted` the draft's. An
    answer is an object, raw text, or a function of the prompt."""

    def __init__(self) -> None:
        self.stored: Any = {}
        self.drafted: Any = {}
        self.prompts: list[str] = []

    async def post(self, url: str, **kw: Any) -> httpx.Response:
        prompt = kw["json"]["messages"][0]["content"]
        self.prompts.append(prompt)
        answer = self.drafted if DRAFTED in prompt else self.stored
        if callable(answer):
            answer = answer(prompt)
        if isinstance(answer, http.HTTPStatus):
            return httpx.Response(answer, request=httpx.Request("POST", url))
        content = answer if isinstance(answer, str) else json.dumps(answer)
        body = {"choices": [{"message": {"content": content}}], "usage": {}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    @property
    def drafts(self) -> list[str]:
        return [prompt for prompt in self.prompts if DRAFTED in prompt]


@pytest.fixture
def llm(patch_client, monkeypatch) -> Llm:
    monkeypatch.setattr(router.settings, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(router.settings, "CLOUDFLARE_WORKERS_AI_API_KEY", "")
    fake = Llm()
    patch_client(router, None).side_effect = fake.post
    return fake


@pytest_asyncio.fixture
async def client(db: AsyncSession, monkeypatch):
    """The admin API, called as a signed-in admin."""
    monkeypatch.setattr(admin_runtime_config, "AsyncSessionLocal", session_factory(db))
    async with router_client(
        db,
        admin_runtime_config.router,
        overrides={get_current_admin: lambda: None},
    ) as http_client:
        yield http_client


@pytest.fixture
def try_draft(client: AsyncClient):
    """Factory: try a draft of a task's prompt, or of the value under `key`."""

    async def _try(
        task: str = "",
        value: Any = None,
        *,
        key: str | None = None,
        ip: str = "203.0.113.1",
    ) -> Response:
        return await client.post(
            f"/admin/runtime-config/{key or f'prompts.{task}'}/dry-run",
            json={"value": draft_of(task) if value is None else value},
            headers={"X-Forwarded-For": ip},
        )

    return _try


@pytest.fixture
def save_prompt(client: AsyncClient):
    """Factory: save a prompt over whatever is stored."""
    updated_at: dict[str, str] = {}

    async def _save(task: str, value: str) -> None:
        resp = await client.put(
            f"/admin/runtime-config/prompts.{task}",
            json={"value": value, "expected_updated_at": updated_at.get(task)},
        )
        assert resp.status_code == http.HTTPStatus.OK, resp.text
        updated_at[task] = resp.json()["updated_at"]

    return _save


async def samples_of(resp: Response) -> list[dict[str, Any]]:
    assert resp.status_code == http.HTTPStatus.OK, resp.text
    return resp.json()["samples"]


async def _events(db: AsyncSession) -> list[Event]:
    rows = await db.scalars(
        select(Event).options(selectinload(Event.venue)).order_by(Event.id)
    )
    return list(rows.all())


async def _classify(db: AsyncSession, make, *titles: str) -> None:
    """Classify a new event for each title, in order."""
    for title in titles:
        await make.event(title_orig=title, status="draft")
    for event in (await _events(db))[-len(titles) :]:
        assert await classify_event(event, db)
        await db.flush()


async def test_a_draft_that_answers_the_same_passes(db, make, llm, try_draft):
    llm.stored = llm.drafted = MUSIC
    await _classify(db, make, "Jazz Night")
    [sample] = await samples_of(await try_draft("classify"))
    assert (sample["label"], sample["verdict"]) == ("Jazz Night", "pass")
    assert sample["stored"]["categories"] == ["music"]
    assert sample["draft"] == sample["stored"]
    assert (sample["changed"], sample["error"]) == ([], None)
    [prompt] = llm.drafts
    assert "<title>\nJazz Night\n</title>" in prompt


async def test_a_draft_that_changes_a_parsed_field_differs(db, make, llm, try_draft):
    llm.stored = MUSIC
    llm.drafted = {**MUSIC, "categories": ["theater"], "ignored": "by the parser"}
    await _classify(db, make, "Jazz Night")
    [sample] = await samples_of(await try_draft("classify"))
    assert (sample["verdict"], sample["changed"]) == ("differs", ["categories"])
    assert sample["stored"]["categories"] == ["music"]
    assert sample["draft"]["categories"] == ["theater"]


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (http.HTTPStatus.TOO_MANY_REQUESTS, "groq: 429 rate-limited"),
        ("no JSON here", "JSON parse error"),
        ([MUSIC], "answered with a JSON list"),
    ],
)
async def test_no_usable_answer_from_any_provider_fails(
    db, make, llm, try_draft, answer, error
):
    llm.stored, llm.drafted = MUSIC, answer
    await _classify(db, make, "Jazz Night")
    [sample] = await samples_of(await try_draft("classify"))
    assert (sample["verdict"], sample["draft"]) == ("fail", None)
    assert error in sample["error"]
    assert sample["stored"]["categories"] == ["music"]


async def test_a_changed_why_go_counts_once(db, make, llm, try_draft):
    """The parser returns the English bullets twice: alone and with the others."""
    llm.stored = {**MUSIC, "why_go": {"en": ["Loud"], "et": [], "ru": []}}
    llm.drafted = {**MUSIC, "why_go": {"en": ["Quiet"], "et": [], "ru": []}}
    await _classify(db, make, "Jazz Night")
    [sample] = await samples_of(await try_draft("classify"))
    assert sample["changed"] == ["why_go_localized"]
    assert sample["draft"]["why_go_localized"]["en"] == ["Quiet"]


async def test_one_failed_sample_leaves_the_others(db, make, llm, try_draft):
    llm.stored = MUSIC
    llm.drafted = lambda prompt: "broken" if "Poker" in prompt else MUSIC
    await _classify(db, make, "Jazz Night", "Poker Night")
    samples = await samples_of(await try_draft("classify"))
    assert {s["label"]: s["verdict"] for s in samples} == {
        "Jazz Night": "pass",
        "Poker Night": "fail",
    }


async def test_it_tries_the_five_newest_inputs(db, make, llm, try_draft):
    llm.stored = llm.drafted = MUSIC
    await _classify(db, make, *(f"Show {n}" for n in range(1, 8)))
    samples = await samples_of(await try_draft("classify"))
    assert [s["label"] for s in samples] == [f"Show {n}" for n in (7, 6, 5, 4, 3)]
    assert len({s["id"] for s in samples}) == 5


async def test_an_event_edited_since_is_no_sample(db, make, llm, try_draft):
    """Its stored answer was about another text."""
    llm.stored = llm.drafted = MUSIC
    await _classify(db, make, "Jazz Night", "Poker Night")
    (await _events(db))[1].title_orig = "Bridge Night"
    await db.flush()
    samples = await samples_of(await try_draft("classify"))
    assert [s["label"] for s in samples] == ["Jazz Night"]


async def test_an_earlier_dry_run_is_never_the_stored_answer(db, make, llm, try_draft):
    llm.stored = MUSIC
    llm.drafted = {**MUSIC, "categories": ["theater"]}
    await _classify(db, make, "Jazz Night")
    await try_draft("classify")
    [sample] = await samples_of(await try_draft("classify", draft_of("classify") + "!"))
    assert sample["stored"]["categories"] == ["music"]


async def test_answers_to_a_replaced_override_still_count(
    db, make, llm, try_draft, save_prompt
):
    """Right after a save, every stored answer is to an earlier prompt."""
    llm.stored = llm.drafted = MUSIC
    await save_prompt("classify", RUNTIME_VALUES["prompts.classify"].default + "\nv1")
    await _classify(db, make, "Jazz Night")
    await save_prompt("classify", RUNTIME_VALUES["prompts.classify"].default + "\nv2")
    samples = await samples_of(await try_draft("classify"))
    assert [s["label"] for s in samples] == ["Jazz Night"]


async def test_nothing_stored_gives_no_samples(llm, try_draft):
    assert await samples_of(await try_draft("classify")) == []
    assert llm.prompts == []


async def test_it_records_its_calls_and_nothing_else(db, make, llm, try_draft):
    llm.stored, llm.drafted = MUSIC, {**MUSIC, "categories": ["theater"]}
    await _classify(db, make, "Jazz Night")
    await try_draft("classify")
    calls = (await db.scalars(select(LlmCall).order_by(LlmCall.id))).all()
    assert [call.response_json["categories"] for call in calls] == [
        ["music"],
        ["theater"],
    ]
    assert await db.scalar(select(EventClassification.categories)) == ["music"]
    assert await db.scalar(select(func.count(AdminAction.id))) == 0
    assert await db.scalar(select(func.count(RuntimeOverride.key))) == 0


async def test_trying_the_same_draft_again_costs_no_call(db, make, llm, try_draft):
    llm.stored = llm.drafted = MUSIC
    await _classify(db, make, "Jazz Night")
    first = await samples_of(await try_draft("classify"))
    assert await samples_of(await try_draft("classify")) == first
    assert len(llm.drafts) == 1


async def test_a_draft_that_save_would_reject_makes_no_call(db, make, llm, try_draft):
    llm.stored = MUSIC
    await _classify(db, make, "Jazz Night")
    resp = await try_draft("classify", "Classify this.")
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert resp.json()["detail"] == "Classify prompt must contain {title}"
    assert len(llm.prompts) == 1  # the stored answer's own


async def test_an_admin_past_the_limit_is_refused(llm, try_draft):
    statuses = [(await try_draft("classify")).status_code for _ in range(4)]
    assert statuses == [http.HTTPStatus.OK] * 3 + [http.HTTPStatus.TOO_MANY_REQUESTS]


async def test_the_limit_follows_the_admin_across_addresses(llm, try_draft):
    statuses = [
        (await try_draft("classify", ip=f"203.0.113.{n}")).status_code for n in range(4)
    ]
    assert statuses[-1] == http.HTTPStatus.TOO_MANY_REQUESTS


@pytest.mark.parametrize(
    ("key", "detail"),
    [
        ("ranking.recency_decay_days", "can’t be tried before saving"),
        ("prompts.unknown", "doesn’t define this value"),
    ],
)
async def test_a_value_without_a_dry_run_is_not_found(try_draft, key, detail):
    resp = await try_draft(key=key, value=1)
    assert resp.status_code == http.HTTPStatus.NOT_FOUND
    assert detail in resp.json()["detail"]


async def test_promotion_restriction(db, make, llm, try_draft):
    llm.stored = {"promotion_restriction": "none"}
    llm.drafted = {"promotion_restriction": "gambling"}
    await make.event(title_orig="Poker Night")
    await assess_events(db, await _events(db))
    await db.flush()
    [sample] = await samples_of(await try_draft("promo_restriction"))
    assert (sample["label"], sample["verdict"]) == ("Poker Night", "differs")
    assert sample["stored"] == {"promotion_restriction": "none"}
    assert sample["draft"] == {"promotion_restriction": "gambling"}


async def test_promotion_restriction_outside_its_vocabulary_fails(
    db, make, llm, try_draft
):
    llm.stored = {"promotion_restriction": "none"}
    llm.drafted = {"promotion_restriction": "harmless"}
    await make.event(title_orig="Poker Night")
    await assess_events(db, await _events(db))
    await db.flush()
    [sample] = await samples_of(await try_draft("promo_restriction"))
    assert (sample["verdict"], sample["draft"]) == ("fail", None)


async def _dedup_pair(db: AsyncSession, make) -> None:
    tomorrow = datetime.now(TALLINN_TZ) + timedelta(days=1)  # inside its window
    for title in ("Jazz Night 1", "Jazz Night 2"):
        await make.event(
            title_orig=title, starts_at=tomorrow, venue_name="Hall", status="draft"
        )
    await run_dedup_pass_llm(db)
    await db.flush()


async def test_dedup(db, make, llm, try_draft):
    llm.stored = {"same": False, "confidence": 0.9}
    llm.drafted = {"same": True, "confidence": 0.9}
    await _dedup_pair(db, make)
    [sample] = await samples_of(await try_draft("dedup"))
    assert sample["label"] == "Jazz Night 1 / Jazz Night 2"
    assert (sample["verdict"], sample["changed"]) == ("differs", ["same"])
    [prompt] = llm.drafts
    assert "<title_b>Jazz Night 2</title_b>" in prompt


async def test_dedup_compares_the_verdict_not_the_confidence(db, make, llm, try_draft):
    """Below the threshold, "same" counts as distinct, as it does in the pass."""
    llm.stored = {"same": False, "confidence": 0.9}
    llm.drafted = {"same": True, "confidence": 0.3}
    await _dedup_pair(db, make)
    [sample] = await samples_of(await try_draft("dedup"))
    assert sample["verdict"] == "pass"


async def test_dedup_with_a_confidence_that_is_no_number_fails(
    db, make, llm, try_draft
):
    llm.stored = {"same": False, "confidence": 0.9}
    llm.drafted = {"same": True, "confidence": "high"}
    await _dedup_pair(db, make)
    [sample] = await samples_of(await try_draft("dedup"))
    assert sample["verdict"] == "fail"


async def test_venue_extract(db, make, llm, try_draft):
    llm.stored = {"venue_name": None, "venue_address": None}
    llm.drafted = {"venue_name": None, "venue_address": "Kopli 116"}
    await make.event(venue_name="Kopli 116")
    await extract_address_from_venue_name(db)
    await db.flush()
    [sample] = await samples_of(await try_draft("venue_extract"))
    assert (sample["label"], sample["verdict"]) == ("Kopli 116", "differs")
    assert sample["changed"] == ["venue_address"]


@pytest.mark.parametrize("venue", ["Hall, Kopli 116", {"name": "Hall, Kopli 116"}])
async def test_venue_extract_with_an_address_already_moved_out(
    db, make, llm, try_draft, venue
):
    """The pass rewrites the event's venue name, so only the raw listing has it."""
    llm.stored = {"venue_name": "Hall", "venue_address": "Kopli 116"}
    llm.drafted = {"venue_name": "Hall", "venue_address": None}
    source = Source(slug="kumu", kind="html", config={})
    db.add(source)
    await db.flush()
    db.add(RawEvent(source_id=source.id, payload={"venue": venue}))
    await make.event(venue_name="Hall, Kopli 116")
    await extract_address_from_venue_name(db)
    await db.flush()
    assert await db.scalar(select(Event.venue_name)) == "Hall"
    [sample] = await samples_of(await try_draft("venue_extract"))
    assert (sample["label"], sample["verdict"]) == ("Hall, Kopli 116", "differs")


async def test_newsletter_extract(db, llm, try_draft):
    llm.stored = {"events": [{"title": "Jazz Night"}, {"title": ""}]}
    llm.drafted = {"events": []}
    email = RawInboundEmail(subject="This week", raw_payload={"text": "Jazz on Friday"})
    db.add(email)
    await db.flush()
    await extract_events_from_email(
        db, email_id=email.id, subject="This week", text_body="Jazz on Friday"
    )
    [sample] = await samples_of(await try_draft("newsletter_extract"))
    assert (sample["label"], sample["verdict"]) == ("This week", "differs")
    assert sample["stored"] == {"events": [{"title": "Jazz Night"}]}
    assert sample["draft"] == {"events": []}


async def test_newsletter_extract_without_a_list_fails(db, llm, try_draft):
    llm.stored, llm.drafted = {"events": []}, {"events": "none"}
    db.add(RawInboundEmail(subject="This week", raw_payload={"text": "Jazz"}))
    await db.flush()
    await extract_events_from_email(
        db, email_id=1, subject="This week", text_body="Jazz"
    )
    await db.flush()
    [sample] = await samples_of(await try_draft("newsletter_extract"))
    assert sample["verdict"] == "fail"


@pytest.mark.parametrize(
    "task", [key for key in RUNTIME_VALUES if key.startswith("prompts.")]
)
async def test_every_prompt_can_be_tried(llm, try_draft, task):
    assert await samples_of(await try_draft(task.removeprefix("prompts."))) == []
