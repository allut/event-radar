"""How events are ranked: the score weights, the recency decay, the Daily 5 category
caps and the For-you threshold. Every other ranking constant stays in
app/constants/ranking.py."""

from dataclasses import asdict, dataclass
from functools import cached_property
from itertools import pairwise
from math import isclose
from typing import Any

from app._generated.shared_constants import (
    RANKING_TIERS_SIGNED_IN,
    RANKING_WEIGHT_SUM_TOLERANCE,
    RUNTIME_KEY_DAILY5_CATEGORY_CAPS,
    RUNTIME_KEY_FORYOU_MIN_AFFINITY,
    RUNTIME_KEY_RECENCY_DECAY_DAYS,
    RUNTIME_KEY_SCORE_WEIGHTS,
    RUNTIME_TYPE_CATEGORY_CAPS,
    RUNTIME_TYPE_NUMBER,
    RUNTIME_TYPE_SCORE_WEIGHTS,
)
from app.constants.ranking import (
    DAILY_5_COUNT,
    RECENCY_DECAY_DAYS_MAX,
    RECENCY_DECAY_DAYS_MIN,
)
from app.constants.runtime_config import RUNTIME_AREA_RANKING, RUNTIME_KIND_TUNABLE
from app.runtime_config.checks import check_fields, check_share, check_whole_number
from app.runtime_config.entry import RuntimeValue, RuntimeValueField


@dataclass(frozen=True)
class SignedOutWeights:
    """The weights of the terms that order results for a signed-out reader."""

    recency: float
    quality: float
    locality: float


@dataclass(frozen=True)
class ScoreWeights:
    """What each term of an event's score counts for. They add up to 1."""

    affinity: float
    recency: float
    feedback: float
    quality: float
    locality: float

    @cached_property
    def signed_out(self) -> SignedOutWeights:
        """A signed-out reader has no feedback, so its weight goes to the terms that
        still tell events apart, each scaled alike: their relative influence stays.
        Affinity is the same constant for every event, and keeps its weight."""
        kept = 1 - self.feedback
        return SignedOutWeights(
            recency=self.recency / kept,
            quality=self.quality / kept,
            locality=self.locality / kept,
        )


@dataclass(frozen=True)
class CategoryCaps:
    """How many of a Daily 5 may share a category: in the first pick, and while
    filling up to five. A last uncapped pass still reaches five when events are scarce."""

    max_per_category: int
    backfill_max_per_category: int


_WEIGHT_FIELDS = (
    RuntimeValueField("affinity", "Persona affinity", required=True),
    RuntimeValueField("recency", "Recency", required=True),
    RuntimeValueField("feedback", "Feedback", required=True),
    RuntimeValueField("quality", "Quality", required=True),
    RuntimeValueField("locality", "Locality", required=True),
)
_WEIGHT_LABELS = {spec.name: spec.label for spec in _WEIGHT_FIELDS}

_MAX = RuntimeValueField("max_per_category", "Max per category", required=True)
_BACKFILL_MAX = RuntimeValueField(
    "backfill_max_per_category", "Backfill max per category", required=True
)
_CAP_FIELDS = (_MAX, _BACKFILL_MAX)


def _disclosed_order() -> str:
    """The signals as the public /ranking page orders them, in words."""
    tiers = [
        " and ".join(_WEIGHT_LABELS[name] for name in tier)
        + (" equally" if len(tier) > 1 else "")
        for tier in RANKING_TIERS_SIGNED_IN
    ]
    return ", then ".join(tiers)


def _keeps_disclosed_order(weights: dict[str, float]) -> bool:
    """Whether the weights sort into the tiers the /ranking page declares: the same
    within a tier, and less in each next one. The signed-out weights then do too,
    because they scale alike."""
    tiers = [{weights[name] for name in tier} for tier in RANKING_TIERS_SIGNED_IN]
    return all(len(tier) == 1 for tier in tiers) and all(
        min(heavier) > max(lighter) for heavier, lighter in pairwise(tiers)
    )


def _check_weights(value: Any) -> None:
    check_fields(value, _WEIGHT_FIELDS)
    for name, label in _WEIGHT_LABELS.items():
        check_share(value[name], label)
    # The signed-out weights divide by what feedback leaves.
    if value["feedback"] >= 1:
        raise ValueError(f"{_WEIGHT_LABELS['feedback']} must be less than 1")
    if not isclose(sum(value.values()), 1, abs_tol=RANKING_WEIGHT_SUM_TOLERANCE):
        raise ValueError("must add up to 1")
    # The /ranking page says that each signal counts for something.
    for name, label in _WEIGHT_LABELS.items():
        if value[name] == 0:
            raise ValueError(f"{label} must be more than 0")
    if not _keeps_disclosed_order(value):
        raise ValueError(
            f"must keep the order the public ranking page gives: {_disclosed_order()}"
        )


def _check_decay(value: Any) -> None:
    check_whole_number(value, RECENCY_DECAY_DAYS_MIN, RECENCY_DECAY_DAYS_MAX)


def _check_caps(value: Any) -> None:
    check_fields(value, _CAP_FIELDS)
    for spec in _CAP_FIELDS:
        check_whole_number(value[spec.name], 1, DAILY_5_COUNT, spec.label)
    if value[_BACKFILL_MAX.name] < value[_MAX.name]:
        raise ValueError(f"{_BACKFILL_MAX.label} must be at least {_MAX.label}")


RANKING_VALUES = (
    RuntimeValue(
        key=RUNTIME_KEY_SCORE_WEIGHTS,
        area=RUNTIME_AREA_RANKING,
        label="Score weights",
        kind=RUNTIME_KIND_TUNABLE,
        type=RUNTIME_TYPE_SCORE_WEIGHTS,
        validate=_check_weights,
        parse=lambda value: ScoreWeights(**value),
        default=asdict(
            ScoreWeights(
                affinity=0.45, recency=0.20, feedback=0.20, quality=0.10, locality=0.05
            )
        ),
        fields=_WEIGHT_FIELDS,
    ),
    RuntimeValue(
        key=RUNTIME_KEY_RECENCY_DECAY_DAYS,
        area=RUNTIME_AREA_RANKING,
        label="Recency decay",
        kind=RUNTIME_KIND_TUNABLE,
        type=RUNTIME_TYPE_NUMBER,
        validate=_check_decay,
        parse=int,
        default=21,
    ),
    RuntimeValue(
        key=RUNTIME_KEY_DAILY5_CATEGORY_CAPS,
        area=RUNTIME_AREA_RANKING,
        label="Daily 5 category caps",
        kind=RUNTIME_KIND_TUNABLE,
        type=RUNTIME_TYPE_CATEGORY_CAPS,
        validate=_check_caps,
        parse=lambda value: CategoryCaps(**value),
        default=asdict(CategoryCaps(max_per_category=2, backfill_max_per_category=3)),
        fields=_CAP_FIELDS,
    ),
    RuntimeValue(
        # Below the neutral 0.5, so an event with no strong signal either way still
        # shows in For you and only a poor match is hidden.
        key=RUNTIME_KEY_FORYOU_MIN_AFFINITY,
        area=RUNTIME_AREA_RANKING,
        label="For-you threshold",
        kind=RUNTIME_KIND_TUNABLE,
        type=RUNTIME_TYPE_NUMBER,
        validate=check_share,
        parse=float,
        default=0.4,
    ),
)
