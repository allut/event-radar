"""Drift guard: the events.updated_at trigger's frozen column list (migration
0050) must cover every events column except the sync-bookkeeping ones.

If this fails after adding an events column, add a migration that re-issues
trg_events_set_updated_at with the new column and update the list there.
"""

from __future__ import annotations

from app.models.events import Event
from tests.conftest import load_migration

MIGRATION = "0050_events_trigger_row_compare.py"
UNTRACKED = {
    "updated_at",
    "detail_refetched_at",
    "detail_refetch_count",
    "geocode_attempted_at",
    "venue_extract_attempted_at",
    "source_gone_since",
    # Trigger-derived from title_orig/venue columns (migration 0052); only
    # changes when a tracked column does.
    "series_key",
    # Promotion bookkeeping (migration 0060): starting or ending a Promotion
    # never moves the event's change marker.
    "promotion_restriction",
}


def test_trigger_columns_match_event_model() -> None:
    model_cols = {c.name for c in Event.__table__.columns} - UNTRACKED
    assert set(load_migration(MIGRATION).TRACKED_COLUMNS) == model_cols


def test_row_expression_lists_every_column_once() -> None:
    module = load_migration(MIGRATION)
    expr = module._row("NEW")
    assert expr.count("NEW.") == len(module.TRACKED_COLUMNS)
