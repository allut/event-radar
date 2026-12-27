"""The scrape selectors that apply now, typed per source. Call these for each
page, never once per run: an admin's fix then reaches a scrape that is already
running."""

from app.constants.ingestion import (
    SOURCE_SLUG_ESTONIA_CONCERT_HALL,
    SOURCE_SLUG_FIENTA,
    SOURCE_SLUG_KUMU,
    SOURCE_SLUG_PILETILEVI,
)
from app.constants.runtime_config import RUNTIME_KEY_SELECTORS
from app.runtime_config.selectors import (
    EstoniaConcertHallSelectors,
    FientaSelectors,
    KumuSelectors,
    PiletileviSelectors,
)
from app.runtime_config.store import runtime_value


def fienta_selectors() -> FientaSelectors:
    return runtime_value(RUNTIME_KEY_SELECTORS.format(slug=SOURCE_SLUG_FIENTA))


def kumu_selectors() -> KumuSelectors:
    return runtime_value(RUNTIME_KEY_SELECTORS.format(slug=SOURCE_SLUG_KUMU))


def estonia_concert_hall_selectors() -> EstoniaConcertHallSelectors:
    return runtime_value(
        RUNTIME_KEY_SELECTORS.format(slug=SOURCE_SLUG_ESTONIA_CONCERT_HALL)
    )


def piletilevi_selectors() -> PiletileviSelectors:
    return runtime_value(RUNTIME_KEY_SELECTORS.format(slug=SOURCE_SLUG_PILETILEVI))
