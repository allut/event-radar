"""The LLM provider chain, and each provider's model and limits. How to reach a
provider stays in app/constants/llm.py."""

from dataclasses import asdict, dataclass
from typing import Any

from app._generated.shared_constants import (
    RUNTIME_TYPE_LLM_PROVIDER,
    RUNTIME_TYPE_PROVIDER_CHAIN,
)
from app.constants.llm import (
    LLM_MAX_TOKENS_CEILING,
    LLM_MODEL_MAX_CHARS,
    LLM_PROVIDER_CLOUDFLARE,
    LLM_PROVIDER_GROQ,
    LLM_PROVIDERS,
    LLM_REASONING_EFFORTS,
)
from app.constants.runtime_config import (
    RUNTIME_AREA_LLM,
    RUNTIME_KEY_LLM_PROVIDER,
    RUNTIME_KEY_PROVIDER_CHAIN,
    RUNTIME_KIND_TUNABLE,
)
from app.runtime_config.checks import check_text
from app.runtime_config.entry import RuntimeValue, RuntimeValueField


@dataclass(frozen=True)
class ProviderSettings:
    """What a call to one LLM provider asks for."""

    model: str
    max_tokens: int
    # None leaves it out of the payload, for a model that refuses it.
    reasoning_effort: str | None


_MODEL = RuntimeValueField("model", "Model", required=True)
_MAX_TOKENS = RuntimeValueField("max_tokens", "Max tokens", required=True)
_REASONING_EFFORT = RuntimeValueField(
    "reasoning_effort",
    "Reasoning effort",
    required=False,
    choices=LLM_REASONING_EFFORTS,
)
_SETTINGS_FIELDS = (_MODEL, _MAX_TOKENS, _REASONING_EFFORT)

# gpt-oss-120b is a reasoning model: its reasoning tokens precede the answer and count
# against max_tokens, so it gets low effort and room for both. Prod classify p95 was
# 508 and max 598 at an earlier 600 cap (llm_calls_stats.py, #636), so long answers
# were truncating.
_DEFAULT_SETTINGS = {
    LLM_PROVIDER_GROQ: ProviderSettings(
        model="openai/gpt-oss-120b", max_tokens=900, reasoning_effort="low"
    ),
    LLM_PROVIDER_CLOUDFLARE: ProviderSettings(
        model="@cf/openai/gpt-oss-120b", max_tokens=900, reasoning_effort="low"
    ),
}


def _check_chain(value: Any) -> None:
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise ValueError("must be a list of providers")
    if not value:
        raise ValueError("must list at least one provider")
    if not LLM_PROVIDERS.keys() >= set(value):
        raise ValueError("lists a provider Event Radar doesn’t define")
    if len(set(value)) != len(value):
        raise ValueError("must list each provider once")


def _check_model(value: Any) -> None:
    check_text(value, _MODEL.label)
    if len(value) > LLM_MODEL_MAX_CHARS:
        raise ValueError(
            f"{_MODEL.label} must be at most {LLM_MODEL_MAX_CHARS} characters"
        )


def _check_settings(value: Any) -> None:
    names = {spec.name for spec in _SETTINGS_FIELDS}
    if not isinstance(value, dict) or value.keys() != names:
        raise ValueError("must hold exactly the settings of its form")
    _check_model(value[_MODEL.name])
    max_tokens = value[_MAX_TOKENS.name]
    # type(), because True is an int too.
    if type(max_tokens) is not int or not 1 <= max_tokens <= LLM_MAX_TOKENS_CEILING:
        raise ValueError(
            f"{_MAX_TOKENS.label} must be a whole number from 1 to {LLM_MAX_TOKENS_CEILING}"
        )
    effort = value[_REASONING_EFFORT.name]
    if effort is not None and effort not in LLM_REASONING_EFFORTS:
        raise ValueError(
            f"{_REASONING_EFFORT.label} must be {', '.join(LLM_REASONING_EFFORTS)} or left out"
        )


def _settings_value(name: str, default: ProviderSettings) -> RuntimeValue:
    return RuntimeValue(
        key=RUNTIME_KEY_LLM_PROVIDER.format(name=name),
        area=RUNTIME_AREA_LLM,
        label=LLM_PROVIDERS[name]["label"],
        kind=RUNTIME_KIND_TUNABLE,
        type=RUNTIME_TYPE_LLM_PROVIDER,
        validate=_check_settings,
        parse=lambda value: ProviderSettings(**value),
        default=asdict(default),
        fields=_SETTINGS_FIELDS,
    )


LLM_VALUES = (
    RuntimeValue(
        key=RUNTIME_KEY_PROVIDER_CHAIN,
        area=RUNTIME_AREA_LLM,
        label="Provider chain",
        kind=RUNTIME_KIND_TUNABLE,
        type=RUNTIME_TYPE_PROVIDER_CHAIN,
        validate=_check_chain,
        parse=tuple,
        default=list(LLM_PROVIDERS),
        # A provider left out is off, so none is required.
        fields=tuple(
            RuntimeValueField(name, provider["label"], required=False)
            for name, provider in LLM_PROVIDERS.items()
        ),
    ),
    *(_settings_value(name, _DEFAULT_SETTINGS[name]) for name in LLM_PROVIDERS),
)
