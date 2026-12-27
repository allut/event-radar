"""Whether a source is on now: its admin switch, or its catalog flag when it has none."""

from app.constants.runtime_config import RUNTIME_KEY_SOURCE_ENABLED
from app.ingestion.catalog import SOURCE_CATALOG
from app.runtime_config.store import runtime_value


def source_enabled(slug: str) -> bool:
    """What the switch of an adapter-backed source says now."""
    return runtime_value(RUNTIME_KEY_SOURCE_ENABLED.format(slug=slug))


def sources_switched_off() -> list[str]:
    """Slugs of the adapter-backed sources that are off now."""
    return [
        source.slug
        for source in SOURCE_CATALOG
        if source.has_adapter and not source_enabled(source.slug)
    ]


def enabled_source_count() -> int:
    """How many of the catalog's sources are on. One with no switch counts by its
    catalog flag, which is False once it is retired."""
    return sum(
        source_enabled(source.slug) if source.has_adapter else source.enabled
        for source in SOURCE_CATALOG
    )
