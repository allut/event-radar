"""What a registry entry declares about one runtime value."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import Any


@dataclass(frozen=True)
class RuntimeValueField:
    """One field of a value that is an object, as the admin console's form shows it,
    or one item that a list may hold. `choices` are the only texts a field takes;
    empty when it takes any."""

    name: str
    label: str
    required: bool
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class RuntimeValue:
    """`validate` raises ValueError on a JSON value the app can't use, with a
    message that never quotes the value: it may be private. `parse` turns a
    valid JSON value into what callers read, which must be immutable: they share
    it. `default` is in JSON form, and stays None for a private value. `fields`
    describes an object, in form order, or what a list may hold."""

    key: str
    area: str
    label: str
    kind: str
    type: str
    validate: Callable[[Any], None]
    parse: Callable[[Any], Any]
    default: Any = None
    fields: tuple[RuntimeValueField, ...] = ()

    @property
    def default_hash(self) -> str | None:
        """Identifies the repo default an override is written against; None for
        a private value, which has no default to go stale."""
        if self.default is None:
            return None
        canonical = json.dumps(self.default, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()

    def checked(self, value: Any) -> Any:
        """The parsed value, or the validator's ValueError."""
        self.validate(value)
        return self.parse(value)

    @cached_property
    def _parsed_default(self) -> Any:
        return None if self.default is None else self.parse(self.default)

    def parsed_default(self) -> Any:
        """Parsed once: ranking reads it for every event it scores."""
        return self._parsed_default
