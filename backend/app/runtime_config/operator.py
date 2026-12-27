"""Operator details: who runs Event Radar. Private, so never in the repo."""

import re
from collections.abc import Callable
from typing import Any

from app.constants.promotions import PROMOTION_REGISTRY_CODE_RE
from app._generated.shared_constants import (
    OPERATOR_VAT_NUMBER_PATTERN,
    RUNTIME_KEY_OPERATOR_NAME,
    RUNTIME_KEY_OPERATOR_REGISTRY_CODE,
    RUNTIME_KEY_OPERATOR_SEAT,
    RUNTIME_KEY_OPERATOR_VAT_NUMBER,
    RUNTIME_KIND_PRIVATE,
)
from app.constants.runtime_config import (
    RUNTIME_AREA_OPERATOR,
    RUNTIME_TYPE_TEXT,
)
from app.runtime_config.entry import RuntimeValue

_VAT_NUMBER_RE = re.compile(OPERATOR_VAT_NUMBER_PATTERN)


def _check_text(value: Any) -> None:
    if not isinstance(value, str):
        raise ValueError("must be text")
    if not value.strip():
        raise ValueError("must not be empty")
    if value != value.strip():
        raise ValueError("must not start or end with a space")


def _check_registry_code(value: Any) -> None:
    _check_text(value)
    if not PROMOTION_REGISTRY_CODE_RE.fullmatch(value):
        raise ValueError("must be 8 digits")


def _check_vat_number(value: Any) -> None:
    _check_text(value)
    if not _VAT_NUMBER_RE.fullmatch(value):
        raise ValueError("must be EE followed by 9 digits")


def _operator_detail(
    key: str, label: str, validate: Callable[[Any], None]
) -> RuntimeValue:
    return RuntimeValue(
        key=key,
        area=RUNTIME_AREA_OPERATOR,
        label=label,
        kind=RUNTIME_KIND_PRIVATE,
        type=RUNTIME_TYPE_TEXT,
        validate=validate,
        parse=str,
    )


OPERATOR_VALUES = (
    # The full registered name, legal form included.
    _operator_detail(RUNTIME_KEY_OPERATOR_NAME, "Registered name", _check_text),
    _operator_detail(
        RUNTIME_KEY_OPERATOR_REGISTRY_CODE, "Registry code", _check_registry_code
    ),
    _operator_detail(RUNTIME_KEY_OPERATOR_SEAT, "Seat", _check_text),
    _operator_detail(RUNTIME_KEY_OPERATOR_VAT_NUMBER, "VAT number", _check_vat_number),
)
