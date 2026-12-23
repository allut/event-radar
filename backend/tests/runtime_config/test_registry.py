"""Rules every registered runtime value keeps, whatever its area."""

import re
from collections import Counter

import pytest

from app.runtime_config.entry import RuntimeValue
from app.runtime_config.registry import REGISTERED_VALUES

_KEY_RE = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)+")


@pytest.mark.parametrize("entry", REGISTERED_VALUES, ids=lambda e: e.key)
def test_registered_value_is_well_formed(entry: RuntimeValue):
    assert _KEY_RE.fullmatch(entry.key)
    assert entry.key.startswith(f"{entry.area}.")
    assert entry.label
    if entry.kind == "private":
        assert entry.default is None
    else:
        assert entry.default is not None
        entry.checked(entry.default)  # raises when the save path would reject it


def test_keys_are_unique():
    counts = Counter(entry.key for entry in REGISTERED_VALUES)
    assert [key for key, n in counts.items() if n > 1] == []
