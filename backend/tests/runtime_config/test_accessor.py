"""`runtime_value()` and the `override_runtime_value` fixture, with no database."""

import pytest

from app.runtime_config.registry import RUNTIME_VALUES
from app.runtime_config.store import runtime_value
from tests.runtime_config.conftest import LIMIT_KEY


def test_unloaded_cache_reads_defaults_and_never_raises(limit_value):
    for key, entry in RUNTIME_VALUES.items():
        if entry.kind == "private":
            assert runtime_value(key) is None
    assert runtime_value(LIMIT_KEY) == 5


def test_override_fixture_changes_the_value(override_runtime_value, limit_value):
    override_runtime_value(LIMIT_KEY, 7)
    override_runtime_value("operator.name", "Näide OÜ")
    assert runtime_value(LIMIT_KEY) == 7
    assert runtime_value("operator.name") == "Näide OÜ"


def test_override_fixture_rejects_what_the_validator_rejects(
    override_runtime_value, limit_value
):
    with pytest.raises(ValueError):
        override_runtime_value(LIMIT_KEY, 0)
    with pytest.raises(ValueError):
        override_runtime_value("operator.name", "")
    assert runtime_value(LIMIT_KEY) == 5
