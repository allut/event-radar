"""scripts/compare-test-names.py: a test name that disappears is listed."""

import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import git_in

SCRIPT = Path(__file__).parent.parent.parent / "scripts" / "compare-test-names.py"
FIRST = "backend/tests/test_first.py"
SECOND = "backend/tests/test_second.py"
FRONTEND = "frontend/src/first.test.ts"


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _compare(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=root, capture_output=True, text=True
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _write(tmp_path, FIRST, "def test_kept(): ...\ndef test_moved(): ...\n")
    _write(tmp_path, FRONTEND, "it('shows the price', () => {})\n")
    git_in(tmp_path, "init")
    git_in(tmp_path, "add", ".")
    git_in(tmp_path, "commit", "-m", "Start")
    return tmp_path


def test_an_uncommitted_rename_is_listed(repo: Path) -> None:
    _write(repo, FIRST, "def test_kept(): ...\ndef test_mved(): ...\n")

    result = _compare(repo, "HEAD", "--worktree")

    assert result.returncode == 1
    assert "missing x1: test_moved" in result.stdout
    assert "test_kept" not in result.stdout


def test_a_test_moved_to_an_untracked_file_is_not_missing(repo: Path) -> None:
    _write(repo, FIRST, "def test_kept(): ...\n")
    _write(repo, SECOND, "def test_moved(): ...\n")

    assert _compare(repo, "HEAD", "--worktree").returncode == 0


def test_the_tests_of_a_deleted_file_are_listed(repo: Path) -> None:
    (repo / FRONTEND).unlink()

    result = _compare(repo, "HEAD", "--worktree")

    assert result.returncode == 1
    assert "missing x1: ts: shows the price" in result.stdout


def test_two_commits_can_still_be_compared(repo: Path) -> None:
    _write(repo, FIRST, "def test_kept(): ...\n")
    git_in(repo, "commit", "-am", "Drop one")

    result = _compare(repo, "HEAD~1")

    assert result.returncode == 1
    assert "missing x1: test_moved" in result.stdout
