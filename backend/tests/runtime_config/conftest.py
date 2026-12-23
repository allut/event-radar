"""A tunable to test with: the registry ships only private values so far."""

from typing import Any

import pytest

from app.constants.runtime_config import RUNTIME_KIND_TUNABLE
from app.runtime_config.entry import RuntimeValue
from app.runtime_config.registry import RUNTIME_VALUES

LIMIT_KEY = "testing.limit"


def _check_limit(value: Any) -> None:
    if not isinstance(value, int) or value < 1:
        raise ValueError("must be a whole number above 0")


@pytest.fixture
def limit_value(monkeypatch) -> RuntimeValue:
    """Registers `testing.limit`: an int above 0, repo default 5."""
    entry = RuntimeValue(
        key=LIMIT_KEY,
        area="testing",
        label="Limit",
        kind=RUNTIME_KIND_TUNABLE,
        type="number",
        validate=_check_limit,
        parse=int,
        default=5,
    )
    monkeypatch.setitem(RUNTIME_VALUES, LIMIT_KEY, entry)
    return entry
