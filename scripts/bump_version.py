"""Bump the app version, then commit, tag and push it.

Usage:
    python scripts/bump_version.py [patch|minor|major] [--dry-run] [--no-push]

The version lives in frontend/package.json. The script runs `npm version` in
frontend/, which rewrites package.json and both package-lock.json fields, then
regenerates the _generated/ files, commits them as `Update app version to
X.Y.Z`, tags the commit vX.Y.Z and pushes master and the tag to origin in one
atomic push. The pre-commit hook runs as usual.

It fetches origin, then refuses to start off master, behind origin/master, with
commits not on origin, with anything staged, with uncommitted changes under
BUMP_PATHS, or when the tag already exists. It also refuses until CI's Tests run has
passed on that commit, so a tag never lands on a broken one. It then names each
migration not on origin/release that changes a column's type or drops a column or
table, since those need care during the deploy. --dry-run stops there and changes no
file. --no-push stops after the tag. The master -> release merge stays manual.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PACKAGE_JSON = "frontend/package.json"
BUMPED_FILES = (
    PACKAGE_JSON,
    "frontend/package-lock.json",
    "backend/app/_generated/shared_constants.py",
    "frontend/src/_generated/sharedConstants.ts",
)
# The generator reads all of shared/ and rewrites every _generated/ file, so an
# uncommitted edit there would leak into the bump commit.
BUMP_PATHS = (
    *BUMPED_FILES,
    "shared",
    "backend/app/_generated",
    "frontend/src/_generated",
)
BRANCH = "master"
RELEASE_BRANCH = "release"
REMOTE = "origin"
CI_WORKFLOW = "tests.yml"
PARTS = ("patch", "minor", "major")
MIGRATIONS = "backend/alembic/versions"
TYPE_CHANGE_SQL = re.compile(
    r"\bALTER\s+(?:COLUMN\s+)?\S+\s+(?:SET\s+DATA\s+)?TYPE\b", re.IGNORECASE
)
DROP_SQL = re.compile(r"\bDROP\s+(?:COLUMN|TABLE)\b", re.IGNORECASE)
TYPE_CHANGE_WARNING = (
    "changes a column's type: the backend answers 500 for a few minutes during the"
    " deploy, which can fail the website build"
)
DROP_WARNING = (
    "drops a column or table: before merging, check that production's /health reports"
    " a version that no longer uses it. A rollback past that version needs the"
    " migration downgraded first"
)
SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")


class Refused(Exception):
    pass


def _git(*args: str) -> str:
    result = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)
    if result.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _current_version() -> str:
    return str(
        json.loads((REPO / PACKAGE_JSON).read_text(encoding="utf-8")).get("version")
    )


def _next_version(version: str, part: str) -> str:
    match = SEMVER.fullmatch(version)
    if match is None:
        raise Refused(f"{PACKAGE_JSON} version {version!r} is not X.Y.Z")
    major, minor, patch = (int(n) for n in match.groups())
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def _check_ci() -> None:
    """Refuse unless the latest Tests run on the pushed HEAD passed."""
    sha = _git("rev-parse", "HEAD")
    query = ["gh", "run", "list", "--workflow", CI_WORKFLOW, "--commit", sha]
    query += ["--event", "push", "--limit", "1", "--json", "status,conclusion"]
    try:
        result = subprocess.run(query, cwd=REPO, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise Refused("gh isn't installed, so CI's result can't be read") from exc
    if result.returncode != 0:
        raise Refused(f"can't read CI's result: {result.stderr.strip()}")
    runs = json.loads(result.stdout)
    if not runs:
        raise Refused(f"no Tests run on {sha[:8]} yet; wait for CI")
    outcome = runs[0]["conclusion"] or runs[0]["status"]
    if outcome != "success":
        raise Refused(f"the Tests run on {sha[:8]} is {outcome}, not success")


def _check_tree(tag: str) -> None:
    """Refuse an unsafe tree or a commit CI hasn't passed."""
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != BRANCH:
        raise Refused(f"on {branch}, not {BRANCH}")
    if _git("diff", "--cached", "--name-only"):
        raise Refused("something is already staged; commit or unstage it first")
    dirty = _git("status", "--porcelain", "--", *BUMP_PATHS)
    if dirty:
        raise Refused(f"uncommitted changes the bump would pick up:\n{dirty}")
    _git("fetch", "--quiet", "--tags", REMOTE, BRANCH, RELEASE_BRANCH)
    behind = _git("rev-list", "--count", f"{BRANCH}..{REMOTE}/{BRANCH}")
    if behind != "0":
        raise Refused(
            f"{BRANCH} is {behind} commit(s) behind {REMOTE}/{BRANCH}; pull first"
        )
    if _git("tag", "--list", tag):
        raise Refused(f"tag {tag} already exists")
    ahead = _git("rev-list", "--count", f"{REMOTE}/{BRANCH}..{BRANCH}")
    if ahead != "0":
        raise Refused(
            f"{BRANCH} has {ahead} commit(s) not on {REMOTE}/{BRANCH}; push them and wait for CI"
        )
    _check_ci()


