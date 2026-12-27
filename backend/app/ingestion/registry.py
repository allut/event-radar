"""The adapter of each source that `catalog.py` marks `has_adapter`."""

from app.constants.ingestion import (
    SOURCE_SLUG_ESTONIA_CONCERT_HALL,
    SOURCE_SLUG_FIENTA,
    SOURCE_SLUG_KUMU,
    SOURCE_SLUG_PILETILEVI,
)
from app.ingestion.sources.estonia_concert_hall import EstoniaConcertHallAdapter
from app.ingestion.sources.fienta import FientaAdapter
from app.ingestion.sources.kumu import KumuAdapter
from app.ingestion.sources.piletilevi import PiletileviAdapter

ADAPTER_REGISTRY: dict[str, type] = {
    SOURCE_SLUG_FIENTA: FientaAdapter,
    SOURCE_SLUG_KUMU: KumuAdapter,
    SOURCE_SLUG_ESTONIA_CONCERT_HALL: EstoniaConcertHallAdapter,
    SOURCE_SLUG_PILETILEVI: PiletileviAdapter,
}
