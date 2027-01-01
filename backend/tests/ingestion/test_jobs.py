"""Tests for app.ingestion.jobs: ingest_source, ingest_all_enabled, _run_db_job,
the thin scheduler-job wrappers, and the pure backlog/aggregate helpers."""

import logging
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.constants.core import TALLINN_TZ
from app.constants.llm import LLM_CLASSIFY_BATCH_SIZE
from app.ingestion import jobs
from app.ingestion.adapter import NormalizedEvent, SourceAdapter
from app.models.ingestion import IngestionRun, Source
from app import db as app_db
from tests.conftest import Factory, deadlock_error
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
async def test_ingest_all_enabled_names_an_exception_with_no_message(
    mock_db, monkeypatch
):
    mock_db.scalars.return_value = MagicMock(
        all=MagicMock(return_value=[_make_source(slug="fienta")])
    )
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(mock_db))
    monkeypatch.setattr(jobs, "ADAPTER_REGISTRY", {"fienta": MagicMock()})
    monkeypatch.setattr(
        jobs, "ingest_source", AsyncMock(side_effect=httpx.ConnectTimeout(""))
    )

    results = await jobs.ingest_all_enabled()

    assert results == [{"slug": "fienta", "error": "ConnectTimeout"}]


# ---------------------------------------------------------------------------
# when a failing source alerts (#746), on real run rows
# ---------------------------------------------------------------------------

# The literals are values that the Axiom "Scheduled job failed" monitor and log
# triage query. The monitor emails once per ALERT line.
ALERT = "ingest_source_failed"
QUIET = "ingest_run_failed"


class _StubAdapter(SourceAdapter):
    """A source whose next run raises `failure`, or finds nothing when it is None."""

    failure: Exception | None = None

    async def fetch_raw(self, known_ids: set[str]) -> list[dict[str, Any]]:
        if self.failure is not None:
            raise self.failure
        return []

    def normalize(self, raw: dict[str, Any]) -> NormalizedEvent | None:
        return None


class _Runs:
    """Runs sources through `ingest_source()` and reads back the lines it tagged."""

    def __init__(self, make: Factory, caplog: pytest.LogCaptureFixture) -> None:
        self._make = make
        self._db = make.db
        self._caplog = caplog

    async def source(self) -> Source:
        source = await self._make.source()
        # Committed, as in production: a rollback then expires it.
        await self._db.commit()
        jobs.ADAPTER_REGISTRY[source.slug] = _StubAdapter
        return source

    async def fail(self, source: Source) -> logging.LogRecord:
        """One failed run of `source`: the tagged line it logged."""
        _StubAdapter.failure = RuntimeError("boom")
        self._caplog.clear()
        slug = source.slug
        with pytest.raises((RuntimeError, IntegrityError)) as raised:
            await jobs.ingest_source(slug)
        [line] = [
            r for r in self._caplog.records if getattr(r, "event", None) is not None
        ]
        assert line.levelname == "ERROR"
        assert line.source == slug  # type: ignore[attr-defined]
        assert line.exc_info and line.exc_info[1] is raised.value
        return line

    async def events(self, source: Source, count: int) -> list[str]:
        """The `event` tags of `count` failed runs in a row."""
        return [(await self.fail(source)).event for _ in range(count)]  # type: ignore[attr-defined]

    async def succeed(self, source: Source) -> None:
        _StubAdapter.failure = None
        await jobs.ingest_source(source.slug)


@pytest.fixture
def runs(db, make, monkeypatch, caplog) -> _Runs:
    monkeypatch.setattr(jobs, "AsyncSessionLocal", _session_factory(db))
    monkeypatch.setattr(jobs, "ADAPTER_REGISTRY", {})
    monkeypatch.setattr(_StubAdapter, "failure", None)
    caplog.set_level("ERROR", logger="app.ingestion.jobs")
    return _Runs(make, caplog)


