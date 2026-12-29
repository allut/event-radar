"""Reads the repo's source files for the guard tests.

A checkout on a slow mount pays a round trip for every stat and every open, so this
lists a tree without a stat per file, opens files in parallel, and reads each one once
per test run.
"""

import ast
import os
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

READ_THREADS = 8


def files_under(top: Path) -> list[Path]:
    return sorted(Path(base, name) for base, _, names in os.walk(top) for name in names)


@lru_cache(maxsize=None)
def _read(path: Path) -> bytes:
    return path.read_bytes()


def read_files(paths: Iterable[Path]) -> dict[Path, bytes]:
    paths = list(paths)
    with ThreadPoolExecutor(READ_THREADS) as pool:
        return dict(zip(paths, pool.map(_read, paths), strict=True))


def parse_files(
    paths: Iterable[Path], naming: tuple[bytes, ...] = (b"",)
) -> dict[Path, ast.Module]:
    """The syntax tree of each file that contains one of `naming`, by default all."""
    # Parsed on each call: trees kept alive cost pytest more in garbage collection at
    # exit than parsing them again does.
    return {
        path: ast.parse(source)
        for path, source in read_files(paths).items()
        if any(name in source for name in naming)
    }
