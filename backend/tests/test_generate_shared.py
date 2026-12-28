"""scripts/generate_shared.py: what each `scalars` value type emits to both stacks,
and what the generator refuses."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent.parent
_spec = importlib.util.spec_from_file_location(
    "generate_shared", REPO / "scripts" / "generate_shared.py"
)
assert _spec is not None and _spec.loader is not None
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def _cfg_with_scalars(scalars: dict) -> dict:
    cfg = json.loads((REPO / "shared" / "app-config.json").read_text(encoding="utf-8"))
    cfg["scalars"] = scalars
    return cfg


def _emit(scalars: dict) -> tuple[str, str]:
    cfg = _cfg_with_scalars(scalars)
    return (
        gen.write_backend_shared_constants(cfg, "1.0.0"),
        gen.write_frontend_shared_constants(cfg, "1.0.0"),
    )


def test_int_and_str_scalars_keep_their_shape() -> None:
    py, ts = _emit({"PAGE_SIZE": 20, "PARAM": "google_error"})

    assert "PAGE_SIZE: int = 20" in py
    assert 'PARAM: str = "google_error"' in py
    assert "export const PAGE_SIZE = 20;" in ts
    assert "export const PARAM = 'google_error';" in ts


def test_string_list_is_an_ordered_tuple_and_a_readonly_literal_array() -> None:
    py, ts = _emit({"REASONS": ["spam", "other"]})

    assert 'REASONS: tuple[str, ...] = ("spam", "other")' in py
    assert "export const REASONS = ['spam', 'other'] as const;" in ts


def test_single_item_list_is_still_a_tuple() -> None:
    py, _ts = _emit({"ONE": ["only"]})

    namespace: dict = {}
    exec(next(line for line in py.splitlines() if line.startswith("ONE:")), namespace)
    assert namespace["ONE"] == ("only",)


@pytest.mark.parametrize(
    "value",
    [True, 1.5, None, {"k": "v"}, [1, 2], [["nested"]], []],
    ids=["bool", "float", "null", "object", "int-list", "nested-list", "empty-list"],
)
def test_unsupported_values_are_refused_with_the_scalar_named(value: object) -> None:
    with pytest.raises(ValueError, match=r"scalars\.BAD:"):
        _emit({"BAD": value})


def test_version_comes_from_frontend_package_json(tmp_path: Path) -> None:
    package_json = tmp_path / "package.json"
    package_json.write_text(
        '{"name": "frontend", "version": "2.3.4"}', encoding="utf-8"
    )
    assert gen._version(package_json) == "2.3.4"


@pytest.mark.parametrize(
    "package",
    ['{"name": "frontend"}', '{"version": ""}', '{"version": "  "}', '{"version": 1}'],
    ids=["missing", "empty", "blank", "not-a-string"],
)
def test_missing_or_empty_version_is_refused_with_the_file_named(
    tmp_path: Path, package: str
) -> None:
    package_json = tmp_path / "package.json"
    package_json.write_text(package, encoding="utf-8")
    with pytest.raises(ValueError, match=r"package\.json has no version"):
        gen._version(package_json)


_PRODUCT_NAMES = {"Daily Five": {"et": "Päeva 5", "ru": "Пятёрка дня"}}


def test_english_product_name_is_refused_with_its_place_and_localized_name() -> None:
    texts = {"ru": {"ru.json ui.label": "Письмо daily five", "faq.ru.ts:9": "Обзор"}}

    with pytest.raises(ValueError, match=r"ru\.json ui\.label: .*Пятёрка дня"):
        gen.refuse_english_product_names(texts, _PRODUCT_NAMES)


def test_localized_product_name_passes_and_english_keeps_its_own() -> None:
    gen.refuse_english_product_names(
        {
            "en": {"en.json ui.label": "Your Daily Five"},
            "ru": {"ru.json ui.label": "Ваша Пятёрка дня"},
        },
        _PRODUCT_NAMES,
    )


def test_translated_texts_cover_both_sections_and_the_content_pages(
    tmp_path: Path,
) -> None:
    page = tmp_path / "faq" / "faq.ru.ts"
    page.parent.mkdir()
    page.write_text(
        "export default {\n  q: 'Что такое Daily 5?',\n};\n", encoding="utf-8"
    )
    (page.parent / "faq.en.ts").write_text("'What is Daily 5?'", encoding="utf-8")
    strings = {"ui": {"a": "Обзор"}, "email": {"b": "Письмо"}}

    texts = gen.translated_texts({"ru": strings}, tmp_path)["ru"]

    assert texts["ru.json ui.a"] == "Обзор"
    assert texts["ru.json email.b"] == "Письмо"
    assert texts["faq/faq.ru.ts:2"] == "  q: 'Что такое Daily 5?',"
    assert not any("faq.en.ts" in place for place in texts)
