"""Checks that several areas' validators share. `field` starts the message, for one
field of an object."""

from collections.abc import Iterable
from typing import Any

from app.runtime_config.entry import RuntimeValueField


def _prefix(field: str) -> str:
    return f"{field} " if field else ""


def check_text(value: Any, field: str = "") -> None:
    """Raise ValueError unless `value` is a text with something in it and no spaces
    around it."""
    prefix = _prefix(field)
    if not isinstance(value, str):
        raise ValueError(f"{prefix}must be text")
    if not value.strip():
        raise ValueError(f"{prefix}must not be empty")
    if value != value.strip():
        raise ValueError(f"{prefix}must not start or end with a space")


def check_fields(value: Any, fields: Iterable[RuntimeValueField]) -> None:
    """Raise ValueError unless `value` is an object with these fields and no other."""
    if not isinstance(value, dict) or value.keys() != {spec.name for spec in fields}:
        raise ValueError("must hold exactly the settings of its form")


def check_whole_number(value: Any, low: int, high: int, field: str = "") -> None:
    # type(), because True is an int too.
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{_prefix(field)}must be a whole number from {low} to {high}")


def check_share(value: Any, field: str = "") -> None:
    """Raise ValueError unless `value` is a number from 0 to 1."""
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError(f"{_prefix(field)}must be a number from 0 to 1")
