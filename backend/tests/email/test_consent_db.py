"""Email ad consent against real Postgres: wording reset and cascade delete."""

import pytest
from sqlalchemy import select

from app.constants.email import EMAIL_AD_CONSENT_WORDING_VERSION
from app.email.consent import log_account_deletion, reset_consent_for_wording_change
from app.models.promotions import EmailAdConsentLog
from app.models.users import User


def _user(email: str, version: int | None, consent: bool = True) -> User:
    return User(
        email=email,
        locale="ru",
        email_digest_opt_in=True,
        email_ad_consent=consent,
        email_ad_consent_version=version,
    )


@pytest.mark.asyncio
async def test_wording_reset_only_touches_stale_consenters(db) -> None:
    stale = _user("stale-610@example.test", EMAIL_AD_CONSENT_WORDING_VERSION + 1)
    current = _user("current-610@example.test", EMAIL_AD_CONSENT_WORDING_VERSION)
    off = _user("off-610@example.test", None, consent=False)
    db.add_all([stale, current, off])
    await db.flush()
    stale_id, current_id = stale.id, current.id

    assert await reset_consent_for_wording_change(db) >= 1
    await db.refresh(stale)
    await db.refresh(current)
    assert stale.email_ad_consent is False
    assert current.email_ad_consent is True
    rows = (
        await db.scalars(
            select(EmailAdConsentLog).where(EmailAdConsentLog.user_id == stale_id)
        )
    ).all()
    assert [(r.granted, r.source, r.locale) for r in rows] == [
        (False, "wording_change", "ru")
    ]
    assert rows[0].wording_version == EMAIL_AD_CONSENT_WORDING_VERSION + 1
    assert (
        await db.scalar(
            select(EmailAdConsentLog).where(EmailAdConsentLog.user_id == current_id)
        )
        is None
    )


@pytest.mark.asyncio
async def test_account_deletion_logs_then_log_goes_with_the_account(db) -> None:
    user = _user("gone-610@example.test", EMAIL_AD_CONSENT_WORDING_VERSION)
    db.add(user)
    await db.flush()
    uid = user.id
    assert log_account_deletion(user, db) is True
    await db.flush()
    logged = await db.scalar(
        select(EmailAdConsentLog).where(EmailAdConsentLog.user_id == uid)
    )
    assert logged is not None and logged.source == "account_deletion"
    await db.delete(user)
    await db.flush()
    db.expunge_all()
    assert (
        await db.scalar(
            select(EmailAdConsentLog).where(EmailAdConsentLog.user_id == uid)
        )
    ) is None
