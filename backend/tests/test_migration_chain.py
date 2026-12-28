"""Alembic chain guard: one head, every docstring's "Revises" matches the code, and
no migration drops what the running version still uses."""

import ast
import re
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

ALEMBIC_DIR = Path(__file__).parent.parent / "alembic"
REVISES_LINE = re.compile(r"^Revises:[ \t]*(.*)$", re.MULTILINE)


def _script_dir() -> ScriptDirectory:
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    return ScriptDirectory.from_config(config)


def test_exactly_one_head() -> None:
    heads = _script_dir().get_heads()
    assert len(heads) == 1, f"Alembic has {len(heads)} heads: {heads}"


def test_docstring_revises_matches_down_revision() -> None:
    mismatches = []
    for rev in _script_dir().walk_revisions():
        match = REVISES_LINE.search(rev.longdoc or "")
        assert match, f"{rev.revision}: docstring has no 'Revises:' line"
        documented = match.group(1).strip()
        actual = rev.down_revision or ""
        assert not isinstance(actual, tuple), (
            f"{rev.revision}: merge revision, check by hand"
        )
        if documented != actual:
            mismatches.append(
                f"{rev.revision}: docstring '{documented}' vs down_revision '{actual}'"
            )
    assert not mismatches, "\n".join(mismatches)


# Revisions up to here were deployed before the rule below existed.
LAST_UNCHECKED_REVISION = 72

# Destructive revisions that are safe, each with the release whose code had already
# stopped using what it drops or renames.
SAFE_DESTRUCTIVE_REVISIONS: dict[str, str] = {"0075": "0.1.42"}

DESTRUCTIVE_CALLS = {"drop_column", "drop_table", "rename_table"}
DESTRUCTIVE_SQL = re.compile(
    r"\bDROP\s+(COLUMN|TABLE)\b|\bALTER\s+TABLE\b.*\bRENAME\b",
    re.IGNORECASE | re.DOTALL,
)


def _destructive_steps(source: str) -> list[str]:
    """What a migration drops or renames on the way up, `downgrade()` left out."""
    steps = []
    for top in ast.parse(source).body:
        if isinstance(top, ast.FunctionDef) and top.name == "downgrade":
            continue
        docstrings = {
            id(node.value) for node in ast.walk(top) if isinstance(node, ast.Expr)
        }
        for node in ast.walk(top):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                renames = any(k.arg == "new_column_name" for k in node.keywords)
                if node.func.attr in DESTRUCTIVE_CALLS or renames:
                    steps.append(ast.unparse(node))
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and DESTRUCTIVE_SQL.search(node.value)
            ):
                steps.append(node.value.strip())
    return steps


@pytest.mark.parametrize(
    "step",
    [
        'op.drop_column("sources", "enabled")',
        'op.drop_table("sources")',
        'op.rename_table("sources", "origins")',
        'op.alter_column("sources", "kind", new_column_name="type")',
        'op.execute("ALTER TABLE sources DROP COLUMN enabled")',
        'op.execute("ALTER TABLE sources RENAME COLUMN kind TO type")',
    ],
)
def test_destructive_steps_are_found_on_the_way_up_only(step: str) -> None:
    assert _destructive_steps(f"def upgrade():\n    {step}\n")
    assert not _destructive_steps(f"def downgrade():\n    {step}\n")


def test_no_migration_breaks_the_version_still_running() -> None:
    """Migrations run before the new version starts, so the old one still queries
    what they drop. Stop using it in one release and drop it in a later one."""
    unsafe = {
        rev.revision: steps
        for rev in _script_dir().walk_revisions()
        if int(rev.revision) > LAST_UNCHECKED_REVISION
        and rev.revision not in SAFE_DESTRUCTIVE_REVISIONS
        and (steps := _destructive_steps(Path(rev.path).read_text(encoding="utf-8")))
    }
    assert not unsafe, (
        f"{unsafe}: see docs/backend-ops.md, or add the revision to "
        "SAFE_DESTRUCTIVE_REVISIONS with the release that stopped using it"
    )
