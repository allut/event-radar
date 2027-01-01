"""Magic-link sign-in email — HTML/text build (styling matches the digest)."""

from __future__ import annotations

import html as html_lib

from app.email.document import notice_document
from app.email.styles import get_email_styles
from app.email.templates import (
    MAGIC_LINK_BODY,
)
from app.i18n import t, ti


def build_magic_link_html(
    verify_url: str,
    ttl_minutes: int,
    locale: str,
) -> str:
    s = get_email_styles()
    safe_verify_url = html_lib.escape(verify_url, quote=True)

    content_html = MAGIC_LINK_BODY.format(
        s_body_text=s.s_body_text,
        intro=ti("email.magic_link.intro", locale, ttl_minutes=ttl_minutes),
        s_feed_btn_wrap=s.s_feed_btn_wrap,
        verify_url=safe_verify_url,
        s_feed_btn=s.s_feed_btn,
        cta_label=t("email.magic_link.cta", locale),
        s_muted_note=s.s_muted_note,
        ignore_note=t("email.magic_link.ignore_note", locale),
    )

    return notice_document(t("email.magic_link.heading", locale), content_html)


def build_magic_link_text(verify_url: str, ttl_minutes: int, locale: str) -> str:
    intro = ti("email.magic_link.intro", locale, ttl_minutes=ttl_minutes)
    ignore_note = t("email.magic_link.ignore_note", locale)
    return f"{intro}\n\n{verify_url}\n\n{ignore_note}"
