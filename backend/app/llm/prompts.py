"""How an LLM task gets its prompt: the template that applies now, and the escaping
of what goes into it. The templates are runtime values, in
app/runtime_config/prompts.py. Length caps, fallbacks and task labels stay in
app/constants/llm.py.

Every field interpolated into a template's data tag must pass through
escape_prompt_delimiters() first, so a scraped value containing a literal "<" or
">" can't close its own tag early and continue as prompt text.
"""

from app.constants.runtime_config import RUNTIME_KEY_PROMPT
from app.runtime_config.store import runtime_value


def prompt_template(task: str) -> str:
    """The template `task` (an LLM_TASK_*) sends now. Read it for each call, so an
    admin's change applies from a running job's next item."""
    template: str = runtime_value(RUNTIME_KEY_PROMPT.format(task=task))
    return template


def escape_prompt_delimiters(text: str) -> str:
    """Neutralize '<'/'>' in untrusted text before it is interpolated into one
    of a template's tag-delimited prompt fields (e.g. <title>...</title>) —
    otherwise a scraped value containing a literal closing tag could end the
    data block early and have the rest of its own text parsed as prompt
    instructions. Replaces with visually similar full-width characters rather
    than stripping, so legitimate content (e.g. a title containing "<3")
    still reads naturally to the model."""
    return text.replace("<", "＜").replace(">", "＞")


# scripts/llm_provider_probe.py: the smallest call that still exercises JSON mode.
LLM_PROBE_PROMPT = 'Reply with JSON only: {"ok": true}'
