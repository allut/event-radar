"""A selector dry run: parses one live fetch of a source's pages twice, with the
stored and with an admin's draft selectors, so the selectors are the only difference.

The adapter does both parses. The draft reaches it through `draft_applied()`, which
only this run sees.
"""

import asyncio
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter
from os.path import commonprefix
from typing import Any
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app._generated.shared_constants import (
    DRY_RUN_VERDICT_FAIL,
    DRY_RUN_VERDICT_PASS,
    DRY_RUN_VERDICT_WARNING,
    SELECTOR_FIELD_DATE,
    SELECTOR_FIELD_DESCRIPTION,
    SELECTOR_FIELD_IMAGE,
    SELECTOR_FIELD_LINK,
    SELECTOR_FIELD_TITLE,
    SELECTOR_FIELD_VENUE,
)
from app.constants.core import HTML_PARSER, TALLINN_TZ
from app.constants.events import EVENT_STATUS_PUBLISHED
from app.constants.http import URL_SCHEME_HTTPS
from app.constants.ingestion import SOURCE_SLUG_FIENTA
from app.constants.runtime_config import (
    ERROR_SELECTOR_DRY_RUN_DETAIL,
    ERROR_SELECTOR_DRY_RUN_LISTING,
    RUNTIME_KEY_SELECTORS,
    SELECTOR_DRY_RUN_DESCRIPTION_CHARS,
    SELECTOR_DRY_RUN_FETCH_SECONDS,
    SELECTOR_REQUIRED_FIELDS,
)
from app.ingestion.html_utils import localized_description
from app.ingestion.http_client import http_get, source_client
from app.ingestion.registry import ADAPTER_REGISTRY
from app.ingestion.sanitize import html_to_text
from app.ingestion.scrape_selectors import fienta_selectors
from app.ingestion.site_config import FIENTA_BASE_URL
from app.ingestion.sources.html_base import HtmlListingAdapter
from app.models.events import Event, EventSource
from app.models.ingestion import Source
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.store import draft_applied

# What one card's fields hold; None where a selector found nothing.
_Fields = dict[str, str | None]


class PageUnavailable(Exception):
    """The page the run starts from didn't load, so there is nothing to parse."""


class _NotLoaded(Exception):
    """A page didn't load. Its message is the reason."""


@dataclass
class _Card:
    """One card, as the stored and the draft selectors read it: None for a side that
    doesn't find it."""

    label: str | None
    stored: _Fields | None
    draft: _Fields | None

    @property
    def changed(self) -> list[str]:
        if self.stored is None or self.draft is None:
            return []
        return [n for n, value in self.draft.items() if value != self.stored.get(n)]

    @property
    def missing(self) -> list[str]:
        return [name for name, value in (self.draft or {}).items() if value is None]

    @property
    def newly_missing(self) -> list[str]:
        """Those of `missing` that the stored selectors find, or all with no stored
        card."""
        stored = self.stored
        return [n for n in self.missing if stored is None or stored.get(n) is not None]

    def serialized(self) -> dict[str, Any]:
        stored, draft = _shown(self.stored, self.draft)
        return {
            "label": self.label,
            "stored": stored,
            "draft": draft,
            "changed": self.changed,
            "missing": self.missing,
            "newly_missing": self.newly_missing,
        }


