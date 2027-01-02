"""Drift guard: a top-level name in app/constants/ must be assigned exactly once.

Plain reassignment silently shadows the earlier value and ruff does not flag it,
and the same name defined in two domain files lets importers disagree.
"""

import ast
from collections import Counter
from pathlib import Path

from tests.source_files import files_under, parse_files

APP_DIR = Path(__file__).resolve().parents[1] / "app"
CONSTANTS_DIR = APP_DIR / "constants"


def _assigned_names(tree: ast.Module) -> list[str]:
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names.extend(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return names


def test_no_constant_assigned_twice() -> None:
    names: list[str] = []
    for tree in parse_files(sorted(CONSTANTS_DIR.glob("*.py"))).values():
        names.extend(_assigned_names(tree))
    dupes = sorted(n for n, c in Counter(names).items() if c > 1)
    assert dupes == []


def test_every_constant_is_used() -> None:
    """Each constant is read somewhere in app/, alembic/ or scripts/.

    An import counts as a read, because ruff refuses an unused one. Tests don't count:
    a constant only they read describes nothing the app does. Nor do the gitignored
    scripts/_*, which CI doesn't have.
    """
    defined: set[str] = set()
    for tree in parse_files(CONSTANTS_DIR.glob("*.py")).values():
        defined.update(_assigned_names(tree))
    backend = APP_DIR.parent
    readers = [
        path
        for top in (APP_DIR, backend / "alembic", backend / "scripts")
        for path in files_under(top)
        if path.suffix == ".py"
        and not path.relative_to(backend).as_posix().startswith("scripts/_")
    ]
    read: set[str] = set()
    for tree in parse_files(readers).values():
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                read.add(node.id)
            elif isinstance(node, ast.Attribute):
                read.add(node.attr)
            elif isinstance(node, ast.ImportFrom):
                read.update(alias.name for alias in node.names)
    assert sorted(defined - read) == []


GENERATED_MODULE = "app._generated.shared_constants"


def _generated_imports(tree: ast.Module) -> list[ast.alias]:
    return [
        alias
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module == GENERATED_MODULE
        for alias in node.names
    ]


def test_constants_do_not_reexport_generated_values() -> None:
    """`X as X` turns a domain file into a facade over the generated module.

    An aliased-private import (`X as _X_SHARED`) that derives a local value stays allowed.
    """
    reexports = sorted(
        f"{path.name}:{alias.name}"
        for path, tree in parse_files(CONSTANTS_DIR.glob("*.py")).items()
        for alias in _generated_imports(tree)
        if alias.asname == alias.name
    )
    assert reexports == []


def test_generated_values_not_imported_through_constants() -> None:
    """A plain import in a constants file is still reachable as an implicit re-export."""
    generated_by_module: dict[str, set[str]] = {}
    for path, tree in parse_files(CONSTANTS_DIR.glob("*.py")).items():
        names = {alias.asname or alias.name for alias in _generated_imports(tree)}
        generated_by_module[f"app.constants.{path.stem}"] = names
    hits: list[str] = []
    modules = [
        path
        for path in files_under(APP_DIR)
        if path.suffix == ".py" and "_generated" not in path.parts
    ]
    for path, tree in parse_files(modules).items():
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in generated_by_module:
                hits.extend(
                    f"{path.relative_to(APP_DIR.parent)}:{node.lineno}:{alias.name}"
                    for alias in node.names
                    if alias.name in generated_by_module[node.module]
                )
    assert hits == []
