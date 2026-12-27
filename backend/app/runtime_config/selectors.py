"""Scrape selectors: the CSS selectors each adapter finds its fields with, one
value per source. A site's hosts, paths and formats stay in
app/ingestion/site_config.py."""

from dataclasses import asdict, dataclass, field, fields
from functools import partial
from typing import Any

from soupsieve import SelectorSyntaxError
from soupsieve import compile as compile_selector

from app._generated.shared_constants import RUNTIME_TYPE_SELECTORS
from app.constants.ingestion import (
    SOURCE_LABELS,
    SOURCE_SLUG_ESTONIA_CONCERT_HALL,
    SOURCE_SLUG_FIENTA,
    SOURCE_SLUG_KUMU,
    SOURCE_SLUG_PILETILEVI,
)
from app.constants.runtime_config import (
    RUNTIME_AREA_SELECTORS,
    RUNTIME_KEY_SELECTORS,
    RUNTIME_KIND_TUNABLE,
)
from app.ingestion.catalog import SOURCE_CATALOG
from app.runtime_config.entry import RuntimeValue, RuntimeValueField


def _required(label: str, default: str) -> str:
    """A selector the source can't be scraped without."""
    value: str = field(default=default, metadata={"label": label, "required": True})
    return value


def _optional(label: str, default: str) -> str:
    """A selector an admin may leave empty: the adapter then skips what it finds
    (`app/ingestion/html_utils.py::select_first`)."""
    value: str = field(default=default, metadata={"label": label, "required": False})
    return value


@dataclass(frozen=True)
class FientaSelectors:
    """Fienta lists over an API, so only its detail page is scraped."""

    description: str = _optional("Description (event page)", "div.rich-text")


@dataclass(frozen=True)
class KumuSelectors:
    card: str = _required("Card", "ul.event-grid__cards > li.event-grid__item")
    link: str = _required("Link", "a.card__link")
    title: str = _required("Title", "h2.card__header-title")
    hidden: str = _optional("Hidden text in the title", ".h-visually-hidden")
    date: str = _required("Date", ".card__header-date-text")
    image: str = _optional("Image", "img.image__img.lazyload")
    description: str = _optional("Description (event page)", ".single__content-dynamic")
    price: str = _optional("Price (event page)", ".event-header__ticket-price")
    price_tier: str = _optional("Price tier", ".tooltip-list__item")
    price_tier_label: str = _optional("Price tier label", ".tooltip-list__item-title")
    price_tier_amount: str = _optional("Price tier amount", ".tooltip-list__item-value")


@dataclass(frozen=True)
class EstoniaConcertHallSelectors:
    card: str = _required("Card", ".event-list .row")
    title: str = _required("Title and link", ".info h2 a")
    date: str = _required("Date", ".event-date")
    time: str = _optional("Time", ".event-time")
    # Required: a row with no location is dropped as outside Tallinn.
    location: str = _required("Location", ".event-location")
    venue: str = _optional("Venue", ".event-venue")
    image: str = _optional("Image", ".image")
    description: str = _optional("Description (event page)", ".main")


@dataclass(frozen=True)
class PiletileviSelectors:
    card: str = _required("Card and link", "a.card")
    title: str = _required("Title", ".card__time-title h3")
    date: str = _required("Date", ".card__time")
    venue: str = _optional("Venue", '[data-cy="card-description"]')
    image: str = _optional("Image", "img.card__image")
    description: str = _optional("Description (event page)", ".event__description")
    # The heading has no class of its own, so it is told apart by its text
    # (PILETILEVI_IMPORTANT_INFO_HEADINGS).
    info_heading: str = _optional("Important information heading", "h2")
    # Around the heading: keeps the text to that one block of the page.
    info_block: str = _optional(
        "Important information block", "div.white-rounded-block"
    )
    # The only mailto: link of a promoter's profile page (claim verification).
    promoter_contact: str = _optional(
        "Contact email (promoter page)", "a[href^='mailto:']"
    )


_SELECTORS_BY_SLUG: dict[str, type[Any]] = {
    SOURCE_SLUG_FIENTA: FientaSelectors,
    SOURCE_SLUG_KUMU: KumuSelectors,
    SOURCE_SLUG_ESTONIA_CONCERT_HALL: EstoniaConcertHallSelectors,
    SOURCE_SLUG_PILETILEVI: PiletileviSelectors,
}


def _check_selector(spec: RuntimeValueField, value: Any) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{spec.label} must be text")
    if value != value.strip():
        raise ValueError(f"{spec.label} must not start or end with a space")
    if not value:
        if spec.required:
            raise ValueError(f"{spec.label} must not be empty")
        return
    try:
        compile_selector(value)
    # NotImplementedError: a pseudo-element, which selects no element.
    except (SelectorSyntaxError, NotImplementedError):
        raise ValueError(f"{spec.label} is not a valid CSS selector") from None


def _check_selectors(specs: tuple[RuntimeValueField, ...], value: Any) -> None:
    if not isinstance(value, dict) or value.keys() != {spec.name for spec in specs}:
        raise ValueError("must hold exactly the selectors of its form")
    for spec in specs:
        _check_selector(spec, value[spec.name])


def _source_selectors(slug: str, selectors: type[Any]) -> RuntimeValue:
    specs = tuple(
        RuntimeValueField(f.name, f.metadata["label"], f.metadata["required"])
        for f in fields(selectors)
    )
    return RuntimeValue(
        key=RUNTIME_KEY_SELECTORS.format(slug=slug),
        area=RUNTIME_AREA_SELECTORS,
        label=SOURCE_LABELS[slug],
        kind=RUNTIME_KIND_TUNABLE,
        type=RUNTIME_TYPE_SELECTORS,
        validate=partial(_check_selectors, specs),
        parse=lambda value: selectors(**value),
        default=asdict(selectors()),
        fields=specs,
    )


SELECTOR_VALUES = tuple(
    _source_selectors(source.slug, _SELECTORS_BY_SLUG[source.slug])
    for source in SOURCE_CATALOG
    if source.slug in _SELECTORS_BY_SLUG
)
