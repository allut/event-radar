"""Tests for app.ingestion.jobs: ingest_source, ingest_all_enabled, _run_db_job,
the thin scheduler-job wrappers, and the pure backlog/aggregate helpers."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import DBAPIError

from app.constants.llm import LLM_CLASSIFY_BATCH_SIZE
from app.ingestion import jobs
from app import db as app_db
from tests.conftest import deadlock_error
from tests.conftest import session_factory as _session_factory


def _make_source(slug="fienta", kind="api"):
    src = MagicMock()
    src.slug = slug
    src.kind = kind
    return src


# ---------------------------------------------------------------------------
# ingest_source
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ingest_source_unknown_slug_raises(mock_db, monkeypatch):
    mock_db.scalar.return_value = None
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))

    with pytest.raises(ValueError, match="Unknown source slug"):
        await jobs.ingest_source("nope")


@pytest.mark.asyncio
async def test_a_single_source_run_goes_ahead_while_the_source_is_off(
    mock_db, monkeypatch, override_runtime_value
):
    override_runtime_value("sources.fienta.enabled", False)
    mock_db.scalar.return_value = _make_source(slug="fienta")
    adapter = MagicMock()
    adapter.run = AsyncMock(return_value=MagicMock(raw_count=2, new_count=1))
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(
        jobs, "ADAPTER_REGISTRY", {"fienta": MagicMock(return_value=adapter)}
    )

    result = await jobs.ingest_source("fienta")

    assert result == {"slug": "fienta", "raw_count": 2, "new_count": 1}


@pytest.mark.asyncio
async def test_ingest_source_no_adapter_raises(mock_db, monkeypatch):
    mock_db.scalar.return_value = _make_source(slug="fienta")
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(jobs, "ADAPTER_REGISTRY", {})

    with pytest.raises(ValueError, match="No adapter registered"):
        await jobs.ingest_source("fienta")


@pytest.mark.asyncio
async def test_ingest_source_success(mock_db, monkeypatch):
    source = _make_source(slug="fienta")
    mock_db.scalar.return_value = source

    run = MagicMock(raw_count=12, new_count=3)
    adapter = MagicMock()
    adapter.run = AsyncMock(return_value=run)
    adapter_cls = MagicMock(return_value=adapter)

    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(jobs, "ADAPTER_REGISTRY", {"fienta": adapter_cls})

    result = await jobs.ingest_source("fienta")

    assert result == {"slug": "fienta", "raw_count": 12, "new_count": 3}
    adapter_cls.assert_called_once_with(source)
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ingest_source_error_commits_and_reraises(mock_db, monkeypatch):
    """On adapter failure, the run record must persist: commit (not rollback)."""
    mock_db.scalar.return_value = _make_source(slug="fienta")

    adapter = MagicMock()
    adapter.run = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(
        jobs, "ADAPTER_REGISTRY", {"fienta": MagicMock(return_value=adapter)}
    )

    with pytest.raises(RuntimeError, match="boom"):
        await jobs.ingest_source("fienta")

    mock_db.commit.assert_awaited_once()
    mock_db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_ingest_source_error_commit_fails_falls_back_to_rollback(
    mock_db, monkeypatch
):
    mock_db.scalar.return_value = _make_source(slug="fienta")
    mock_db.commit.side_effect = RuntimeError("commit-failed")

    adapter = MagicMock()
    adapter.run = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(
        jobs, "ADAPTER_REGISTRY", {"fienta": MagicMock(return_value=adapter)}
    )

    with pytest.raises(RuntimeError, match="boom"):
        await jobs.ingest_source("fienta")

    mock_db.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# ingest_all_enabled
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ingest_all_enabled_filters_and_captures(mock_db, monkeypatch):
    known = _make_source(slug="fienta")
    unknown = _make_source(slug="mystery")
    scalars_result = MagicMock()
    scalars_result.all.return_value = [known, unknown]
    mock_db.scalars.return_value = scalars_result

    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(jobs, "ADAPTER_REGISTRY", {"fienta": MagicMock()})

    async def fake_ingest(slug):
        if slug == "fienta":
            return {"slug": slug, "raw_count": 1, "new_count": 0}
        raise ValueError("should not run for unknown")

    monkeypatch.setattr(jobs, "ingest_source", AsyncMock(side_effect=fake_ingest))

    results = await jobs.ingest_all_enabled()

    # unknown slug is filtered out before ingest_source is called
    assert results == [{"slug": "fienta", "raw_count": 1, "new_count": 0}]


@pytest.mark.asyncio
async def test_ingest_all_enabled_records_per_source_error(mock_db, monkeypatch):
    src = _make_source(slug="fienta")
    scalars_result = MagicMock()
    scalars_result.all.return_value = [src]
    mock_db.scalars.return_value = scalars_result

    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(jobs, "ADAPTER_REGISTRY", {"fienta": MagicMock()})
    monkeypatch.setattr(
        jobs, "ingest_source", AsyncMock(side_effect=RuntimeError("kaboom"))
    )

    results = await jobs.ingest_all_enabled()

    assert results == [{"slug": "fienta", "error": "kaboom"}]


@pytest.mark.asyncio
async def test_a_failing_source_logs_an_alertable_event(mock_db, monkeypatch, caplog):
    """The #674 outage (fixed in #675): one source failed every hourly run for
    two days while the job reported ok. The failure must log a tagged event
    the Axiom "Scheduled job failed" monitor matches. The literal is that
    monitor's query value."""
    src = _make_source(slug="piletilevi")
    scalars_result = MagicMock()
    scalars_result.all.return_value = [src]
    mock_db.scalars.return_value = scalars_result
    mock_db.scalar.return_value = src

    adapter = MagicMock()
    adapter.run = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(
        jobs, "ADAPTER_REGISTRY", {"piletilevi": MagicMock(return_value=adapter)}
    )

    with caplog.at_level("ERROR", logger="app.ingestion.jobs"):
        await jobs.ingest_all_enabled()

    tagged = [
        r for r in caplog.records if getattr(r, "event", None) == "ingest_source_failed"
    ]
    assert len(tagged) == 1
    assert tagged[0].source == "piletilevi"


