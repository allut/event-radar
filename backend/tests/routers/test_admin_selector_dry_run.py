"""Trying draft scrape selectors over the admin API: one live fetch, parsed with the
stored and the draft selectors, and the verdict on the draft."""

import http
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_admin
from app.constants.core import TALLINN_TZ
from app.ingestion import http_client as ingestion_http
from app.ingestion import selector_dry_run
from app.routers import admin_runtime_config
from app.runtime_config.registry import RUNTIME_VALUES
from app.runtime_config.store import runtime_value
from tests.conftest import router_client, session_factory

KUMU_LISTING = "https://kumu.ekm.ee/en/calendar/"
KUMU_EVENT = "https://kumu.ekm.ee/en/syndmus/"


def kumu_card(slug: str, *, cls: str = "event-grid__item", **parts: str) -> str:
    """A listing card as the repo defaults find it. A part set to "" is left out."""
    fields = {
        "link": f'<a class="card__link" href="{KUMU_EVENT}{slug}/">Open</a>',
        "title": f'<h2 class="card__header-title">Concert {slug}</h2>',
        "date": '<p class="card__header-date-text">12/06/2027 | 19:00</p>',
        "image": f'<img class="image__img lazyload" src="https://kumu.ekm.ee/{slug}.jpg"/>',
        **parts,
    }
    return f'<li class="{cls}">{"".join(fields.values())}</li>'


def kumu_listing(*cards: str) -> str:
    return f'<ul class="event-grid__cards">{"".join(cards)}</ul>'


KUMU_DETAIL = '<div class="single__content-dynamic"><p>About the concert.</p></div>'


