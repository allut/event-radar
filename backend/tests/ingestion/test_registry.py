"""The source catalog and the adapter registry name the same adapter-backed sources."""

from app.ingestion.catalog import SOURCE_CATALOG
from app.ingestion.registry import ADAPTER_REGISTRY


def test_every_source_marked_with_an_adapter_has_one() -> None:
    marked = [source.slug for source in SOURCE_CATALOG if source.has_adapter]
    assert sorted(ADAPTER_REGISTRY) == sorted(marked)
