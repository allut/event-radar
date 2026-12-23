"""Runtime config: value kinds and the keys callers read. The RUNTIME_STATE_* values,
what a stored row does to the value that applies, are cross-stack: shared/app-config.json."""

# A tunable has a repo default; a private value has none and reads None until supplied.
RUNTIME_KIND_TUNABLE = "tunable"
RUNTIME_KIND_PRIVATE = "private"

# How the admin console renders and edits a value.
RUNTIME_TYPE_TEXT = "text"

RUNTIME_AREA_OPERATOR = "operator"
RUNTIME_KEY_OPERATOR_NAME = "operator.name"
RUNTIME_KEY_OPERATOR_REGISTRY_CODE = "operator.registry_code"
RUNTIME_KEY_OPERATOR_SEAT = "operator.seat"
RUNTIME_KEY_OPERATOR_VAT_NUMBER = "operator.vat_number"

OPERATOR_VAT_NUMBER_PATTERN = r"EE[0-9]{9}"
