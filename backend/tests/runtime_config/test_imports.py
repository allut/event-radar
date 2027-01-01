"""Runtime config loads before the code that reads it, so it can't import that code."""

import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]

# Packages and modules that never read a runtime value. Move what the registry
# needs into one that qualifies, the way app/ingestion/catalog.py was.
READS_NO_RUNTIME_VALUE = (
    "app._generated",
    "app.config",
    "app.constants",
    "app.db",
    "app.ingestion.catalog",
    "app.ingestion.site_config",
    "app.models",
    "app.runtime_config",
)


def _allowed(module: str) -> bool:
    return module in {"app", "app.ingestion"} or any(
        module == name or module.startswith(f"{name}.")
        for name in READS_NO_RUNTIME_VALUE
    )


def test_runtime_config_imports_nothing_that_reads_a_runtime_value() -> None:
    """An adapter, prompt or ranking module that reads one would otherwise import
    itself in a circle, and the app would not start."""
    loaded = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, app.runtime_config.store; "
            "print(*(m for m in sys.modules if m.split('.')[0] == 'app'))",
        ],
        cwd=BACKEND,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert "app.runtime_config.store" in loaded
    assert [m for m in loaded if not _allowed(m)] == []
