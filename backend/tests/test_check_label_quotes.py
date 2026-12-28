"""scripts/check_label_quotes.py: a content page that quotes a label's old text fails."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import git_in

SCRIPT = Path(__file__).parent.parent.parent / "scripts" / "check_label_quotes.py"
PAGE = "frontend/src/content/faq/faq.ru.ts"


def _write(root: Path, label: str, page: str) -> None:
    files = {
        "shared/i18n/ru.json": json.dumps(
            {"ui": {"ads": label, "other": "Обзор"}, "email": {}}, ensure_ascii=False
        ),
        PAGE: page,
    }
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _check(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=root, capture_output=True, text=True
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _write(
        tmp_path,
        "Реклама в письме Daily Five",
        "'Включите «Реклама в письме Daily Five».'",
    )
    git_in(tmp_path, "init")
    git_in(tmp_path, "add", ".")
    git_in(tmp_path, "commit", "-m", "Start")
    return tmp_path


NEW = "Реклама в письме «Пятёрка дня»"


def test_a_page_quoting_the_old_label_is_named(repo: Path) -> None:
    _write(repo, NEW, (repo / PAGE).read_text(encoding="utf-8"))
    result = _check(repo)
    assert result.returncode == 1
    assert f"{PAGE}:1" in result.stderr
    assert "ui.ads" in result.stderr


def test_a_page_quoting_the_new_label_passes(repo: Path) -> None:
    _write(repo, NEW, "'Включите «Реклама в письме „Пятёрка дня“».'")
    assert _check(repo).returncode == 0


def test_the_old_text_unquoted_passes(repo: Path) -> None:
    _write(repo, NEW, "'Про Реклама в письме Daily Five вообще.'")
    assert _check(repo).returncode == 0


def test_staged_judges_what_the_commit_holds(repo: Path) -> None:
    old_page = (repo / PAGE).read_text(encoding="utf-8")
    _write(repo, NEW, old_page)
    git_in(repo, "add", ".")
    _write(repo, NEW, "'Включите «Реклама в письме „Пятёрка дня“».'")
    assert _check(repo).returncode == 0
    assert _check(repo, "--staged").returncode == 1


def test_a_label_sharing_its_text_with_another_still_counts(repo: Path) -> None:
    (repo / PAGE).write_text("'Откройте «Обзор».'", encoding="utf-8")
    labels = {"ui": {"ads": "Обзор", "other": "Обзор"}, "email": {}}
    i18n = repo / "shared/i18n/ru.json"
    i18n.write_text(json.dumps(labels), encoding="utf-8")
    git_in(repo, "commit", "-am", "Two labels, one text")
    labels["ui"]["other"] = "События"
    i18n.write_text(json.dumps(labels), encoding="utf-8")
    assert "ui.other" in _check(repo).stderr


def test_a_new_locale_file_passes(repo: Path) -> None:
    (repo / "shared/i18n/lv.json").write_text('{"ui": {"ads": "Reklāma"}}')
    git_in(repo, "add", ".")
    assert _check(repo, "--staged").returncode == 0


def test_staged_reads_a_page_deleted_only_on_disk(repo: Path) -> None:
    _write(repo, NEW, (repo / PAGE).read_text(encoding="utf-8"))
    git_in(repo, "add", ".")
    (repo / PAGE).unlink()
    assert _check(repo, "--staged").returncode == 1
    assert _check(repo).returncode == 0


def test_a_listed_term_is_not_taken_for_a_label(repo: Path) -> None:
    page = repo / "frontend/src/content/legal/organizerTerms.ru.ts"
    page.parent.mkdir()
    page.write_text("'«Продвижение» — это период.'", encoding="utf-8")
    _write(repo, "Продвижение", "")
    git_in(repo, "add", ".")
    git_in(repo, "commit", "-m", "Define the term")
    _write(repo, "Реклама события", "")
    assert _check(repo).returncode == 0
