"""The PreToolUse hooks in `.claude/hooks/` deny the commands they exist for."""

import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SETTINGS = REPO / ".claude" / "settings.json"


def _denial(command: str, project: Path = REPO) -> str | None:
    """The reason the command Claude Code is configured to run gives for denying
    `command`, or None when it passes. Running a hook any other way would hide a
    configured command that fails."""
    [group] = json.loads(SETTINGS.read_text())["hooks"]["PreToolUse"]
    [hook] = group["hooks"]
    result = subprocess.run(
        ["sh", "-c", hook["command"]],
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)},
        input=json.dumps({
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": str(REPO),
        }),
        capture_output=True,
        text=True,
    )
    if not result.stdout:
        assert result.returncode == 0, result.stderr
        return None
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    return str(output.get("permissionDecisionReason", ""))


def _denied(command: str, project: Path = REPO) -> bool:
    return _denial(command, project) is not None


DENY = (
    """cat >/dev/null; echo '{"hookSpecificOutput": {"permissionDecision": "deny"}}'"""
)


@pytest.mark.parametrize("others", ["cat >/dev/null", "exit 1", DENY])
def test_a_new_hook_file_works_without_being_registered(
    tmp_path: Path, others: str
) -> None:
    """A running Claude Code keeps the settings it started with, so only the runner is
    in them. One hook that passes, breaks or denies doesn't hide the others."""
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    runner = ".claude/run-bash-hooks.sh"
    (tmp_path / runner).write_text((REPO / runner).read_text())
    (hooks / "a.sh").write_text(others)
    (hooks / "b.sh").write_text(DENY)
    (hooks / "c.sh").write_text(others)
    assert _denied("ls", project=tmp_path)


def test_local_hooks_are_left_to_the_local_settings(tmp_path: Path) -> None:
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    runner = ".claude/run-bash-hooks.sh"
    (tmp_path / runner).write_text((REPO / runner).read_text())
    (hooks / "mine.local.sh").write_text(DENY)
    assert not _denied("ls", project=tmp_path)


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
    assert _denied(command)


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
    assert not _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "grep -r needle",
        "grep -rn needle backend",
        "grep -n needle README.md backend -r",
        "git status; grep -R needle frontend | head",
        "grep -rn needle backend/app front*",
        "grep -rn needle frontend/node_modules/vite",
        "grep -rn needle .git",
        "grep -rn needle ..",
        "git status\ngrep -rn needle backend",
        "grep -rn needle \\\n  backend 2>/dev/null",
        "cd frontend && grep -rn needle .",
        "cd frontend/src && ls; cd ../.. && grep -rn needle .",
        "(cd frontend/src && ls) && grep -rn needle .",
    ],
)
def test_recursive_grep_that_walks_a_huge_tree_is_denied(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "grep -n needle README.md",
        "grep -n needle -r README.md scripts/check.sh",
        "grep -rn needle /tmp",
        "grep -rn needle backend/app",
        "git status; grep -R needle frontend/src .github | head",
        "grep -rn needle backend/app/constants/http.py backend/app/rout*",
        "grep -rn needle backend/app/constants/ops.py backend/app/constants/http*.py",
        "git grep -n needle -- backend",
        "grep -rn needle /tmp 2>/dev/null",
        "grep -rn needle /tmp 2>&1 | head",
        "grep -rn needle \\\n  /tmp",
        "grep -n needle README.md\nsort -r backend",
        "cat > /tmp/notes.txt <<'EOF'\ngrep -rn needle backend\nEOF",
        "cd frontend/src && grep -rn needle .",
        "cd frontend/src && ls; grep -n needle -r . | head",
        "(cd backend/app && grep -rn needle)",
        "grep -rn needle <(git show HEAD:README.md)",
    ],
)
def test_other_greps_pass(command: str) -> None:
    assert not _denied(command)


@pytest.mark.parametrize(
    ("command", "instead"),
    [
        ("grep -rn needle backend", "git grep -n needle -- backend"),
        ("ls; grep -r 'a b' backend docs | head", "git grep 'a b' -- backend docs"),
        ("grep -rniE -A 2 needle", "git grep -niE -A 2 needle"),
        ("grep -rn -e one -e two backend", "git grep -n -e one -e two -- backend"),
        ("egrep -rl needle backend", "git grep -E -l needle -- backend"),
        ("grep -rn needle backend /tmp", "git grep -n <pattern> -- <pathspec>"),
        (
            "grep -rn --include='*.py' needle backend",
            "git grep -n <pattern> -- <pathspec>",
        ),
    ],
)
def test_a_denied_grep_says_what_to_run(command: str, instead: str) -> None:
    """The denial stops every command in the call, so the message says so and gives the
    replacement, or its shape when the flags don't carry over."""
    reason = _denial(command)
    assert reason is not None
    assert "Nothing in this call ran" in reason
    assert f"`{instead}`" in reason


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
        "cd frontend && npx vitest run src/content 2>&1 | tail -25",
        "(cd frontend && npx vitest run) | tail",
    ],
)
def test_piping_a_check_without_pipefail_is_denied(command: str) -> None:
    assert _denied(command)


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
        "npm view vitest | tail",
        "git grep -n vitest | head",
        "set -o pipefail; npx vitest run src/content | tail",
        "cat > notes.txt <<'EOF'\nnpm test | tail\nEOF",
        'git commit -m "Run check.sh | tail"',
    ],
)
def test_checks_that_keep_their_exit_code_pass(command: str) -> None:
    assert not _denied(command)
