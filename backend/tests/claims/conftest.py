"""Shared helpers for the claims test modules (plain functions, not fixtures)."""

import json
from unittest.mock import MagicMock

from app.constants.ingestion import SOURCE_SLUG_FIENTA

PILETILEVI_EVENT_URL = "https://www.piletilevi.ee/en/tickets/VG7HG4DQLY/some-event"


def fake_event_source(
    *,
    source: MagicMock | None = None,
    publisher_id: int | None = None,
    external_id: str = "100",
    source_slug: str = SOURCE_SLUG_FIENTA,
) -> MagicMock:
    """An EventSource stand-in. Pass ``source`` to reuse a prepared Source mock,
    otherwise one is built from ``source_slug``."""
    es = MagicMock()
    es.id = 7
    es.event_id = 10
    es.external_id = external_id
    es.publisher_id = publisher_id
    if source is None:
        source = MagicMock()
        source.slug = source_slug
        source.config = {}
    es.source = source
    if publisher_id is not None:
        publisher = MagicMock()
        publisher.id = publisher_id
        publisher.external_id = "42"
        es.publisher = publisher
    else:
        es.publisher = None
    return es


def event_page_with_promoter(
    promoter_url="/en/promoters/00-00-0001/example-circus-ou",
):
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@id": f"{PILETILEVI_EVENT_URL}#event",
                "@type": "Event",
                "name": "Some Event",
                "organizer": {
                    "@id": "https://www.piletilevi.ee/#/schema/organization/1"
                },
            },
            {
                "@id": "https://www.piletilevi.ee/#/schema/organization/1",
                "@type": "Organization",
                "name": "Example Circus OÜ",
                "url": promoter_url,
            },
        ],
    }
    return (
        "<html><body>"
        f'<script type="application/ld+json">{json.dumps(graph)}</script>'
        "</body></html>"
    )


def promoter_page(mailto="mailto:examplecircus@own-domain.example"):
    return (
        "<html><body>"
        "<h3>Contacts and additional details</h3>"
        "<div><span>Example Circus OÜ</span>"
        f'<a href="{mailto}">contact</a></div>'
        "</body></html>"
    )
