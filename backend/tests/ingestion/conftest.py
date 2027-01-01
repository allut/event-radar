from typing import Any
from unittest.mock import MagicMock

import pytest
from bs4 import BeautifulSoup

from app.ingestion import organizer_sync, publisher_backfill
from app.ingestion.sources import fienta


@pytest.fixture(autouse=True)
def _no_fienta_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fienta requests are paced with a real sleep, which mocked replies don't need."""
    for module in (fienta, organizer_sync, publisher_backfill):
        monkeypatch.setattr(module, "FIENTA_MIN_REQUEST_INTERVAL_SECONDS", 0)


def soup(html: str) -> BeautifulSoup:
    """Parse `html` with the html.parser backend — shared by every ingestion
    test module that builds/inspects a BeautifulSoup tree."""
    return BeautifulSoup(html, "html.parser")


def make_source(
    slug: str = "test-source", url: str = "https://example.test/listing", **config: Any
) -> MagicMock:
    """A stand-in for a Source row, with the config an adapter reads."""
    source = MagicMock()
    source.slug = slug
    source.config = {"url": url, **config}
    return source


def ld_script(json_body: str) -> str:
    return f'<script type="application/ld+json">{json_body}</script>'
