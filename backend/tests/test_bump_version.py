"""scripts/bump_version.py bumps and tags only a commit CI has passed.

Each test runs the script's --dry-run in a throwaway repo with its own bare origin
and a stand-in `gh` that answers with the given CI runs."""

import importlib.util
import json
from pathlib import Path

import pytest

from tests.conftest import git_in

REPO = Path(__file__).parent.parent.parent
_spec = importlib.util.spec_from_file_location(
    "bump_version", REPO / "scripts" / "bump_version.py"
)
assert _spec is not None and _spec.loader is not None
bump = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bump)

GREEN = {"status": "completed", "conclusion": "success"}


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    (root / "frontend").mkdir(parents=True)
    (root / "frontend" / "package.json").write_text('{"version": "0.1.42"}')
    git_in(tmp_path, "init", "--bare", "-b", "master", "origin.git")
    git_in(root, "init", "-b", "master")
    git_in(root, "add", ".")
    git_in(root, "commit", "-m", "Start")
    git_in(root, "remote", "add", "origin", str(tmp_path / "origin.git"))
    git_in(root, "push", "-u", "origin", "master")
    monkeypatch.setattr(bump, "REPO", root)
    return root


@pytest.fixture
def ci_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def answer(runs: list[dict[str, str]]) -> None:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(f"#!/bin/sh\ncat <<'JSON'\n{json.dumps(runs)}\nJSON\n")
        gh.chmod(0o755)
        monkeypatch.setenv("PATH", str(bin_dir), prepend=":")

    return answer


def test_a_pushed_commit_with_green_ci_may_be_bumped(repo, ci_runs, capsys) -> None:
    ci_runs([GREEN])
    assert bump.main(["--dry-run"]) == 0
    assert "0.1.42 -> 0.1.43" in capsys.readouterr().out


def test_an_unpushed_commit_is_refused(repo, ci_runs, capsys) -> None:
    ci_runs([GREEN])
    git_in(repo, "commit", "--allow-empty", "-m", "Not pushed")
    assert bump.main(["--dry-run"]) == 1
    assert "1 commit(s) not on origin/master" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("runs", "reason"),
    [
        ([], "no Tests run"),
        ([{"status": "in_progress", "conclusion": ""}], "in_progress"),
        ([{"status": "completed", "conclusion": "failure"}], "failure"),
    ],
)
def test_a_commit_ci_has_not_passed_is_refused(
    repo, ci_runs, capsys, runs: list[dict[str, str]], reason: str
) -> None:
    ci_runs(runs)
    assert bump.main(["--dry-run"]) == 1
    assert reason in capsys.readouterr().err
