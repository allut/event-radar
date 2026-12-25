"""Source switches: whether each adapter-backed source is ingested and refetched.
A retired source has no adapter, so it gets no switch."""

from typing import Any

from app._generated.shared_constants import RUNTIME_TYPE_BOOLEAN
from app.constants.ingestion import SOURCE_LABELS
from app.constants.runtime_config import (
    RUNTIME_AREA_SOURCES,
    RUNTIME_KEY_SOURCE_ENABLED,
    RUNTIME_KIND_TUNABLE,
)
from app.ingestion.catalog import SOURCE_CATALOG
from app.runtime_config.entry import RuntimeValue


def _check_switch(value: Any) -> None:
    if not isinstance(value, bool):
        raise ValueError("must be on or off")


SOURCE_VALUES = tuple(
    RuntimeValue(
        key=RUNTIME_KEY_SOURCE_ENABLED.format(slug=source.slug),
        area=RUNTIME_AREA_SOURCES,
        label=SOURCE_LABELS[source.slug],
        kind=RUNTIME_KIND_TUNABLE,
        type=RUNTIME_TYPE_BOOLEAN,
        validate=_check_switch,
        parse=bool,
        default=source.enabled,
    )
    for source in SOURCE_CATALOG
    if source.has_adapter
)
