"""The PreToolUse hooks in `.claude/hooks/` deny the commands they exist for."""

import json
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2] / ".claude" / "hooks"


def _denied(hook: str, command: str) -> bool:
    result = subprocess.run(
        ["bash", str(HOOKS / hook)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        check=True,
    )
    if not result.stdout:
        return False
    decision = json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"]
    return bool(decision == "deny")


@pytest.mark.parametrize(
    "command",
    [
        "gh issue view 704 --comments",
        "gh issue view 704 -c",
        "git status; gh issue view 704 --comments; git log",
        "cd /repo && gh issue view 704 --comments | head -60",
        "git status\ngh issue view 704 --comments\ngit log",
        "for i in 1 2; do gh issue view $i --comments; done",
        "gh issue view 1 --json body; gh issue view 704 --comments",
        "gh issue view 704 --comments && gh pr list --json number",
    ],
)
def test_gh_issue_comments_without_json_is_denied(command: str) -> None:
    assert _denied("gh-issue-view-json.sh", command)


@pytest.mark.parametrize(
    "command",
    [
        "gh issue view 704 --json title,body,labels,comments",
        "gh issue view 704 --json=comments",
        "gh issue view 704",
        "gh pr view 704 --comments",
        "gh issue view 704; gh pr view 9 --comments",
        'git commit -m "Deny gh issue view 704 --comments"',
    ],
)
def test_other_gh_commands_pass(command: str) -> None:
    assert not _denied("gh-issue-view-json.sh", command)
