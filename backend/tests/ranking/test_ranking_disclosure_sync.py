"""Sync guard for the public Ranking disclosure page (issue #588).

shared/app-config.json lists the signal tiers the /ranking page names. The repo
default of the score weights must sort into exactly those tiers, so a reweight that
changes the order fails here until the page (and its lastUpdated) is edited. An
admin's override can't change it: its validator checks the same tiers.
"""

from __future__ import annotations

from dataclasses import asdict
from itertools import groupby

import pytest

from app._generated import shared_constants as shared
from app._generated.shared_constants import RUNTIME_KEY_SCORE_WEIGHTS
from app.runtime_config.registry import RUNTIME_VALUES


DEFAULT = RUNTIME_VALUES[RUNTIME_KEY_SCORE_WEIGHTS].parsed_default()

# Every term, not a list of them, so a newly added one fails the tier comparison
# until the page names it.
SIGNED_IN_WEIGHTS = asdict(DEFAULT)

# Signed-out reads drop feedback and score affinity as a neutral constant, so
# affinity never differentiates results and is not a named signal.
SIGNED_OUT_WEIGHTS = asdict(DEFAULT.signed_out)


def _tiers(weights: dict[str, float]) -> list[frozenset[str]]:
    """Signals grouped by equal weight, heaviest tier first."""
    ordered = sorted(weights.items(), key=lambda kv: kv[1], reverse=True)
    return [
        frozenset(name for name, _ in grp)
        for _, grp in groupby(ordered, key=lambda kv: kv[1])
    ]


def _declared(tiers: tuple[tuple[str, ...], ...]) -> list[frozenset[str]]:
    return [frozenset(tier) for tier in tiers]


def test_signed_in_weights_match_declared_tiers() -> None:
    assert _tiers(SIGNED_IN_WEIGHTS) == _declared(shared.RANKING_TIERS_SIGNED_IN)


def test_signed_out_weights_match_declared_tiers() -> None:
    assert _tiers(SIGNED_OUT_WEIGHTS) == _declared(shared.RANKING_TIERS_SIGNED_OUT)


def test_signed_out_weights_share_out_the_feedback_weight() -> None:
    assert SIGNED_OUT_WEIGHTS == pytest.approx({
        "recency": 0.25,
        "quality": 0.125,
        "locality": 0.0625,
    })
