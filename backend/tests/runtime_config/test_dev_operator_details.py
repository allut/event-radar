"""The opt-in dev script that fills the Operator details with fake values."""

import pytest
from sqlalchemy import select

from app.models.audit import AdminAction
from app.runtime_config.registry import RUNTIME_VALUES
from app.runtime_config.store import runtime_value
from scripts import dev_operator_details as script

OPERATOR_KEYS = [k for k in RUNTIME_VALUES if k.startswith("operator.")]
LOCAL = "postgresql+asyncpg://eventradar:pw@db:5432/eventradar"


async def _audit_actions(db) -> list[str]:
    rows = await db.scalars(
        select(AdminAction.action)
        .where(AdminAction.target.in_(OPERATOR_KEYS))
        .order_by(AdminAction.id)
    )
    return list(rows.all())


async def test_fill_supplies_every_operator_detail_and_clear_removes_them(db):
    await script.fill(db)
    assert runtime_value("operator.name") == "Näidis OÜ"
    assert runtime_value("operator.registry_code") == "00000000"
    assert all(runtime_value(key) for key in OPERATOR_KEYS)
    assert await _audit_actions(db) == ["runtime_value.set"] * len(OPERATOR_KEYS)

    await script.fill(db)  # a second run overwrites

    await script.clear(db)
    assert [runtime_value(key) for key in OPERATOR_KEYS] == [None] * len(OPERATOR_KEYS)
    actions = await _audit_actions(db)
    assert actions[-len(OPERATOR_KEYS) :] == ["runtime_value.reset"] * len(
        OPERATOR_KEYS
    )

    await script.clear(db)  # nothing left to remove
    assert await _audit_actions(db) == actions


@pytest.mark.parametrize("url", [LOCAL, LOCAL.replace("@db:", "@localhost:")])
def test_accepts_the_local_dev_database(url):
    assert script.is_local_dev_database(url)


@pytest.mark.parametrize(
    "url",
    [
        LOCAL.replace("@db:", "@ep-x.eu-central-1.aws.neon.tech:"),
        LOCAL + "_test",
        "",
    ],
)
async def test_refuses_any_other_database(url, monkeypatch):
    from app.config import settings

    assert not script.is_local_dev_database(url)
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    with pytest.raises(SystemExit, match="Refusing"):
        await script.main(remove=False)