@pytest.mark.asyncio
async def test_ingest_all_enabled_runs_sources_concurrently_within_the_cap(
    mock_db, monkeypatch
):
    import asyncio

    from app.constants.ingestion import INGEST_SOURCE_CONCURRENCY

    slugs = [f"s{i}" for i in range(INGEST_SOURCE_CONCURRENCY + 2)]
    scalars_result = MagicMock()
    scalars_result.all.return_value = [_make_source(slug=s) for s in slugs]
    mock_db.scalars.return_value = scalars_result
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(jobs, "ADAPTER_REGISTRY", {s: MagicMock() for s in slugs})
    monkeypatch.setattr(jobs, "source_enabled", lambda slug: True)
    in_flight = peak = 0

    async def fake_ingest(slug):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0)
        in_flight -= 1
        return {"slug": slug}

    monkeypatch.setattr(jobs, "ingest_source", AsyncMock(side_effect=fake_ingest))

    results = await jobs.ingest_all_enabled()

    assert [r["slug"] for r in results] == slugs
    assert peak == INGEST_SOURCE_CONCURRENCY


def _two_sources(mock_db, monkeypatch) -> None:
    slugs = ["fienta", "kumu"]
    scalars_result = MagicMock()
    scalars_result.all.return_value = [_make_source(slug=s) for s in slugs]
    mock_db.scalars.return_value = scalars_result
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))


@pytest.mark.asyncio
async def test_ingest_all_skips_a_source_switched_off(
    mock_db, monkeypatch, override_runtime_value
):
    override_runtime_value("sources.fienta.enabled", False)
    _two_sources(mock_db, monkeypatch)
    ingest = AsyncMock(return_value={"slug": "kumu"})
    monkeypatch.setattr(jobs, "ingest_source", ingest)

    results = await jobs.ingest_all_enabled()

    ingest.assert_awaited_once_with("kumu")
    assert results == [
        {"slug": "fienta", "skipped": True, "reason": "disabled"},
        {"slug": "kumu"},
    ]


@pytest.mark.asyncio
async def test_a_switch_applies_to_the_sources_a_running_ingest_has_not_reached(
    mock_db, monkeypatch, override_runtime_value
):
    _two_sources(mock_db, monkeypatch)
    monkeypatch.setattr(jobs, "INGEST_SOURCE_CONCURRENCY", 1)

    async def switch_kumu_off(slug: str) -> dict:
        override_runtime_value("sources.kumu.enabled", False)
        return {"slug": slug}

    ingest = AsyncMock(side_effect=switch_kumu_off)
    monkeypatch.setattr(jobs, "ingest_source", ingest)

    await jobs.ingest_all_enabled()

    ingest.assert_awaited_once_with("fienta")


# ---------------------------------------------------------------------------
# _run_db_job
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_db_job_commits_on_success(mock_db, monkeypatch):
    # _run_db_job delegates the actual session handling to the shared
    # run_in_session() (app/db.py), which owns its own
    # AsyncSessionLocal import — patch that one, not jobs'.
    monkeypatch.setattr(app_db, "AsyncSessionLocal", _session_factory(mock_db))
    func = AsyncMock(return_value={"ok": 1})

    result = await jobs._run_db_job("label", func)

    assert result == {"ok": 1}
    func.assert_awaited_once_with(mock_db)
    mock_db.commit.assert_awaited_once()
    mock_db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_db_job_rolls_back_and_reraises(mock_db, monkeypatch):
    monkeypatch.setattr(app_db, "AsyncSessionLocal", _session_factory(mock_db))
    func = AsyncMock(side_effect=RuntimeError("nope"))

    with pytest.raises(RuntimeError, match="nope"):
        await jobs._run_db_job("label", func)

    mock_db.rollback.assert_awaited_once()
    mock_db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# deadlock retry (#723)
