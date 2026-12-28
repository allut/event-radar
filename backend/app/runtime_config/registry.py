"""Every runtime value, in the order the admin console lists them. Adding one
means adding an entry to its area's module, with no migration."""

from app.runtime_config.entry import RuntimeValue
from app.runtime_config.llm import LLM_VALUES
from app.runtime_config.operator import OPERATOR_VALUES
from app.runtime_config.prompts import PROMPT_VALUES
from app.runtime_config.ranking import RANKING_VALUES
from app.runtime_config.selectors import SELECTOR_VALUES
from app.runtime_config.sources import SOURCE_VALUES

REGISTERED_VALUES: tuple[RuntimeValue, ...] = (
    *OPERATOR_VALUES,
    *SOURCE_VALUES,
    *RANKING_VALUES,
    *PROMPT_VALUES,
    *LLM_VALUES,
    *SELECTOR_VALUES,
)

RUNTIME_VALUES: dict[str, RuntimeValue] = {
    entry.key: entry for entry in REGISTERED_VALUES
}
