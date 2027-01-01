"""Claim resolution-outcome emails (#421) — one per lifecycle transition an
organizer's claim can land on: granted, declined (admin), expired
(automated-mechanism inactivity sweep), self-cancelled. Branded/i18n pattern
(EMAIL_DOCUMENT shell + styles.py/templates.py, t()/ti()), mirroring
app/email/report_reporter.py. Revoke is deliberately not covered here — see
app/routers/admin_claims.py::admin_revoke_claim's docstring: it's a distinct action
from decline and the spec only calls for an email on grant/decline/expiry.
"""

from __future__ import annotations

import html as html_lib

import httpx

from app.config import settings
from app._generated.shared_constants import CLAIM_EXPIRY_DAYS
from app.constants.core import ORGANIZER_DASHBOARD_PATH
from app.email.links import frontend_url
from app.email.resend import send_resend_email
from app.email.styles import get_email_styles
from app.email.templates import (
    OUTCOME_BODY,
)
from app.i18n import t, ti
from app.auth.utils import mask_email
from app.email.document import notice_document


def _target_label(event_title: str | None, locale: str) -> str:
    return event_title or t("email.claim_resolution.fallback_target", locale)


def _prepare_granted(
    event_title: str | None, note: str, locale: str
) -> tuple[str, str]:
    label = _target_label(event_title, locale)
    intro = ti("email.claim_granted.intro", locale, event_title=label)
    return intro, note.strip() or t("email.claim_granted.fallback_note", locale)


def _prepare_declined(
    event_title: str | None, note: str, locale: str
) -> tuple[str, str]:
    label = _target_label(event_title, locale)
    intro = ti("email.claim_declined.intro", locale, event_title=label)
    return intro, note.strip() or t("email.claim_declined.fallback_note", locale)


def _prepare_expired(
    event_title: str | None, locale: str, days: int
) -> tuple[str, str]:
    label = _target_label(event_title, locale)
    intro = ti("email.claim_expired.intro", locale, event_title=label, days=days)
    return intro, t("email.claim_expired.fallback_note", locale)


def _prepare_self_cancelled(event_title: str | None, locale: str) -> tuple[str, str]:
    label = _target_label(event_title, locale)
    intro = ti("email.claim_self_cancelled.intro", locale, event_title=label)
    return intro, t("email.claim_self_cancelled.fallback_note", locale)


def build_resolution_html(
    *, subject_key: str, intro: str, note: str, locale: str
) -> str:
    s = get_email_styles()
    dashboard_url = html_lib.escape(
        frontend_url(ORGANIZER_DASHBOARD_PATH, locale), quote=True
    )
    content_html = OUTCOME_BODY.format(
        s_body_text=s.s_body_text,
        intro=html_lib.escape(intro),
        note=html_lib.escape(note),
        s_feed_btn_wrap=s.s_feed_btn_wrap,
        href=dashboard_url,
        s_feed_btn=s.s_feed_btn,
        cta_label=t(f"{subject_key}.cta", locale),
    )
    return notice_document(t(f"{subject_key}.heading", locale), content_html)


def build_resolution_text(*, intro: str, note: str) -> str:
    return f"{intro}\n\n{note}"


async def send_resolution_email(
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
    http_client: httpx.AsyncClient | None,
    log_label: str,
) -> None:
    await send_resend_email(
        {
            "to": [to_email],
            "reply_to": settings.CONTACT_TO_ADDRESS,
            "subject": subject,
            "html": html_body,
            "text": text_body,
        },
        http_client=http_client,
        log_label=f"{log_label} email",
        log_ref=f"to={mask_email(to_email)}",
    )


async def _send_claim_outcome(
    outcome: str,
    to_email: str,
    intro: str,
    note: str,
    locale: str,
    http_client: httpx.AsyncClient | None,
) -> None:
    """``outcome`` names the i18n group: ``granted``, ``declined``, ``expired`` or
    ``self_cancelled``."""
    key = f"email.claim_{outcome}"
    await send_resolution_email(
        to_email,
        t(f"{key}.subject", locale),
        build_resolution_html(subject_key=key, intro=intro, note=note, locale=locale),
        build_resolution_text(intro=intro, note=note),
        http_client,
        f"claim-{outcome.replace('_', '-')}",
    )


async def send_claim_granted_email(
    to_email: str,
    event_title: str | None,
    note: str,
    locale: str,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    intro, resolved_note = _prepare_granted(event_title, note, locale)
    await _send_claim_outcome(
        "granted", to_email, intro, resolved_note, locale, http_client
    )


async def send_claim_declined_email(
    to_email: str,
    event_title: str | None,
    note: str,
    locale: str,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    intro, resolved_note = _prepare_declined(event_title, note, locale)
    await _send_claim_outcome(
        "declined", to_email, intro, resolved_note, locale, http_client
    )


async def send_claim_expired_email(
    to_email: str,
    event_title: str | None,
    locale: str,
    http_client: httpx.AsyncClient | None = None,
    days: int = CLAIM_EXPIRY_DAYS,
) -> None:
    """`days` is the window that actually fired — CLAIM_EXPIRY_DAYS for an
    automated-mechanism claim, or the caller's CLAIM_ADMIN_REVIEW_EXPIRY_DAYS
    for an admin_review/piletilevi_mailbox one (#430); defaults to
    CLAIM_EXPIRY_DAYS so existing non-expiry-sweep callers, if any, need no
    change."""
    intro, note = _prepare_expired(event_title, locale, days)
    await _send_claim_outcome("expired", to_email, intro, note, locale, http_client)


async def send_claim_self_cancelled_email(
    to_email: str,
    event_title: str | None,
    locale: str,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    intro, note = _prepare_self_cancelled(event_title, locale)
    await _send_claim_outcome(
        "self_cancelled", to_email, intro, note, locale, http_client
    )
