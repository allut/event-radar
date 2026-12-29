"""Unit tests for Fienta organizer lifecycle (app/ingestion/organizer_sync.py)."""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.constants.core import TALLINN_TZ
from app.constants.ingestion import (
    PUBLISHER_STATUS_ACTIVE,
    PUBLISHER_STATUS_RETIRED,
    SOURCE_KIND_API,
    SOURCE_SLUG_FIENTA,
    STALE_ORGANIZER_RETIRE_DAYS,
)
from app.ingestion import organizer_sync
from app.ingestion.organizer_sync import sync_fienta_organizers
from app.models.ingestion import Source
from app.models.claims import Publisher
from tests.http_responses import json_response, text_response


def _source(config: dict) -> Source:
    return Source(slug=SOURCE_SLUG_FIENTA, kind=SOURCE_KIND_API, config=config)


def _resp(events: list[dict]) -> httpx.Response:
    return json_response({"events": events})


@pytest.mark.asyncio
async def test_no_fienta_source_returns_empty_dict(mock_db):
    mock_db.scalar.return_value = None

    result = await sync_fienta_organizers(mock_db)

    assert result == {}


@pytest.mark.asyncio
async def test_newly_stale_organizer_records_stale_since(mock_db):
    source = _source({"organizer_ids": [42], "organizer_names": {"42": "Dead Org"}})
    mock_db.scalar.return_value = source

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([]), _resp([])],  # organizer probe, then discovery scan
    ):
        result = await sync_fienta_organizers(mock_db)

    assert 42 in result["stale"]
    assert "42" in source.config["stale_since"]
    assert 42 in source.config["organizer_ids"]  # not retired yet
    assert 42 not in source.config.get("retired_organizer_ids", [])


@pytest.mark.asyncio
async def test_revived_organizer_clears_stale_since(mock_db):
    since = datetime.now(tz=TALLINN_TZ).isoformat()
    source = _source({
        "organizer_ids": [42],
        "organizer_names": {"42": "Org"},
        "stale_since": {"42": since},
        "stale_organizer_ids": [42],
    })
    mock_db.scalar.return_value = source

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([{"id": 1}]), _resp([])],  # organizer now has events
    ):
        result = await sync_fienta_organizers(mock_db)

    assert 42 not in result["stale"]
    assert "42" not in source.config["stale_since"]
    assert 42 not in source.config["stale_organizer_ids"]


@pytest.mark.asyncio
async def test_retirement_after_grace_period(mock_db):
    long_ago = (
        datetime.now(tz=TALLINN_TZ) - timedelta(days=STALE_ORGANIZER_RETIRE_DAYS + 1)
    ).isoformat()
    source = _source({
        "organizer_ids": [42],
        "organizer_names": {"42": "Long Dead Org"},
        "stale_since": {"42": long_ago},
        "stale_organizer_ids": [42],
    })
    mock_db.scalar.return_value = source

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([]), _resp([])],  # still 0 events
    ):
        result = await sync_fienta_organizers(mock_db)

    assert 42 in result["retired"]
    assert 42 not in source.config["organizer_ids"]
    assert 42 in source.config["retired_organizer_ids"]
    assert "42" not in source.config["stale_since"]
    assert 42 not in source.config["stale_organizer_ids"]


@pytest.mark.asyncio
async def test_http_error_preserves_prior_stale_since(mock_db):
    since = datetime.now(tz=TALLINN_TZ).isoformat()
    source = _source({
        "organizer_ids": [42],
        "organizer_names": {"42": "Org"},
        "stale_since": {"42": since},
        "stale_organizer_ids": [42],
    })
    mock_db.scalar.return_value = source

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[httpx.ConnectError("boom"), _resp([])],
    ):
        result = await sync_fienta_organizers(mock_db)

    # Transient error: stale_since entry must survive unchanged (not cleared).
    assert source.config["stale_since"]["42"] == since
    assert 42 in result["stale"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        "<html>Bad gateway</html>",
        "[]",
        '{"events": null}',
        '{"error": "busy"}',
        '{"events": "x"}',
        '{"events": ["x"]}',
    ],
)
async def test_an_unreadable_reply_skips_only_that_organizer(
    mock_db, body, caplog, monkeypatch
):
    monkeypatch.setattr(organizer_sync, "FIENTA_MIN_REQUEST_INTERVAL_SECONDS", 0)
    since = datetime.now(tz=TALLINN_TZ).isoformat()
    source = _source({"organizer_ids": [41, 42, 43], "stale_since": {"42": since}})
    mock_db.scalar.return_value = source
    unreadable = text_response(body)

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        # Three probes, then the scan.
        side_effect=[unreadable, unreadable, _resp([]), unreadable],
    ):
        result = await sync_fienta_organizers(mock_db)

    assert 41 not in result["stale"]
    assert source.config["stale_since"]["42"] == since
    assert 43 in result["stale"]
    assert "43" in source.config["stale_since"]
    assert "discovery scan failed" in caplog.text


