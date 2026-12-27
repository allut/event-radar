"""Every maintenance script sees the same runtime values as the app."""

from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

# Neither reads a runtime value nor opens the app's database.
EXEMPT = {
    "admin_totp_enroll.py",  # prints a new secret, imports nothing from app
    "llm_calls_stats.py",  # reads production through its own read-only URL
}


@pytest.mark.parametrize(
    "script",
    sorted(p for p in SCRIPTS.glob("[!_]*.py") if p.name not in EXEMPT),
    ids=lambda p: p.name,
)
def test_script_loads_runtime_config(script: Path):
    assert "await load_runtime_config()" in script.read_text(encoding="utf-8")
