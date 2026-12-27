"""Checks that several areas' validators share."""

from typing import Any


def check_text(value: Any, field: str = "") -> None:
    """Raise ValueError unless `value` is a text with something in it and no spaces
    around it. `field` starts the message, for one field of an object."""
    prefix = f"{field} " if field else ""
    if not isinstance(value, str):
        raise ValueError(f"{prefix}must be text")
    if not value.strip():
        raise ValueError(f"{prefix}must not be empty")
    if value != value.strip():
        raise ValueError(f"{prefix}must not start or end with a space")