@pytest.mark.asyncio
async def test_a_source_alerts_on_its_third_failure_in_a_row_then_every_24th(
    runs,
):
    """#674: a source failed every hourly run for two days while the job reported
    ok, so an outage must alert. #746: it must not email every hour."""
    events = await runs.events(await runs.source(), 51)

    assert [n for n, event in enumerate(events, 1) if event == ALERT] == [3, 27, 51]
    assert set(events) == {ALERT, QUIET}


@pytest.mark.asyncio
async def test_the_alert_says_how_many_runs_in_a_row_failed(runs):
    source = await runs.source()
    await runs.events(source, 2)

    line = await runs.fail(source)

    assert "runs failed in a row: 3" in line.getMessage()


@pytest.mark.asyncio
async def test_a_success_resets_the_streak(runs):
    source = await runs.source()
    await runs.events(source, 2)
    await runs.succeed(source)

    assert await runs.events(source, 3) == [QUIET, QUIET, ALERT]


@pytest.mark.asyncio
async def test_each_source_has_its_own_streak(runs):
    broken, other = await runs.source(), await runs.source()
    await runs.events(broken, 2)
    await runs.succeed(other)

    assert await runs.events(other, 1) == [QUIET]
    assert await runs.events(broken, 1) == [ALERT]


@pytest.mark.asyncio
async def test_a_run_stored_with_an_empty_error_counts(runs, db):
    """Up to 0.1.43 an exception with no message was stored as ''."""
    source = await runs.source()
    started_at = datetime.now(tz=TALLINN_TZ) - timedelta(hours=1)
    db.add_all(
        IngestionRun(source_id=source.id, started_at=started_at, error="")
        for _ in range(2)
    )
    await db.flush()

    assert await runs.events(source, 1) == [ALERT]


@pytest.mark.asyncio
async def test_a_failure_that_cannot_be_counted_alerts(runs, db, monkeypatch):
    source = await runs.source()
    real_execute = db.execute

    async def execute(statement, *args, **kwargs):
        if "ingestion_runs" in str(statement):
            raise RuntimeError("count failed")
        return await real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", execute)

    assert await runs.events(source, 1) == [ALERT]


@pytest.mark.asyncio
async def test_a_failure_whose_row_cannot_be_committed_alerts(runs, db, monkeypatch):
    source = await runs.source()
    # run() commits once before it fetches; the second commit stores the failed run.
    monkeypatch.setattr(
        db, "commit", AsyncMock(side_effect=[None, RuntimeError("commit failed")])
    )

    assert await runs.events(source, 1) == [ALERT]


@pytest.mark.asyncio
async def test_a_failed_write_alerts(runs, monkeypatch):
    """A failed flush expires the Source row, so reading it again would raise in
    place of the alert."""

    async def failed_write(db, source_id):
        db.add(IngestionRun(source_id=-1))
        await db.flush()

    source = await runs.source()
    monkeypatch.setattr("app.ingestion.adapter.ingest_skip_ids", failed_write)

    assert await runs.events(source, 1) == [ALERT]


@pytest.mark.asyncio
async def test_a_failure_that_stored_no_row_alerts(runs, monkeypatch):
    """run() can fail on its first queries, before there is a row to store. Counting
    the rows alone would repeat the last count forever and never alert."""
    source = await runs.source()
    await runs.events(source, 1)
    monkeypatch.setattr(
        "app.ingestion.adapter.ingest_skip_ids",
        AsyncMock(side_effect=RuntimeError("query failed")),
    )

    assert await runs.events(source, 1) == [ALERT]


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
async def test_ingest_all_keeps_other_sources_when_a_switch_read_fails(
    mock_db, monkeypatch
):
    _two_sources(mock_db, monkeypatch)
    monkeypatch.setattr(
        jobs, "ADAPTER_REGISTRY", {"fienta": MagicMock(), "kumu": MagicMock()}
    )
    monkeypatch.setattr(
        jobs, "source_enabled", MagicMock(side_effect=[RuntimeError("boom"), True])
    )
    monkeypatch.setattr(
        jobs, "ingest_source", AsyncMock(return_value={"slug": "kumu", "new": 1})
    )

    assert await jobs.ingest_all_enabled() == [
        {"slug": "fienta", "error": "boom"},
        {"slug": "kumu", "new": 1},
    ]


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
