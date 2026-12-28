"""Fail when a content page still quotes the old text of a label that changed.

Usage:
    python scripts/check_label_quotes.py            # the working tree against HEAD
    python scripts/check_label_quotes.py --staged   # what the commit stages

The FAQ and legal pages (frontend/src/content/) name some switches and buttons by
quoting their label from shared/i18n/, so a renamed label leaves them pointing at
nothing. Only a whole quoted label counts, never the same words in running text.
A quote that isn't of a label goes in NOT_LABELS.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

I18N = "shared/i18n"
CONTENT = "frontend/src/content"
# A name quoted inside a quote changes its marks, so all of them compare as one.
QUOTE_MARKS = re.compile(r'\\?["«»„“”]')

_DEFINES_THE_TERM = "defines the legal term, whatever the app calls it"
# Page and quoted text that match a label by chance, each with the reason.
NOT_LABELS = {
    ("organizerTerms.en.ts", "Promotion"): _DEFINES_THE_TERM,
    ("organizerTerms.et.ts", "Reklaamiperiood"): _DEFINES_THE_TERM,
    ("organizerTerms.ru.ts", "Продвижение"): _DEFINES_THE_TERM,
}


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, check=True, encoding="utf-8"
    ).stdout


def _read(path: str, staged: bool) -> str:
    return _git("show", f":{path}") if staged else Path(path).read_text("utf-8")


def _labels(text: str) -> dict[str, str]:
    return {
        f"{section}.{key}": label
        for section, labels in json.loads(text).items()
        for key, label in labels.items()
    }


def _tracked(folder: str, staged: bool) -> set[str]:
    """The folder's tracked files, less any deleted on disk unless `staged`."""
    paths = _git("ls-files", folder).splitlines()
    return {p for p in paths if staged or Path(p).exists()}


def _old_texts(i18n_file: str, staged: bool) -> dict[str, str]:
    """HEAD's text of every label the change reworded or removed."""
    old = _labels(_git("show", f"HEAD:{i18n_file}"))
    new = _labels(_read(i18n_file, staged))
    return {key: text for key, text in old.items() if text and new.get(key) != text}


def stale_quotes(staged: bool) -> list[str]:
    found = []
    pages = sorted(_tracked(CONTENT, staged))
    in_head = set(_git("ls-tree", "-r", "--name-only", "HEAD", I18N).splitlines())
    for i18n_file in sorted(in_head & _tracked(I18N, staged)):
        quoted = {
            key: (text, f'"{QUOTE_MARKS.sub(chr(34), text)}"')
            for key, text in _old_texts(i18n_file, staged).items()
        }
        if not quoted:
            continue
        for page in (p for p in pages if p.endswith(f".{Path(i18n_file).stem}.ts")):
            for n, line in enumerate(_read(page, staged).splitlines(), 1):
                plain = QUOTE_MARKS.sub('"', line)
                found += [
                    f"{page}:{n} quotes the old text of {key}: {text}"
                    for key, (text, quote) in quoted.items()
                    if quote in plain and (Path(page).name, text) not in NOT_LABELS
                ]
    return found


def main() -> int:
    found = stale_quotes(staged="--staged" in sys.argv[1:])
    if found:
        print(
            "A page still quotes a label that changed (list a quote of something else in "
            "scripts/check_label_quotes.py::NOT_LABELS):",
            *found,
            sep="\n",
            file=sys.stderr,
        )
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