def _shown(*sides: _Fields | None) -> list[_Fields | None]:
    """`sides` with their descriptions cut to what the page shows: the same stretch of
    each, around the first difference."""
    texts = [
        side[SELECTOR_FIELD_DESCRIPTION] or ""
        for side in sides
        if side and SELECTOR_FIELD_DESCRIPTION in side
    ]
    size = SELECTOR_DRY_RUN_DESCRIPTION_CHARS
    same = len(commonprefix(texts)) if len(set(texts)) > 1 else 0
    start = max(0, same - size // 2)

    def cut(side: _Fields | None) -> _Fields | None:
        text = (side or {}).get(SELECTOR_FIELD_DESCRIPTION)
        if not side or not text:
            return side
        part = text[start : start + size].strip()
        before = "…" if start else ""
        after = "…" if len(text) > start + size else ""
        return {**side, SELECTOR_FIELD_DESCRIPTION: f"{before}{part}{after}"}

    return [cut(side) for side in sides]


async def _text(request: Awaitable[httpx.Response]) -> str:
    """The page `request` fetches. http_get's own retries could keep an admin waiting
    for minutes, so the whole of it has a limit."""
    try:
        async with asyncio.timeout(SELECTOR_DRY_RUN_FETCH_SECONDS):
            return (await request).text
    except httpx.HTTPStatusError as exc:
        raise _NotLoaded(f"HTTP {exc.response.status_code}") from exc
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise _NotLoaded("timed out") from exc
    # ValueError: host_guard_hook refuses a link off the site.
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        raise _NotLoaded(type(exc).__name__) from exc


def _both[T](entry: RuntimeValue, parsed: Any, read: Callable[[], T]) -> tuple[T, T]:
    """What `read` makes of a page with the stored selectors, and with the draft."""
    stored = read()
    with draft_applied(entry.key, parsed):
        return stored, read()


def _read_listing(adapter: HtmlListingAdapter, html: str) -> list[_Fields]:
    """The cards an ingest would keep, and those only a missing link or title drops."""
    # A soup of its own for each parse: Kumu's takes the hidden text out of it.
    cards = adapter.read_cards(BeautifulSoup(html, HTML_PARSER))
    fields = []
    for card in cards:
        if not adapter.passes_filter(card):
            continue
        starts_at = adapter.parse_date(card)
        fields.append({
            SELECTOR_FIELD_TITLE: card["title"] or None,
            SELECTOR_FIELD_DATE: starts_at.isoformat() if starts_at else None,
            SELECTOR_FIELD_VENUE: card.get("venue") or None,
            SELECTOR_FIELD_IMAGE: card.get("image_url") or None,
            SELECTOR_FIELD_LINK: card["url"] if card["external_id"] else None,
        })
    return fields


def _paired(stored: list[_Fields], draft: list[_Fields]) -> list[_Card]:
    """Each draft card beside the stored one with its link, else its title, else the
    next one that has neither. Then the stored cards the draft doesn't find."""
    pairs: dict[int, int] = {}
    keys: tuple[Callable[[_Fields], Any], ...] = (
        itemgetter(SELECTOR_FIELD_LINK),
        itemgetter(SELECTOR_FIELD_TITLE),
        lambda f: not f[SELECTOR_FIELD_LINK] and not f[SELECTOR_FIELD_TITLE],
    )
    for key in keys:
        # A queue for each key: a listing may repeat an event.
        waiting: defaultdict[Any, deque[int]] = defaultdict(deque)
        taken = set(pairs.values())
        for index, fields in enumerate(stored):
            if index not in taken and key(fields):
                waiting[key(fields)].append(index)
        for index, fields in enumerate(draft):
            if index not in pairs and waiting[key(fields)]:
                pairs[index] = waiting[key(fields)].popleft()
    cards = []
    for index, fields in enumerate(draft):
        found = stored[pairs[index]] if index in pairs else None
        label = fields[SELECTOR_FIELD_TITLE] or (found or {}).get(SELECTOR_FIELD_TITLE)
        cards.append(_Card(label, found, fields))
    taken = set(pairs.values())
    return cards + [
        _Card(fields[SELECTOR_FIELD_TITLE], fields, None)
        for index, fields in enumerate(stored)
        if index not in taken
    ]


def _result(cards: list[_Card], detail_error: str | None = None) -> dict[str, Any]:
    """The verdict and what it rests on. A field some cards miss with the stored
    selectors too is no warning: a site may list cards that never have it."""
    stored = [card.stored for card in cards if card.stored is not None]
    draft = [card.draft for card in cards if card.draft is not None]
    empty = [
        name
        for name in SELECTOR_REQUIRED_FIELDS
        if draft and all(name in fields and fields[name] is None for fields in draft)
    ]
    worse = len(draft) < len(stored) or any(card.newly_missing for card in cards)
    if not draft or empty:
        verdict = DRY_RUN_VERDICT_FAIL
    elif worse or detail_error is not None:
        verdict = DRY_RUN_VERDICT_WARNING
    else:
        verdict = DRY_RUN_VERDICT_PASS
    return {
        "verdict": verdict,
        "stored_count": len(stored),
        "draft_count": len(draft),
        "empty_fields": empty,
        "detail_error": detail_error,
        "cards": [{"id": i, **card.serialized()} for i, card in enumerate(cards)],
    }


async def _dry_run_listing(
    adapter: HtmlListingAdapter, entry: RuntimeValue, parsed: Any
) -> dict[str, Any]:
    req = adapter.listing_request(1)
    if req is None:
        raise ValueError(f"{entry.key} has no listing page")
    async with adapter.open_client() as client:
        try:
            listing = await _text(adapter.fetch_listing(client, req))
        except _NotLoaded as exc:
            raise PageUnavailable(
                ERROR_SELECTOR_DRY_RUN_LISTING.format(label=entry.label, reason=exc)
            ) from exc
        cards = _paired(*_both(entry, parsed, lambda: _read_listing(adapter, listing)))
        first = next(
            (c for c in cards if c.draft and c.draft[SELECTOR_FIELD_LINK]), None
        )
        if first is None or first.draft is None:
            return _result(cards)
        try:
            page = await _text(http_get(client, str(first.draft[SELECTOR_FIELD_LINK])))
        except _NotLoaded as exc:
            return _result(cards, ERROR_SELECTOR_DRY_RUN_DETAIL.format(reason=exc))

    def _description() -> str | None:
        _, html = adapter.extract_localized_text(BeautifulSoup(page, HTML_PARSER))
        return html_to_text(html)

    described = _both(entry, parsed, _description)
    for side, description in zip((first.stored, first.draft), described, strict=True):
        if side is not None:
            side[SELECTOR_FIELD_DESCRIPTION] = description
    return _result(cards)


async def _newest_fienta_event(
    db: AsyncSession, source: Source, host: str | None
) -> tuple[str, str] | None:
    """The title and page of the upcoming event Fienta listed last. The page of one
    that is over redirects to its organizer's."""
    row = (
        await db.execute(
            select(Event.title_orig, Event.url)
            .join(EventSource, EventSource.event_id == Event.id)
            .where(
                EventSource.source_id == source.id,
                Event.status == EVENT_STATUS_PUBLISHED,
                Event.starts_at > datetime.now(TALLINN_TZ),
                # An event merged with another source's may link there instead.
                Event.url.startswith(f"{URL_SCHEME_HTTPS}://{host}/", autoescape=True),
            )
            .order_by(Event.id.desc())
            .limit(1)
        )
    ).first()
    return (row.title_orig, row.url) if row else None


async def _dry_run_fienta(
    db: AsyncSession, source: Source, entry: RuntimeValue, parsed: Any
) -> dict[str, Any]:
    """Fienta lists over an API, so its one selector is tried on the page of an event
    it already listed."""
    host = urlsplit(source.config.get("base_url", FIENTA_BASE_URL)).hostname
    event = await _newest_fienta_event(db, source, host)
    # Give the connection back: the site may take a while to answer.
    await db.commit()
    if event is None:
        return {**_result([]), "verdict": None}
    title, url = event
    async with source_client(host) as client:
        try:
            html = await _text(http_get(client, url))
        except _NotLoaded as exc:
            raise PageUnavailable(
                ERROR_SELECTOR_DRY_RUN_DETAIL.format(reason=exc)
            ) from exc

    def _read() -> _Fields:
        soup = BeautifulSoup(html, HTML_PARSER)
        description = localized_description(soup, fienta_selectors().description)
        return {SELECTOR_FIELD_DESCRIPTION: html_to_text(description)}

    return _result([_Card(title, *_both(entry, parsed, _read))])


async def dry_run_selectors(
    db: AsyncSession, entry: RuntimeValue, draft: Any
) -> dict[str, Any]:
    """Try `draft` on the source's live listing page and the detail page of the first
    card it finds, or on a Fienta event's page. Works while the source is switched
    off, and writes nothing. With no page to try it on, the verdict is None."""
    slug = next(s for s in ADAPTER_REGISTRY if _key(s) == entry.key)
    source = (await db.scalars(select(Source).where(Source.slug == slug))).one()
    parsed = entry.checked(draft)
    if slug == SOURCE_SLUG_FIENTA:
        return await _dry_run_fienta(db, source, entry, parsed)
    # Give the connection back: the site may take a while to answer.
    await db.commit()
    return await _dry_run_listing(ADAPTER_REGISTRY[slug](source), entry, parsed)


def _key(slug: str) -> str:
    return RUNTIME_KEY_SELECTORS.format(slug=slug)
