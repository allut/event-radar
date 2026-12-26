from typing import Any
from unittest.mock import MagicMock

from bs4 import BeautifulSoup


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
