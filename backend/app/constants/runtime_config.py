"""Runtime config: tunable kind, the text type, the write lock and API messages. The
operator and ranking keys, the RUNTIME_STATE_* values, the private kind and every
other type are cross-stack: shared/app-config.json."""

# A tunable has a repo default; a private value has none and reads None until supplied.
RUNTIME_KIND_TUNABLE = "tunable"

# How the admin console renders and edits a value.
RUNTIME_TYPE_TEXT = "text"

RUNTIME_AREA_OPERATOR = "operator"
RUNTIME_AREA_SOURCES = "sources"
RUNTIME_AREA_RANKING = "ranking"
RUNTIME_AREA_PROMPTS = "prompts"
RUNTIME_AREA_LLM = "llm"
RUNTIME_AREA_SELECTORS = "selectors"

# An adapter-backed source's on/off switch.
RUNTIME_KEY_SOURCE_ENABLED = "sources.{slug}.enabled"
# An LLM task's prompt template.
RUNTIME_KEY_PROMPT = "prompts.{task}"
# The LLM providers a prompt is tried against, in order.
RUNTIME_KEY_PROVIDER_CHAIN = "llm.provider_order"
# One LLM provider's model and limits, as one object.
RUNTIME_KEY_LLM_PROVIDER = "llm.provider.{name}"
# An adapter-backed source's scrape selectors, as one object.
RUNTIME_KEY_SELECTORS = "selectors.{slug}"

# One transaction-scoped Postgres advisory lock serializes every write.
RUNTIME_CONFIG_LOCK_KEY = 6_000_695

ERROR_RUNTIME_VALUE_UNKNOWN = "Event Radar doesn’t define this value."
ERROR_RUNTIME_VALUE_NO_OVERRIDE = "There is no stored value to remove."
ERROR_RUNTIME_VALUE_CHANGED = "{label} changed while you were editing."
# `reason` is the validator's own message, such as "must be 8 digits".
ERROR_RUNTIME_VALUE_INVALID = "{label} {reason}"
# Shown with the chain, and never blocks a save.
WARNING_PROVIDER_CHAIN_NO_KEY = (
    "No listed provider has an API key set up in this environment, "
    "so only cached answers are left."
)
ERROR_RUNTIME_VALUE_WRITE_FAILED = "The change wasn’t saved; see server logs."
ERROR_RUNTIME_VALUE_NO_DRY_RUN = "{label} can’t be tried before saving."
