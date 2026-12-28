"""scripts/bump_version.py bumps and tags only a commit CI has passed.

It also names the unreleased migrations that need care during the deploy. Each test
runs the script's --dry-run in a throwaway repo with its own bare origin and a
stand-in `gh` that answers with the given CI runs."""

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
    git_in(root, "push", "-u", "origin", "master", "master:release")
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


def _push_migration(repo: Path, name: str, upgrade: str) -> None:
    path = repo / "backend" / "alembic" / "versions" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"def upgrade():\n    {upgrade}\n\n\n"
        'def downgrade():\n    op.drop_column("events", "in_downgrade_only")\n'
    )
    git_in(repo, "add", ".")
    git_in(repo, "commit", "-m", name)
    git_in(repo, "push", "origin", "master")


@pytest.mark.parametrize(
    ("upgrade", "warning"),
    [
        (
            'op.alter_column("events", "title", type_=sa.Text())',
            "changes a column's type",
        ),
        (
            'op.execute("ALTER TABLE events ALTER COLUMN title TYPE text")',
            "column's type",
        ),
        (
            'op.execute(f"alter table {T} alter title set data type text")',
            "column's type",
        ),
        ('op.drop_column("events", "title")', "drops a column or table"),
        ('batch_op.drop_column("title")', "drops a column or table"),
        ('op.drop_table("events")', "drops a column or table"),
        ('op.execute("DROP TABLE IF EXISTS events")', "drops a column or table"),
    ],
)
def test_an_unreleased_risky_migration_is_named(
    repo, ci_runs, capsys, upgrade: str, warning: str
) -> None:
    ci_runs([GREEN])
    _push_migration(repo, "0001_risky.py", upgrade)
    assert bump.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "0001_risky.py" in out
    assert warning in out


@pytest.mark.parametrize(
    "upgrade",
    [
        'op.add_column("events", sa.Column("title", sa.Text()))',
        'op.alter_column("events", "title", server_default=None)',
        'op.execute("DROP INDEX ix_events_title")',
    ],
)
def test_a_harmless_migration_is_not_named(repo, ci_runs, capsys, upgrade: str) -> None:
    ci_runs([GREEN])
    _push_migration(repo, "0001_harmless.py", upgrade)
    assert bump.main(["--dry-run"]) == 0
    assert "0001_harmless.py" not in capsys.readouterr().out


def test_a_released_migration_is_not_named(repo, ci_runs, capsys) -> None:
    ci_runs([GREEN])
    _push_migration(repo, "0001_risky.py", 'op.drop_table("events")')
    git_in(repo, "push", "origin", "master:release")
    assert bump.main(["--dry-run"]) == 0
    assert "0001_risky.py" not in capsys.readouterr().out
