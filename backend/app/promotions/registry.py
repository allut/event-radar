"""Estonian registry code (Äriregistri kood) validation. Pure: no DB, no clock."""

from app.constants.promotions import (
    PROMOTION_REGISTRY_CODE_RE,
    PROMOTION_REGISTRY_FIRST_PASS_WEIGHTS,
    PROMOTION_REGISTRY_MODULUS,
    PROMOTION_REGISTRY_REMAINDER_RETRY,
    PROMOTION_REGISTRY_SECOND_PASS_WEIGHTS,
)


def registry_code_check_digit(first_seven: str) -> int:
    digits = [int(c) for c in first_seven]
    remainder = (
        sum(
            w * d
            for w, d in zip(PROMOTION_REGISTRY_FIRST_PASS_WEIGHTS, digits, strict=True)
        )
        % PROMOTION_REGISTRY_MODULUS
    )
    if remainder == PROMOTION_REGISTRY_REMAINDER_RETRY:
        remainder = (
            sum(
                w * d
                for w, d in zip(
                    PROMOTION_REGISTRY_SECOND_PASS_WEIGHTS, digits, strict=True
                )
            )
            % PROMOTION_REGISTRY_MODULUS
        )
        if remainder == PROMOTION_REGISTRY_REMAINDER_RETRY:
            return 0
    return remainder


def is_valid_registry_checksum(code: str) -> bool:
    """True for 8 digits whose last digit is the correct check digit."""
    if not PROMOTION_REGISTRY_CODE_RE.fullmatch(code):
        return False
    return registry_code_check_digit(code[:7]) == int(code[7])
