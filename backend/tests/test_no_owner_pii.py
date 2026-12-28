"""Guard: no tracked file holds the owner's surname or personal email.

Only their hashes are stored, so this file holds neither. A hash of a name can be
guessed: it keeps the text out of the repo, not secret. The first name alone is too
common to ban.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

# scripts/check.sh --staged points this at a copy of the staged files.
ROOT = Path(os.environ.get("OWNER_PII_ROOT") or Path(__file__).parent.parent.parent)

# sha256 of the lowercased surname and email address.
OWNER_HASHES = frozenset({
    "a60ead30c07a0c19ffa07d1ae0444a4688ec8e220a7073b790c901b6c52974c6",
    "180896d2018af015dfa798cfa6088638e0f16aa168ac46d705973ded3199079b",
})

READ_THREADS = 8
WORD = re.compile(r"[^\W\d_]+")
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


@lru_cache(maxsize=None)
def _digest(term: str) -> str:
    return hashlib.sha256(term.encode()).hexdigest()


def _git(root: Path, *args: str) -> bytes:
    # A hook's GIT_DIR and GIT_INDEX_FILE would point this at the repo being committed.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", *args], cwd=root, env=env, check=True, capture_output=True
    ).stdout


def _scanned_files(root: Path) -> list[Path]:
    """The tracked files of a checkout, or every file of a plain directory."""
    if not (root / ".git").exists():
        return sorted(p for p in root.rglob("*") if p.is_file())
    names = _git(root, "ls-files", "-z").split(b"\0")
    return [root / os.fsdecode(name) for name in names if name]


def _read(path: Path) -> str:
    try:
        return path.read_bytes().decode(errors="replace").lower()
    except (FileNotFoundError, IsADirectoryError):
        return ""  # deleted from disk but not from the index, or a link to a directory


def pii_violations(root: Path, hashes: frozenset[str]) -> list[str]:
    problems: list[str] = []
    files = _scanned_files(root)
    # In parallel: one by one, a slow disk takes 10 seconds or more.
    with ThreadPoolExecutor(READ_THREADS) as pool:
        texts = list(pool.map(_read, files))
    for path, text in zip(files, texts, strict=True):
        for number, line in enumerate(text.split("\n"), start=1):
            terms = WORD.findall(line) + EMAIL.findall(line)
            if any(_digest(term) in hashes for term in terms):
                problems.append(
                    f"{path.relative_to(root).as_posix()}:{number}: "
                    "holds the owner's name or personal email; remove it"
                )
    return problems


# sha256 of "maasikas" and "mari@post.example", made up for these tests.
FAKE_HASHES = frozenset({
    "fb146639c090321db201a58391aa93fafd14eb3fdcad402faabb842dcbb8c8e1",
    "6c1daf73c54d1febd5bf0be0be1c1515161fb0c6fc8686a882fa676e5671074a",
})


def test_no_tracked_file_holds_owner_pii() -> None:
    problems = pii_violations(ROOT, OWNER_HASHES)
    assert not problems, "\n".join(problems)


def test_a_name_fails_naming_the_file_and_line_but_not_the_term(tmp_path: Path) -> None:
    (tmp_path / "about.txt").write_text("# Radar\n\nBy Mari Maasikas.\n")
    problems = pii_violations(tmp_path, FAKE_HASHES)
    assert len(problems) == 1
    assert problems[0].startswith("about.txt:3:")
    assert "maasikas" not in problems[0].lower()


def test_an_email_fails_even_when_no_word_in_it_is_listed(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text('UA = "radar (Mari@Post.Example)"\n')
    assert [p.split(" ")[0] for p in pii_violations(tmp_path, FAKE_HASHES)] == [
        "app.py:1:"
    ]


def test_in_a_git_checkout_only_tracked_files_count(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "tracked.md").write_text("Maasikas\n")
    _git(tmp_path, "add", "tracked.md")
    (tmp_path / "notes.md").write_text("Maasikas\n")
    assert [p.split(":")[0] for p in pii_violations(tmp_path, FAKE_HASHES)] == [
        "tracked.md"
    ]


def test_a_binary_file_is_scanned_too(tmp_path: Path) -> None:
    (tmp_path / "icon.png").write_bytes(b"\x89PNG\r\n\xff\x00Author\x00Maasikas\x00")
    assert len(pii_violations(tmp_path, FAKE_HASHES)) == 1