def _migration_warnings(source: str) -> list[str]:
    """What a migration's upgrade() does that needs care during a deploy."""
    warnings = set()
    for func in ast.parse(source).body:
        if not isinstance(func, ast.FunctionDef) or func.name != "upgrade":
            continue
        for node in ast.walk(func):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ("drop_column", "drop_table"):
                    warnings.add(DROP_WARNING)
                if node.func.attr == "alter_column" and any(
                    keyword.arg == "type_" for keyword in node.keywords
                ):
                    warnings.add(TYPE_CHANGE_WARNING)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if DROP_SQL.search(node.value):
                    warnings.add(DROP_WARNING)
                if TYPE_CHANGE_SQL.search(node.value):
                    warnings.add(TYPE_CHANGE_WARNING)
    return sorted(warnings)


def _print_risky_migrations() -> None:
    """Name the unreleased migrations the release pull request should mention."""
    unreleased = _git(
        "diff",
        "--name-only",
        "--diff-filter=AM",
        f"{REMOTE}/{RELEASE_BRANCH}...HEAD",
        "--",
        MIGRATIONS,
    )
    for path in unreleased.splitlines():
        for warning in _migration_warnings((REPO / path).read_text(encoding="utf-8")):
            print(f"mention in the release pull request: {Path(path).name} {warning}")


def _run(*cmd: str, cwd: Path = REPO) -> None:
    """Run a step whose output the user should see, such as the pre-commit hook.

    The executable is resolved with shutil.which first: on Windows `npm` is
    `npm.cmd`, which CreateProcess won't find from the bare name."""
    exe = shutil.which(cmd[0]) or cmd[0]
    if subprocess.run([exe, *cmd[1:]], cwd=cwd).returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bump the app version, commit, tag and push it."
    )
    parser.add_argument("part", nargs="?", choices=PARTS, default="patch")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="run the checks, print the versions and risky migrations; change no file",
    )
    parser.add_argument(
        "--no-push",
        action="store_true",
        help="commit and tag, but leave the push to you",
    )
    args = parser.parse_args(argv)

    try:
        old = _current_version()
        new = _next_version(old, args.part)
        tag = f"v{new}"
        _check_tree(tag)
        print(f"{old} -> {new}")
        _print_risky_migrations()
    except Refused as exc:
        print(f"refused, nothing written: {exc}", file=sys.stderr)
        return 1

    if args.dry_run:
        return 0

    try:
        _run("npm", "version", new, "--no-git-tag-version", cwd=REPO / "frontend")
        _run(sys.executable, str(REPO / "scripts" / "generate_shared.py"))
        _run("git", "add", "--", *BUMPED_FILES)
        _run("git", "commit", "--quiet", "-m", f"Update app version to {new}")
    except RuntimeError as exc:
        print(
            f"error: {exc}; the bump is left staged. Fix and commit it, or drop it with:\n"
            f"  git restore --staged --worktree -- {' '.join(BUMPED_FILES)}",
            file=sys.stderr,
        )
        return 1
    try:
        _run("git", "tag", tag)
    except RuntimeError as exc:
        print(f"error: {exc}; the bump is committed but untagged", file=sys.stderr)
        return 1
    print(f"committed and tagged {tag}")
    if args.no_push:
        print(f"push with: git push --atomic {REMOTE} {BRANCH} {tag}")
        return 0

    try:
        _run("git", "push", "--atomic", REMOTE, BRANCH, tag)
    except RuntimeError:
        print(
            f"error: push failed; {tag} is committed and tagged locally, nothing reached {REMOTE}.\n"
            f"Try again: git push --atomic {REMOTE} {BRANCH} {tag}\n"
            f"If {REMOTE}/{BRANCH} moved, drop the bump, wait for CI on the new commit and rerun:\n"
            f"  git tag -d {tag} && git reset --keep HEAD~1 && git pull --ff-only",
            file=sys.stderr,
        )
        return 1
    print(f"pushed {BRANCH} and {tag} to {REMOTE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
