"""Adapters find their fields with the scrape selectors that apply now, so an
admin's override changes what a page yields without a deploy."""

import logging
from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.ingestion.site_config import FIENTA_BASE_URL
from app.ingestion.sources.estonia_concert_hall import EstoniaConcertHallAdapter
from app.ingestion.sources.fienta import FientaAdapter
from app.ingestion.sources.kumu import KumuAdapter
from app.ingestion.sources.piletilevi import PiletileviAdapter
from app.runtime_config.registry import RUNTIME_VALUES
from tests.ingestion.conftest import make_source, soup

Override = Callable[..., None]


@pytest.fixture
def override_selectors(override_runtime_value) -> Override:
    """Factory: change some of a source's selectors and keep the others."""

    def _override(slug: str, **changes: str) -> None:
        key = f"selectors.{slug}"
        override_runtime_value(key, {**RUNTIME_VALUES[key].default, **changes})

    return _override


KUMU = KumuAdapter(make_source("kumu", "https://kumu.ekm.ee/en/calendar/"))
CONCERT_HALL = EstoniaConcertHallAdapter(
    make_source("estonia_concert_hall", "https://concert.ee/en/")
)

# Each page as its site might look after a redesign: every class is new.
KUMU_NEW_LISTING = """
<article class="new-card">
  <a class="new-link" href="https://kumu.ekm.ee/en/syndmus/one/">Open</a>
  <h3 class="new-title">Example Concert <i class="new-hidden">12/06</i></h3>
  <time class="new-date">12/06/2026 | 19:00</time>
  <img class="new-image" src="https://kumu.ekm.ee/one.jpg"/>
</article>
"""
KUMU_NEW_SELECTORS = {
    "card": "article.new-card",
    "link": "a.new-link",
    "title": ".new-title",
    "hidden": ".new-hidden",
    "date": ".new-date",
    "image": ".new-image",
}
KUMU_NEW_DETAIL = """
<div class="new-text"><p>About the concert.</p></div>
<span>Adult</span>
<div class="new-price">€16
  <p class="new-tier"><b class="new-label">Family</b> <b class="new-amount">€32</b></p>
</div>
"""

CONCERT_HALL_NEW_LISTING = """
<article class="new-card">
  <h3><a href="https://concert.ee/en/one/">Example Recital</a></h3>
  <p class="new-date">3.07</p><p class="new-time">20:00</p>
  <p class="new-city">Tallinn</p><p class="new-venue">Alexela</p>
  <div class="new-image" style="background-image: url(https://concert.ee/one.jpg)"></div>
</article>
"""

PILETILEVI_NEW_LISTING = """
<a class="new-card" href="/en/tickets/AA1/jazz-night">
  <h4>Jazz Night</h4>
  <p class="new-date">We 19.08.2026 • 19:00</p>
  <p class="new-venue">Jazz Club, Tallinn</p>
  <img class="new-image" src="/one.jpg"/>
</a>
"""
PILETILEVI_NEW_DETAIL = """
<div class="new-text"><p>A jazz evening.</p></div>
<section class="new-block"><div><h3>Important information</h3></div><p>Age limit: 18+.</p></section>
"""


class TestKumu:
    def test_listing_selectors(self, override_selectors):
        page = soup(KUMU_NEW_LISTING)
        assert KUMU.parse_cards(page) == []
        override_selectors("kumu", **KUMU_NEW_SELECTORS)
        [card] = KUMU.parse_cards(page)
        assert (card["url"], card["title"], card["date_str"], card["image_url"]) == (
            "https://kumu.ekm.ee/en/syndmus/one/",
            "Example Concert",
            "12/06/2026 | 19:00",
            "https://kumu.ekm.ee/one.jpg",
        )

    def test_an_empty_optional_selector_skips_its_field(self, override_selectors):
        override_selectors("kumu", **{**KUMU_NEW_SELECTORS, "hidden": "", "image": ""})
        [card] = KUMU.parse_cards(soup(KUMU_NEW_LISTING))
        assert (card["title"], card["image_url"]) == ("Example Concert 12/06", None)

    async def test_detail_selectors(self, override_selectors):
        override_selectors(
            "kumu",
            description=".new-text",
            price=".new-price",
            price_tier=".new-tier",
            price_tier_label=".new-label",
            price_tier_amount=".new-amount",
        )
        card: dict[str, Any] = {}
        await KUMU.parse_detail(MagicMock(), soup(KUMU_NEW_DETAIL), card)
        assert card["description"] == "<p>About the concert.</p>"
        assert card["price_hint"] == "Adult €16, Family €32"

    async def test_empty_detail_selectors_leave_the_card_alone(
        self, override_selectors
    ):
        override_selectors("kumu", description="", price="")
        card: dict[str, Any] = {}
        await KUMU.parse_detail(MagicMock(), soup(KUMU_NEW_DETAIL), card)
        assert card == {}

    async def test_an_empty_tier_selector_keeps_the_headline_price(
        self, override_selectors
    ):
        override_selectors("kumu", price=".new-price", price_tier="")
        card: dict[str, Any] = {}
        await KUMU.parse_detail(MagicMock(), soup(KUMU_NEW_DETAIL), card)
        assert card["price_hint"] == "Adult €16"


