"""Every event source: slug, kind, listing URL and whether it runs by default.

`registry.py` wires the adapters. They stay out of here because runtime config
imports this module, and an adapter may read a runtime value.
"""

from dataclasses import dataclass

from app.constants.ingestion import (
    SOURCE_KIND_API,
    SOURCE_KIND_HTML_SCRAPE,
    SOURCE_KIND_INBOUND_EMAIL,
    SOURCE_KIND_USER_SUBMISSION,
    SOURCE_SLUG_ESTONIA_CONCERT_HALL,
    SOURCE_SLUG_FIENTA,
    SOURCE_SLUG_FOTOGRAFISKA,
    SOURCE_SLUG_KULTUURIKATEL,
    SOURCE_SLUG_KUMU,
    SOURCE_SLUG_NEWSLETTER,
    SOURCE_SLUG_PILETILEVI,
    SOURCE_SLUG_TELLISKIVI,
    SOURCE_SLUG_USER_SUBMISSION,
)
from app.ingestion.site_config import (
    ESTONIA_CONCERT_HALL_URL,
    KUMU_URL,
    PILETILEVI_BASE_URL,
)


@dataclass(frozen=True)
class SourceDef:
    slug: str
    kind: str
    # An adapter in registry.py. Without one: the newsletter webhook, user
    # submissions, or a retired source.
    has_adapter: bool = False
    url: str | None = None  # the listing URL
    # Repo default of an adapter-backed source's switch (app/runtime_config/sources.py).
    # False on a source with no adapter means retired.
    enabled: bool = True


SOURCE_CATALOG: tuple[SourceDef, ...] = (
    SourceDef(SOURCE_SLUG_FIENTA, SOURCE_KIND_API, has_adapter=True),
    SourceDef(SOURCE_SLUG_TELLISKIVI, SOURCE_KIND_HTML_SCRAPE, enabled=False),
    SourceDef(
        SOURCE_SLUG_KUMU, SOURCE_KIND_HTML_SCRAPE, has_adapter=True, url=KUMU_URL
    ),
    SourceDef(
        SOURCE_SLUG_ESTONIA_CONCERT_HALL,
        SOURCE_KIND_HTML_SCRAPE,
        has_adapter=True,
        url=ESTONIA_CONCERT_HALL_URL,
    ),
    SourceDef(
        SOURCE_SLUG_PILETILEVI,
        SOURCE_KIND_HTML_SCRAPE,
        has_adapter=True,
        url=PILETILEVI_BASE_URL,
    ),
    SourceDef(SOURCE_SLUG_KULTUURIKATEL, SOURCE_KIND_HTML_SCRAPE, enabled=False),
    SourceDef(SOURCE_SLUG_FOTOGRAFISKA, SOURCE_KIND_HTML_SCRAPE, enabled=False),
    SourceDef(SOURCE_SLUG_NEWSLETTER, SOURCE_KIND_INBOUND_EMAIL),
    SourceDef(SOURCE_SLUG_USER_SUBMISSION, SOURCE_KIND_USER_SUBMISSION),
)