# ---------------------------------------------------------------------------

# The interval jobs that write `events` and re-run safely, with the module
# attribute each wrapper imports its body from.
_RETRIED_JOBS = [
    ("dedup_pass", "app.ingestion.jobs.run_dedup_pass_llm"),
    ("classify_pending_job", "app.llm.classifier.classify_pending"),
    ("publish_pending_job", "app.publish.publish_pending"),
    ("geocode_pending_job", "app.ingestion.geocode.geocode_pending"),
    (
        "backfill_publisher_ids_job",
        "app.ingestion.publisher_backfill.backfill_publisher_ids",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("job_name,body", _RETRIED_JOBS)
async def test_job_retries_once_in_a_fresh_session_after_a_deadlock(
    mock_db, monkeypatch, job_name, body
):
    factory = _session_factory(mock_db)
    monkeypatch.setattr(app_db, "AsyncSessionLocal", factory)
    func = AsyncMock(side_effect=[deadlock_error(), {"ok": 1}])
    monkeypatch.setattr(body, func)

    result = await getattr(jobs, job_name)()

    assert result == {"ok": 1}
    assert func.await_count == 2
    assert factory.call_count == 2
    mock_db.rollback.assert_awaited_once()
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_job_raises_when_the_retry_deadlocks_too(mock_db, monkeypatch):
    monkeypatch.setattr(app_db, "AsyncSessionLocal", _session_factory(mock_db))
    func = AsyncMock(side_effect=[deadlock_error(), deadlock_error(), {"ok": 1}])
    monkeypatch.setattr("app.llm.classifier.classify_pending", func)

    with pytest.raises(DBAPIError):
        await jobs.classify_pending_job()

    assert func.await_count == 2


@pytest.mark.asyncio
async def test_job_does_not_retry_other_database_errors(mock_db, monkeypatch):
    monkeypatch.setattr(app_db, "AsyncSessionLocal", _session_factory(mock_db))
    func = AsyncMock(side_effect=DBAPIError("UPDATE events", {}, Exception("boom")))
    monkeypatch.setattr("app.llm.classifier.classify_pending", func)

    with pytest.raises(DBAPIError):
        await jobs.classify_pending_job()

    assert func.await_count == 1


@pytest.mark.asyncio
async def test_refetch_is_not_retried_after_a_deadlock(mock_db, monkeypatch):
    # A full detail-page refetch is too costly to repeat on the spot.
    monkeypatch.setattr(app_db, "AsyncSessionLocal", _session_factory(mock_db))
    func = AsyncMock(side_effect=[deadlock_error(), {"ok": 1}])
    monkeypatch.setattr("app.ingestion.refetch.refetch_event_details", func)

    with pytest.raises(DBAPIError):
        await jobs.refetch_event_details_job()

    assert func.await_count == 1


# ---------------------------------------------------------------------------
# thin scheduler-job wrappers delegate to _run_db_job
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "job_name",
    [
        "dedup_pass",
        "classify_pending_job",
        "publish_pending_job",
        "geocode_pending_job",
        "backfill_publisher_ids_job",
        "refetch_event_details_job",
    ],
)
async def test_job_wrappers_delegate_to_run_db_job(monkeypatch, job_name):
    captured = {}

    async def fake_run_db_job(label, func, **_kwargs):
        captured["label"] = label
        captured["func"] = func
        return {"done": True}

    monkeypatch.setattr(jobs, "_run_db_job", fake_run_db_job)

    result = await getattr(jobs, job_name)()

    assert result == {"done": True}
    assert captured["label"]
    assert callable(captured["func"])


# ---------------------------------------------------------------------------
# pure predicate / aggregate helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "summary,expected",
    [
        ({"deferred_pairs": 0}, False),
        ({"deferred_pairs": 3}, True),
        ({}, False),
    ],
)
def test_dedup_has_backlog(summary, expected):
    assert jobs._dedup_has_backlog(summary) is expected


@pytest.mark.parametrize(
    "summary,expected",
    [
        ({"attempted": LLM_CLASSIFY_BATCH_SIZE, "succeeded": 1}, True),
        ({"attempted": LLM_CLASSIFY_BATCH_SIZE, "succeeded": 0}, False),
        ({"attempted": LLM_CLASSIFY_BATCH_SIZE - 1, "succeeded": 1}, False),
        ({}, False),
    ],
)
def test_classify_has_backlog(summary, expected):
    assert jobs._classify_has_backlog(summary) is expected


def test_aggregate_summaries_skips_non_numeric_and_bool():
    """bools and non-numeric values are excluded; only int/float aggregate."""
    summaries = [
        {"attempted": 10, "flag": True, "label": "x", "updated": 2},
        {"attempted": 5, "flag": False, "label": "y", "updated": 3},
    ]

    result = jobs._aggregate_summaries(summaries)

    assert result["attempted"] == 15
    assert result["updated"] == 5
    assert result["passes"] == 2
    assert "flag" not in result
    assert "label" not in result