@pytest.mark.asyncio
async def test_discovery_revives_retired_organizer(mock_db):
    source = _source({
        "organizer_ids": [],
        "organizer_names": {},
        "retired_organizer_ids": [99],
    })
    mock_db.scalar.return_value = source

    discovery_events = [{"organizer_id": 99, "organizer_name": "Reborn Org"}] * 5
    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp(discovery_events)],  # no organizer probes (empty list)
    ):
        result = await sync_fienta_organizers(mock_db)

    assert (99, "Reborn Org") in result["added"]
    assert 99 in source.config["organizer_ids"]
    assert 99 not in source.config["retired_organizer_ids"]


def _page(events: list[dict], page: int, last_page: int) -> httpx.Response:
    next_url = (
        f"https://fienta.com/api/v1/public/events?page={page + 1}&city=Tallinn"
        if page < last_page
        else None
    )
    return json_response({
        "events": events,
        "pagination": {
            "page": page,
            "last_page": last_page,
            "next_page_url": next_url,
        },
    })


def _events_for(oid: int, name: str, n: int) -> list[dict]:
    return [{"organizer_id": oid, "organizer_name": name}] * n


@pytest.mark.asyncio
async def test_discovery_counts_events_across_all_pages(mock_db):
    # Organizer 7 has 1 event per page: only reaches the 3-event threshold if
    # every page is read (#634).
    source = _source({"organizer_ids": [], "organizer_names": {}})
    mock_db.scalar.return_value = source

    pages = [_page(_events_for(7, "Late Org", 1), n, 3) for n in (1, 2, 3)]
    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=pages,
    ) as mock_get:
        result = await sync_fienta_organizers(mock_db)

    assert (7, "Late Org") in result["added"]
    assert mock_get.await_count == 3
    assert "page=2" in mock_get.await_args_list[1].args[1]
    assert mock_get.await_args_list[1].kwargs.get("params") is None


@pytest.mark.asyncio
async def test_discovery_stops_on_next_url_host_mismatch(mock_db, caplog):
    source = _source({"organizer_ids": [], "organizer_names": {}})
    mock_db.scalar.return_value = source

    first = json_response({
        "events": _events_for(7, "Org", 1),
        "pagination": {
            "page": 1,
            "last_page": 3,
            "next_page_url": "https://evil.example/api?page=2",
        },
    })
    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[first],
    ) as mock_get:
        await sync_fienta_organizers(mock_db)

    assert mock_get.await_count == 1
    assert "SSRF guard" in caplog.text


@pytest.mark.asyncio
async def test_discovery_acquires_limiter_per_page(mock_db):
    source = _source({"organizer_ids": [], "organizer_names": {}})
    mock_db.scalar.return_value = source

    pages = [_page([], n, 3) for n in (1, 2, 3)]
    with (
        patch(
            "app.ingestion.organizer_sync.http_get",
            new_callable=AsyncMock,
            side_effect=pages,
        ),
        patch(
            "app.ingestion.organizer_sync.AsyncRateLimiter.acquire",
            new_callable=AsyncMock,
        ) as acquire,
    ):
        await sync_fienta_organizers(mock_db)

    assert acquire.await_count == 3  # no organizer probes, one per scan page


@pytest.mark.asyncio
async def test_discovery_warns_when_page_budget_exhausted(mock_db, caplog):
    source = _source({"organizer_ids": [], "organizer_names": {}})
    mock_db.scalar.return_value = source

    with (
        patch("app.ingestion.organizer_sync.FIENTA_ORGANIZER_SCAN_MAX_PAGES", 2),
        patch(
            "app.ingestion.organizer_sync.http_get",
            new_callable=AsyncMock,
            side_effect=[_page([], n, 5) for n in (1, 2, 3)],
        ) as mock_get,
    ):
        await sync_fienta_organizers(mock_db)

    assert mock_get.await_count == 2
    assert "page budget" in caplog.text


@pytest.mark.asyncio
async def test_discovery_no_warning_when_all_pages_read(mock_db, caplog):
    source = _source({"organizer_ids": [], "organizer_names": {}})
    mock_db.scalar.return_value = source

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_page([], 1, 2), _page([], 2, 2)],
    ):
        await sync_fienta_organizers(mock_db)

    assert "page budget" not in caplog.text


# ---------------------------------------------------------------------------
# Publisher mirroring (#409/#411) — sources.config stays the ingestion
# filter; publishers is a read mirror of it.
# ---------------------------------------------------------------------------


def _added_publishers(mock_db) -> list[Publisher]:
    return [
        c.args[0]
        for c in mock_db.add.call_args_list
        if isinstance(c.args[0], Publisher)
    ]


