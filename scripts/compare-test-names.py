"""List the tests a base ref has that HEAD has lost.

A pure split moves tests without changing them, so every test name on the base
must still exist on HEAD, in whatever file. Names are counted, not just listed:
two tests sharing a name in two files must both survive. Python tests count by
function name, frontend tests by their `it`/`test` title.

Usage: python scripts/compare-test-names.py BASE [HEAD]
       python scripts/compare-test-names.py BASE --worktree   # uncommitted work too
Exit 1 when a name is missing, so a deliberate deletion shows up for review.
"""

import ast
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

GIT = "/usr/bin/git"
TS_TEST = re.compile(r"""\b(?:it|test)(?:\.\w+)?\(\s*(["'`])((?:(?!\1).)+)\1""")
PY_TEST_ROOT = "backend/tests/"
TS_TEST_SUFFIXES = (".test.ts", ".test.tsx")
WORKTREE = "--worktree"


def git(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        [GIT, *args], capture_output=True, text=True, check=True, input=stdin
    ).stdout


def is_test_file(path: str) -> bool:
    return (path.startswith(PY_TEST_ROOT) and path.endswith(".py")) or (
        path.startswith("frontend/") and path.endswith(TS_TEST_SUFFIXES)
    )


def changed_since(ref: str) -> set[str]:
    """Paths the working tree changed, deleted or added, untracked ones included."""
    changed = git("diff", "--name-only", "--no-renames", ref)
    untracked = git("ls-files", "--others", "--exclude-standard")
    return {*changed.splitlines(), *untracked.splitlines()}


def worktree_files(paths: set[str]) -> dict[str, str]:
    """Path to source for those of `paths` that are test files still on disk."""
    return {
        p: Path(p).read_text(encoding="utf-8")
        for p in paths
        if is_test_file(p) and Path(p).is_file()
    }


def test_files(ref: str, only: set[str] | None = None) -> dict[str, str]:
    """Path to source for the test files at the ref, read in one cat-file call: every
    one, or those in `only`."""
    paths = [
        p
        for p in git("ls-tree", "-r", "--name-only", ref).splitlines()
        if is_test_file(p) and (only is None or p in only)
    ]
    out = subprocess.run(
        [GIT, "cat-file", "--batch"],
        input="".join(f"{ref}:{p}\n" for p in paths).encode(),
        capture_output=True,
        check=True,
    ).stdout
    sources: dict[str, str] = {}
    pos = 0
    for path in paths:
        header_end = out.index(b"\n", pos)
        size = int(out[pos:header_end].split()[2])
        sources[path] = out[header_end + 1 : header_end + 1 + size].decode()
        pos = header_end + 1 + size + 1
    return sources


def test_names(files: dict[str, str]) -> Counter[str]:
    names: Counter[str] = Counter()
    for path, source in files.items():
        if path.endswith(".py"):
            names.update(
                node.name
                for node in ast.walk(ast.parse(source))
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name.startswith("test_")
            )
        else:
            names.update(f"ts: {m.group(2)}" for m in TS_TEST.finditer(source))
    return names


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        return 2
    base_ref = sys.argv[1]
    head_ref = sys.argv[2] if len(sys.argv) == 3 else "HEAD"
    if head_ref == WORKTREE:
        # A file nobody touched has the same names on both sides, so skip it.
        changed = changed_since(base_ref)
        base = test_names(test_files(base_ref, changed))
        head = test_names(worktree_files(changed))
    else:
        base = test_names(test_files(base_ref))
        head = test_names(test_files(head_ref))
    lost = {
        name: count - head[name] for name, count in base.items() if count > head[name]
    }
    for name, count in sorted(lost.items()):
        print(f"missing x{count}: {name}")
    scope = "the working tree" if head_ref == WORKTREE else head_ref
    print(f"{len(base)} distinct names on {base_ref}, {len(lost)} lost on {scope}")
    return 1 if lost else 0


if __name__ == "__main__":
    sys.exit(main())