class Site:
    """The mocked source site: a page for each URL, and how often each was fetched."""

    def __init__(self) -> None:
        self.pages: dict[str, str | int] = {}
        self.fetched: Counter[str] = Counter()

    def answer(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.fetched[url] += 1
        page = self.pages.get(url, http.HTTPStatus.NOT_FOUND)
        if isinstance(page, int):
            return httpx.Response(page)
        return httpx.Response(http.HTTPStatus.OK, text=page)


@pytest.fixture
def site(monkeypatch) -> Site:
    fake = Site()
    real_client = httpx.AsyncClient

    def _client(**kw: Any) -> httpx.AsyncClient:
        return real_client(transport=httpx.MockTransport(fake.answer), **kw)

    monkeypatch.setattr(httpx, "AsyncClient", _client)
    monkeypatch.setattr(ingestion_http, "resolves_to_private_ip", lambda _: False)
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
    """Factory: try a source's repo-default selectors with some of them changed."""

    async def _try(slug: str, **changes: str) -> Response:
        key = f"selectors.{slug}"
        return await client.post(
            f"/admin/runtime-config/{key}/dry-run",
            json={"value": {**RUNTIME_VALUES[key].default, **changes}},
        )

    return _try


@pytest_asyncio.fixture
async def kumu(db: AsyncSession, make, site) -> Site:
    """Kumu with two complete cards, and the first one's detail page."""
    (await make.source("kumu")).config = {"url": KUMU_LISTING}
    await db.flush()
    site.pages = {
        KUMU_LISTING: kumu_listing(kumu_card("one"), kumu_card("two")),
        f"{KUMU_EVENT}one/": KUMU_DETAIL,
    }
    return site


def result_of(resp: Response) -> dict[str, Any]:
    assert resp.status_code == http.HTTPStatus.OK, resp.text
    return resp.json()


async def test_a_draft_that_finds_every_field_passes(kumu, try_draft):
    result = result_of(await try_draft("kumu"))
    assert result["verdict"] == "pass"
    assert (result["stored_count"], result["draft_count"]) == (2, 2)
    first, second = result["cards"]
    assert (
        first["draft"]
        == first["stored"]
        == {
            "title": "Concert one",
            "date": "2027-06-12T19:00:00+03:00",
            "venue": "Kumu Art Museum",
            "image": "https://kumu.ekm.ee/one.jpg",
            "link": f"{KUMU_EVENT}one/",
            "description": "About the concert.",
        }
    )
    assert (first["changed"], first["missing"]) == ([], [])
    # Only the first card's detail page is fetched.
    assert "description" not in second["draft"]
    assert kumu.fetched == {KUMU_LISTING: 1, f"{KUMU_EVENT}one/": 1}


@pytest.fixture
def store_selectors(override_runtime_value):
    """Factory: make these the stored selectors, over the repo defaults."""

    def _store(slug: str, **changes: str) -> None:
        key = f"selectors.{slug}"
        override_runtime_value(key, {**RUNTIME_VALUES[key].default, **changes})

    return _store


async def test_a_fix_for_a_dead_stored_selector_passes(
    kumu, try_draft, store_selectors
):
    """The reason to try a draft: the stored selectors find nothing any more."""
    store_selectors("kumu", card=".gone")
    result = result_of(await try_draft("kumu"))
    assert result["verdict"] == "pass"
    assert (result["stored_count"], result["draft_count"]) == (0, 2)
    first = result["cards"][0]
    assert (first["stored"], first["changed"]) == (None, [])
    assert first["draft"]["description"] == "About the concert."


async def test_a_draft_that_finds_no_card_fails(kumu, try_draft):
    result = result_of(await try_draft("kumu", card=".gone"))
    assert result["verdict"] == "fail"
    assert (result["stored_count"], result["draft_count"]) == (2, 0)
    assert [(c["stored"]["title"], c["draft"]) for c in result["cards"]] == [
        ("Concert one", None),
        ("Concert two", None),
    ]
    # No card to follow, so the listing is all it fetches.
    assert kumu.fetched == {KUMU_LISTING: 1}


@pytest.mark.parametrize("field", ["title", "date", "link"])
async def test_a_required_field_empty_on_every_card_fails(kumu, try_draft, field):
    result = result_of(await try_draft("kumu", **{field: ".gone"}))
    assert (result["verdict"], result["empty_fields"]) == ("fail", [field])
    # Still the same two cards, each beside its stored self.
    assert result["draft_count"] == 2
    for card in result["cards"]:
        assert card["stored"][field] is not None
        assert card["draft"][field] is None
        assert field in card["changed"]
        assert field in card["missing"]


async def test_a_date_that_does_not_parse_counts_as_empty(kumu, try_draft):
    result = result_of(await try_draft("kumu", date=".card__header-title"))
    assert (result["verdict"], result["empty_fields"]) == ("fail", ["date"])


@pytest.mark.parametrize("field", ["title", "date", "link", "image"])
async def test_a_field_the_stored_selectors_miss_too_passes(kumu, try_draft, field):
    """Some cards have no such field, whatever the selectors: Piletilevi lists season
    tickets with no date."""
    kumu.pages[KUMU_LISTING] = kumu_listing(
        kumu_card("one"), kumu_card("two", **{field: ""})
    )
    result = result_of(await try_draft("kumu"))
    assert (result["verdict"], result["empty_fields"]) == ("pass", [])
    assert [card["missing"] for card in result["cards"]] == [[], [field]]
    assert [card["newly_missing"] for card in result["cards"]] == [[], []]


@pytest.mark.parametrize("field", ["title", "date", "link", "image"])
async def test_a_field_missing_with_no_stored_card_to_compare_is_a_warning(
    kumu, try_draft, store_selectors, field
):
    store_selectors("kumu", card=".gone")
    kumu.pages[KUMU_LISTING] = kumu_listing(
        kumu_card("one"), kumu_card("two", **{field: ""})
    )
    result = result_of(await try_draft("kumu"))
    assert (result["verdict"], result["empty_fields"]) == ("warning", [])
    assert [card["newly_missing"] for card in result["cards"]] == [[], [field]]


async def test_a_field_only_some_cards_lose_is_a_warning(kumu, try_draft):
    kumu.pages[KUMU_LISTING] = kumu_listing(
        kumu_card("one"),
        kumu_card(
            "two", date='<b class="card__header-date-text">12/06/2027 | 19:00</b>'
        ),
    )
    result = result_of(await try_draft("kumu", date="p.card__header-date-text"))
    assert (result["verdict"], result["empty_fields"]) == ("warning", [])
    assert [card["newly_missing"] for card in result["cards"]] == [[], ["date"]]


async def test_an_optional_field_no_card_has_is_a_warning(kumu, try_draft):
    result = result_of(await try_draft("kumu", image=".gone"))
    assert (result["verdict"], result["empty_fields"]) == ("warning", [])


async def test_a_missing_description_is_a_warning(kumu, try_draft):
    result = result_of(await try_draft("kumu", description=".gone"))
    assert result["verdict"] == "warning"
    first = result["cards"][0]
    assert first["stored"]["description"] == "About the concert."
    assert (first["changed"], first["missing"]) == (["description"], ["description"])


async def test_fewer_cards_than_the_stored_selectors_is_a_warning(kumu, try_draft):
    kumu.pages[KUMU_LISTING] = kumu_listing(
        kumu_card("one"), kumu_card("two", cls="event-grid__item sold-out")
    )
    result = result_of(await try_draft("kumu", card="li[class='event-grid__item']"))
    assert result["verdict"] == "warning"
    assert (result["stored_count"], result["draft_count"]) == (2, 1)
    assert [c["draft"] is None for c in result["cards"]] == [False, True]


async def test_a_long_description_is_cut(kumu, try_draft):
    text = "word " * 200
    kumu.pages[f"{KUMU_EVENT}one/"] = (
        f'<div class="single__content-dynamic">{text}</div>'
    )
    [first, _] = result_of(await try_draft("kumu"))["cards"]
    assert first["draft"]["description"].endswith("word…")
    assert len(first["draft"]["description"]) < 300


async def test_a_change_late_in_a_long_description_is_shown(kumu, try_draft):
    kumu.pages[f"{KUMU_EVENT}one/"] = (
        f'<div class="single__content-dynamic">{"word " * 200}<i>The end.</i></div>'
        f'<div class="other">{"word " * 200}Not yet.</div>'
    )
    [first, _] = result_of(await try_draft("kumu", description=".other"))["cards"]
    assert first["changed"] == ["description"]
    assert first["stored"]["description"].endswith("word The end.")
    assert first["draft"]["description"].endswith("word Not yet.")
    assert first["draft"]["description"].startswith("…")


NO_LINK_OR_TITLE = {"link": "", "title": ""}
SAME_LINK = {"link": f'<a class="card__link" href="{KUMU_EVENT}one/">Open</a>'}
SAME_TITLE = {"title": '<h2 class="card__header-title">Concert one</h2>'}


@pytest.mark.parametrize(
    "second",
    [
        SAME_LINK,
        {**SAME_LINK, "date": ""},
        {**SAME_TITLE, "date": ""},
        {**SAME_TITLE, "link": ""},
        NO_LINK_OR_TITLE,
    ],
)
async def test_an_unchanged_draft_never_differs(kumu, try_draft, second):
    """Cards that share a link or title, or have neither, still find their pair."""
    kumu.pages[KUMU_LISTING] = kumu_listing(
        kumu_card("one"), kumu_card("two", **second), kumu_card("three", **second)
    )
    result = result_of(await try_draft("kumu"))
    assert result["verdict"] == "pass"
    assert [
        (c["stored"] == c["draft"], c["newly_missing"]) for c in result["cards"]
    ] == [(True, [])] * 3


async def test_a_card_with_the_same_link_is_paired_before_one_with_the_same_title(
    kumu, try_draft
):
    kumu.pages[KUMU_LISTING] = kumu_listing(
        kumu_card("new", cls="other", **SAME_TITLE), kumu_card("one")
    )
    result = result_of(await try_draft("kumu", card="ul.event-grid__cards > li"))
    pairs = [
        (c["draft"]["link"], c["stored"] and c["stored"]["link"])
        for c in result["cards"]
    ]
    assert pairs == [
        (f"{KUMU_EVENT}new/", None),
        (f"{KUMU_EVENT}one/", f"{KUMU_EVENT}one/"),
    ]


async def test_a_malformed_link_is_a_warning(db, make, site, try_draft):
    base = "https://www.piletilevi.ee"
    (await make.source("piletilevi")).config = {"url": base}
    await db.flush()
    site.pages = {
        f"{base}/en/tickets/all?page=1": """<a class="card" href="javascript:void(0)">
          <div class="card__time-title"><h3>Jazz Night</h3></div>
          <p class="card__time">We 19.08.2026 • 19:00</p></a>"""
    }
    result = result_of(await try_draft("piletilevi"))
    assert result["verdict"] == "warning"
    assert result["detail_error"] == "The event page didn’t load (InvalidURL)."


async def test_a_site_that_keeps_failing_is_given_up_on(kumu, try_draft, monkeypatch):
    monkeypatch.setattr(selector_dry_run, "SELECTOR_DRY_RUN_FETCH_SECONDS", 0.05)
    kumu.pages[KUMU_LISTING] = http.HTTPStatus.SERVICE_UNAVAILABLE
    resp = await try_draft("kumu")
    assert resp.status_code == http.HTTPStatus.BAD_GATEWAY
    assert resp.json()["detail"] == "Kumu’s listing page didn’t load (timed out)."


async def test_a_detail_page_that_does_not_load_is_a_warning(kumu, try_draft):
    kumu.pages[f"{KUMU_EVENT}one/"] = http.HTTPStatus.NOT_FOUND
    result = result_of(await try_draft("kumu"))
    assert result["verdict"] == "warning"
    assert result["detail_error"] == "The event page didn’t load (HTTP 404)."
    assert "description" not in result["cards"][0]["draft"]


async def test_it_never_follows_a_link_off_the_site(kumu, try_draft):
    off_site = "https://evil.example/one/"
    kumu.pages[off_site] = KUMU_DETAIL
    kumu.pages[KUMU_LISTING] = kumu_listing(
        kumu_card("one", link=f'<a class="card__link" href="{off_site}">Open</a>')
    )
    result = result_of(await try_draft("kumu"))
    assert result["verdict"] == "warning"
    assert result["detail_error"] is not None
    assert off_site not in kumu.fetched


async def test_a_listing_page_that_does_not_load_is_a_502(kumu, try_draft):
    kumu.pages[KUMU_LISTING] = http.HTTPStatus.FORBIDDEN
    resp = await try_draft("kumu")
    assert resp.status_code == http.HTTPStatus.BAD_GATEWAY
    assert resp.json()["detail"] == "Kumu’s listing page didn’t load (HTTP 403)."


async def test_a_switched_off_source_can_be_tried(
    kumu, try_draft, override_runtime_value
):
    override_runtime_value("sources.kumu.enabled", False)
    assert result_of(await try_draft("kumu"))["verdict"] == "pass"


async def test_an_invalid_draft_is_refused_before_any_fetch(kumu, try_draft):
    resp = await try_draft("kumu", card="li[")
    assert resp.status_code == http.HTTPStatus.UNPROCESSABLE_ENTITY
    assert "Card is not a valid CSS selector" in resp.json()["detail"]
    assert not kumu.fetched


async def test_only_the_dry_run_sees_the_draft(kumu, try_draft):
    result_of(await try_draft("kumu", card=".gone"))
    assert runtime_value("selectors.kumu").card != ".gone"


async def test_concert_hall_cards_outside_tallinn_are_left_out(
    db, make, site, try_draft
):
    """Its listing covers the whole country, and an ingest keeps Tallinn's."""
    (await make.source("estonia_concert_hall")).config = {
        "url": "https://concert.ee/en/"
    }
    await db.flush()
    row = """<div class="row"><div class="info"><h2><a href="https://concert.ee/en/{0}/">
        Recital {0}</a></h2></div><p class="event-date">3.07</p><p class="event-time">
        20:00</p><p class="event-location">{0}</p><p class="event-venue">Alexela</p>
        <div class="image" style="background-image: url(https://concert.ee/a.jpg)"></div>
        </div>"""
    listing = "https://concert.ee/wp-admin/admin-ajax.php"
    site.pages = {
        listing: f'<div class="event-list">{row.format("Tallinn")}{row.format("Tartu")}</div>',
        "https://concert.ee/en/Tallinn/": '<div class="main"><p>About it.</p></div>',
    }
    result = result_of(await try_draft("estonia_concert_hall"))
    assert (result["verdict"], site.fetched[listing]) == ("pass", 1)
    assert [c["draft"]["title"] for c in result["cards"]] == ["Recital Tallinn"]
    # Two fetches in all: no ticket-price lookup.
    assert sum(site.fetched.values()) == 2


async def test_piletilevi_links_are_completed(db, make, site, try_draft):
    base = "https://www.piletilevi.ee"
    (await make.source("piletilevi")).config = {"url": base}
    await db.flush()
    path = "/en/tickets/AA1/jazz-night"
    site.pages = {
        f"{base}/en/tickets/all?page=1": f"""<a class="card" href="{path}">
          <div class="card__time-title"><h3>Jazz Night</h3></div>
          <p class="card__time">We 19.08.2026 • 19:00</p>
          <p data-cy="card-description">Jazz Club, Tallinn</p>
          <img class="card__image" src="/one.jpg"/></a>""",
        f"{base}{path}": '<div class="event__description"><p>A jazz evening.</p></div>',
    }
    result = result_of(await try_draft("piletilevi"))
    assert result["verdict"] == "pass"
    [card] = result["cards"]
    assert card["draft"] == {
        "title": "Jazz Night",
        "date": "2026-08-19T19:00:00+03:00",
        "venue": "Jazz Club, Tallinn",
        "image": f"{base}/one.jpg",
        "link": f"{base}{path}",
        "description": "A jazz evening.",
    }
    assert sum(site.fetched.values()) == 2


FIENTA_EVENT = "https://fienta.com/jazz-night"


@pytest_asyncio.fixture
async def fienta(db: AsyncSession, make, site) -> Site:
    """Fienta with upcoming events: the newest one's page has a description."""
    source = await make.source("fienta")
    source.config = {"base_url": "https://fienta.com/api/v1/public/events"}
    soon = datetime.now(TALLINN_TZ) + timedelta(days=1)
    for title, url, status in [
        ("Older Night", "https://fienta.com/older-night", "published"),
        ("Jazz Night", FIENTA_EVENT, "published"),
        ("Dropped Night", "https://fienta.com/dropped-night", "cancelled"),
        # Merged into another source's listing, so its link isn't Fienta's.
        ("Merged Night", "https://www.piletilevi.ee/en/tickets/AA1/m", "published"),
    ]:
        event = await make.event(
            title_orig=title, url=url, status=status, starts_at=soon, ends_at=None
        )
        await make.listing(event, source)
    # Fienta redirects the page of an event that is over to its organizer's.
    over = await make.event(
        title_orig="Last Night",
        url="https://fienta.com/last-night",
        starts_at=soon - timedelta(days=2),
        ends_at=None,
    )
    await make.listing(over, source)
    site.pages = {FIENTA_EVENT: '<div class="rich-text"><p>A jazz evening.</p></div>'}
    return site


async def test_fienta_tries_its_newest_events_page(fienta, try_draft):
    result = result_of(await try_draft("fienta"))
    assert (result["verdict"], fienta.fetched) == ("pass", {FIENTA_EVENT: 1})
    [card] = result["cards"]
    assert card["draft"] == card["stored"] == {"description": "A jazz evening."}
    assert card["label"] == "Jazz Night"
    assert fienta.fetched == {FIENTA_EVENT: 1}


async def test_a_fienta_draft_that_finds_no_description_is_a_warning(fienta, try_draft):
    """The page's JSON-LD would fill in at ingest, so nothing is lost for certain."""
    result = result_of(await try_draft("fienta", description=".gone"))
    assert result["verdict"] == "warning"
    [card] = result["cards"]
    assert card["stored"] == {"description": "A jazz evening."}
    assert (card["draft"], card["missing"]) == ({"description": None}, ["description"])


async def test_a_fienta_page_with_no_description_at_all_passes(fienta, try_draft):
    fienta.pages = {FIENTA_EVENT: "<p>Tickets</p>"}
    result = result_of(await try_draft("fienta"))
    assert result["verdict"] == "pass"
    assert result["cards"][0]["missing"] == ["description"]


async def test_a_fienta_page_that_does_not_load_is_a_502(fienta, try_draft):
    fienta.pages = {}
    resp = await try_draft("fienta")
    assert resp.status_code == http.HTTPStatus.BAD_GATEWAY
    assert resp.json()["detail"] == "The event page didn’t load (HTTP 404)."


async def test_fienta_with_no_event_yet_has_nothing_to_try(db, make, site, try_draft):
    source = await make.source("fienta")
    source.config = {"base_url": "https://fienta.com/api/v1/public/events"}
    await db.flush()
    result = result_of(await try_draft("fienta"))
    assert (result["verdict"], result["cards"]) == (None, [])
    assert not site.fetched