@pytest.mark.asyncio
async def test_publisher_mirrored_for_active_organizer(mock_db):
    source = _source({"organizer_ids": [42], "organizer_names": {"42": "Org A"}})
    source.id = 7
    mock_db.scalar.return_value = source

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([{"id": 1}]), _resp([])],
    ):
        await sync_fienta_organizers(mock_db)

    added = _added_publishers(mock_db)
    assert len(added) == 1
    assert added[0].source_id == 7
    assert added[0].external_id == "42"
    assert added[0].name == "Org A"
    assert added[0].status == PUBLISHER_STATUS_ACTIVE


@pytest.mark.asyncio
async def test_publisher_mirrored_as_retired(mock_db):
    """A newly-retired organizer's mirrored Publisher status flips to retired,
    it is never deleted (claims may still reference it)."""
    long_ago = (
        datetime.now(tz=TALLINN_TZ) - timedelta(days=STALE_ORGANIZER_RETIRE_DAYS + 1)
    ).isoformat()
    source = _source({
        "organizer_ids": [42],
        "organizer_names": {"42": "Long Dead Org"},
        "stale_since": {"42": long_ago},
        "stale_organizer_ids": [42],
    })
    source.id = 7
    mock_db.scalar.return_value = source

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([]), _resp([])],
    ):
        await sync_fienta_organizers(mock_db)

    added = _added_publishers(mock_db)
    assert len(added) == 1
    assert added[0].external_id == "42"
    assert added[0].status == PUBLISHER_STATUS_RETIRED


@pytest.mark.asyncio
async def test_existing_publisher_updated_not_duplicated(mock_db):
    """An organizer already mirrored as a Publisher gets its row updated in
    place, not re-inserted."""
    source = _source({"organizer_ids": [42], "organizer_names": {"42": "New Name"}})
    source.id = 7
    mock_db.scalar.return_value = source

    existing_publisher = Publisher(
        source_id=7, external_id="42", name="Old Name", status=PUBLISHER_STATUS_ACTIVE
    )
    execute_result = MagicMock()
    execute_result.scalars.return_value = MagicMock(
        all=MagicMock(return_value=[existing_publisher])
    )
    mock_db.execute.return_value = execute_result

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([{"id": 1}]), _resp([])],
    ):
        await sync_fienta_organizers(mock_db)

    assert _added_publishers(mock_db) == []
    assert existing_publisher.name == "New Name"
    assert existing_publisher.status == PUBLISHER_STATUS_ACTIVE


@pytest.mark.asyncio
async def test_connection_released_before_http_phase(mock_db):
    source = _source({"organizer_ids": [42], "organizer_names": {"42": "Org"}})
    mock_db.scalar.return_value = source
    order: list[str] = []
    mock_db.rollback.side_effect = lambda: order.append("rollback")

    async def fake_get(*_a, **_k):
        order.append("http")
        return _resp([{"id": 1}])

    with patch("app.ingestion.organizer_sync.http_get", side_effect=fake_get):
        await sync_fienta_organizers(mock_db)

    assert order[0] == "rollback"
    assert "http" in order[1:]


@pytest.mark.asyncio
async def test_write_retried_once_on_invalidated_connection(mock_db):
    from sqlalchemy.exc import DBAPIError

    source = _source({"organizer_ids": [42], "organizer_names": {"42": "Org"}})
    mock_db.scalar.return_value = source
    dropped = DBAPIError(
        "UPDATE", {}, Exception("server closed"), connection_invalidated=True
    )
    mock_db.flush.side_effect = [dropped, None]

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([{"id": 1}]), _resp([])],
    ):
        result = await sync_fienta_organizers(mock_db)

    assert result["stale"] == []
    assert mock_db.flush.await_count == 2
    assert "last_sync" in source.config


@pytest.mark.asyncio
async def test_non_connection_db_error_not_retried(mock_db):
    from sqlalchemy.exc import DBAPIError

    source = _source({"organizer_ids": [42], "organizer_names": {"42": "Org"}})
    mock_db.scalar.return_value = source
    mock_db.flush.side_effect = DBAPIError("UPDATE", {}, Exception("constraint"))

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([{"id": 1}]), _resp([])],
    ):
        with pytest.raises(DBAPIError):
            await sync_fienta_organizers(mock_db)

    assert mock_db.flush.await_count == 1


@pytest.mark.asyncio
async def test_write_preserves_concurrent_config_keys(mock_db):
    first = _source({"organizer_ids": [42], "organizer_names": {"42": "Org"}})
    fresh = _source({
        "organizer_ids": [42],
        "organizer_names": {"42": "Org"},
        "admin_note": "keep",
    })
    mock_db.scalar.side_effect = [first, fresh]

    with patch(
        "app.ingestion.organizer_sync.http_get",
        new_callable=AsyncMock,
        side_effect=[_resp([{"id": 1}]), _resp([])],
    ):
        await sync_fienta_organizers(mock_db)

    assert fresh.config["admin_note"] == "keep"
    assert "last_sync" in fresh.config
