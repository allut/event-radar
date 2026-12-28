"""The PreToolUse hooks in `.claude/hooks/` deny the commands they exist for."""

import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SETTINGS = REPO / ".claude" / "settings.json"


def _configured_command(hook: str) -> str:
    """The command Claude Code runs for the hook. Running the script any other way
    would hide a command that fails, such as one that needs the executable bit."""
    groups = json.loads(SETTINGS.read_text())["hooks"]["PreToolUse"]
    commands = [h["command"] for group in groups for h in group["hooks"]]
    [command] = [c for c in commands if hook in c]
    return str(command)


def _denied(hook: str, command: str) -> bool:
    result = subprocess.run(
        ["sh", "-c", _configured_command(hook)],
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(REPO)},
        input=json.dumps({
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": str(REPO),
        }),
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


@pytest.mark.parametrize(
    "command",
    [
        "grep -r needle",
        "grep -rn needle backend",
        "grep -n needle README.md backend/tests -r",
        "git status; grep -R needle frontend/src | head",
        "grep -r needle backend/*.py",
        "grep -rn needle backend/app/constants/http.py backend/app/rout*",
    ],
)
def test_recursive_grep_over_a_repo_folder_is_denied(command: str) -> None:
    assert _denied("grep-recursive-git-grep.sh", command)


@pytest.mark.parametrize(
    "command",
    [
        "grep -n needle README.md",
        "grep -n needle -r README.md scripts/check.sh",
        "grep -rn needle /tmp",
        "grep -rn needle backend/app/constants/ops.py backend/app/constants/http*.py",
        "git grep -n needle -- backend",
    ],
)
def test_other_greps_pass(command: str) -> None:
    assert not _denied("grep-recursive-git-grep.sh", command)


@pytest.mark.parametrize(
    "command",
    [
        "bash scripts/check.sh | tail -6",
        "bash scripts/check.sh 2>&1 | tail -6 && echo ok",
        "bash backend/scripts/scratch-test.sh --shards 4 -q 2>&1 | tail -25",
        "cd frontend; npm test 2>&1 | tail -30",
        "(cd frontend && npm test) 2>&1 | tail -30",
        "npm run test |& tee out.log",
        "npm --prefix frontend run test:coverage | tail",
        "(cd frontend && npm test) 2>/dev/null | tail",
        "{ npm test; } | tail",
        "bash -x scripts/check.sh | tail",
        "timeout 600 scripts/check.sh | tail",
        "CI=1 scripts/check.sh --staged | tail",
        "bash backend/scripts/scratch-test.sh | tail",
        "bash backend/scripts/scratch-test.sh --migrations | tail",
        "bash backend/scripts/scratch-test.sh --shards 4 \\\n  -q | tail",
        "echo pipefail; bash scripts/check.sh | tail",
        "npm test | tail; set -o pipefail",
    ],
)
def test_piping_a_check_without_pipefail_is_denied(command: str) -> None:
    assert _denied("piped-check-pipefail.sh", command)


@pytest.mark.parametrize(
    "command",
    [
        "bash scripts/check.sh",
        "set -o pipefail; bash scripts/check.sh 2>&1 | tail -6 && echo ok",
        "set -eo pipefail\nbash backend/scripts/scratch-test.sh --shards 4 | tail",
        "bash scripts/check.sh || echo failed",
        "bash scripts/check.sh 2>&1; git log | head",
        "bash backend/scripts/scratch-test.sh tests/test_main.py -q | tail -4",
        "cat scripts/check.sh | head",
        "npm run lint -- test | tail",
        "npm view test | tail",
        "cat > notes.txt <<'EOF'\nnpm test | tail\nEOF",
        'git commit -m "Run check.sh | tail"',
    ],
)
def test_checks_that_keep_their_exit_code_pass(command: str) -> None:
    assert not _denied("piped-check-pipefail.sh", command)