class TestEstoniaConcertHall:
    def test_listing_selectors(self, override_selectors):
        page = soup(CONCERT_HALL_NEW_LISTING)
        assert CONCERT_HALL.parse_cards(page) == []
        override_selectors(
            "estonia_concert_hall",
            card=".new-card",
            title="h3 a",
            date=".new-date",
            time=".new-time",
            location=".new-city",
            venue=".new-venue",
            image=".new-image",
        )
        [card] = CONCERT_HALL.parse_cards(page)
        assert card == {
            "external_id": "https://concert.ee/en/one/",
            "title": "Example Recital",
            "date_text": "3.07",
            "time_text": "20:00",
            "location": "Tallinn",
            "venue": "Alexela",
            "image_url": "https://concert.ee/one.jpg",
            "url": "https://concert.ee/en/one/",
        }

    async def test_detail_selector(self, override_selectors):
        override_selectors("estonia_concert_hall", description=".new-text")
        card: dict[str, Any] = {}
        page = soup('<div class="new-text"><p>About the recital.</p></div>')
        await CONCERT_HALL.parse_detail(MagicMock(), page, card)
        assert card["description"] == "<p>About the recital.</p>"


class TestPiletilevi:
    @pytest.fixture
    def adapter(self) -> PiletileviAdapter:
        return PiletileviAdapter(make_source("piletilevi", "https://www.piletilevi.ee"))

    @pytest.fixture
    def new_listing(self, override_selectors) -> Override:
        def _override(**changes: str) -> None:
            override_selectors(
                "piletilevi",
                **{
                    "card": "a.new-card",
                    "title": "h4",
                    "date": ".new-date",
                    "venue": ".new-venue",
                    "image": ".new-image",
                    **changes,
                },
            )

        return _override

    def test_listing_selectors(self, adapter, new_listing):
        page = soup(PILETILEVI_NEW_LISTING)
        assert adapter.parse_cards(page) == []
        new_listing()
        assert adapter.parse_cards(page) == [
            {
                "external_id": "/en/tickets/AA1/jazz-night",
                "title": "Jazz Night",
                "date_str": "We 19.08.2026 • 19:00",
                "venue": "Jazz Club, Tallinn",
                "image_url": "https://www.piletilevi.ee/one.jpg",
                "url": "https://www.piletilevi.ee/en/tickets/AA1/jazz-night",
            }
        ]

    def test_a_dead_venue_selector_is_named_as_it_applies_now(
        self, adapter, new_listing, caplog
    ):
        new_listing(venue=".gone")
        with caplog.at_level(logging.WARNING):
            adapter.parse_cards(soup(PILETILEVI_NEW_LISTING))
        assert "selector .gone may be dead" in caplog.text

    def test_an_empty_venue_selector_is_not_reported_dead(
        self, adapter, new_listing, caplog
    ):
        new_listing(venue="")
        with caplog.at_level(logging.WARNING):
            [card] = adapter.parse_cards(soup(PILETILEVI_NEW_LISTING))
        assert card["venue"] == ""
        assert caplog.text == ""

    @pytest.mark.parametrize(
        ("changes", "info"),
        [
            (
                {"info_heading": "h3", "info_block": "section.new-block"},
                "Age limit: 18+.",
            ),
            ({"info_heading": "h3", "info_block": ""}, None),
            ({"info_heading": "", "info_block": "section.new-block"}, None),
        ],
    )
    async def test_detail_selectors(self, adapter, override_selectors, changes, info):
        override_selectors("piletilevi", description=".new-text", **changes)
        card: dict[str, Any] = {}
        await adapter.parse_detail(MagicMock(), soup(PILETILEVI_NEW_DETAIL), card)
        assert card["description"] == "<p>A jazz evening.</p>"
        if info is None:
            assert card["important_info"] is None
        else:
            assert info in card["important_info"]


class TestFienta:
    @pytest.mark.parametrize(
        ("selector", "description"),
        [
            ("div.new-text", "<p>Uus kirjeldus</p>"),
            # Without a match, or a selector, the page's JSON-LD fills in.
            ("div.gone", "JSON-LD kirjeldus"),
            ("", "JSON-LD kirjeldus"),
        ],
    )
    async def test_detail_page_selector(
        self, override_selectors, selector, description
    ):
        base = str(httpx.URL(FIENTA_BASE_URL).join("/")).rstrip("/")
        pages = {
            "/en/one": f'<html lang="en"><link rel="alternate" hreflang="et" href="{base}/et/one"></html>',
            "/et/one": """
              <html lang="et"><script type="application/ld+json">
              {"@type": "Event", "name": "Kontsert", "description": "JSON-LD kirjeldus"}
              </script><div class="new-text"><p>Uus kirjeldus</p></div></html>""",
        }

        async def handler(request: httpx.Request) -> httpx.Response:
            if page := pages.get(request.url.path):
                return httpx.Response(200, text=page)
            return httpx.Response(200, json=[{"id": "1", "url": f"{base}/en/one"}])

        override_selectors("fienta", description=selector)
        real_client = httpx.AsyncClient
        with (
            patch(
                "app.ingestion.sources.fienta.httpx.AsyncClient",
                lambda **_: real_client(transport=httpx.MockTransport(handler)),
            ),
            patch("app.ingestion.http_client.asyncio.sleep", AsyncMock()),
        ):
            source = make_source("fienta", "", organizer_ids=[42])
            [item] = await FientaAdapter(source).fetch_raw(set())
        assert item["_detail_localized"]["description"]["et"] == description
