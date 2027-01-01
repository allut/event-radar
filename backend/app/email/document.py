"""The page shell every branded email shares: header, content and footer rows."""

import html as html_lib

from app.email.brand import brand_mark_html
from app.email.styles import get_email_styles
from app.email.templates import EMAIL_DOCUMENT, EMAIL_FOOTER_BRAND, EMAIL_HEADER


def email_document(header_html: str, content_html: str, footer_html: str) -> str:
    s = get_email_styles()
    return EMAIL_DOCUMENT.format(
        css=s.css,
        color_scheme=s.color_scheme,
        s_page=s.s_page,
        s_container=s.s_container,
        s_header_pad=s.s_header_pad,
        header_html=header_html,
        s_content_pad=s.s_content_pad,
        content_html=content_html,
        s_footer=s.s_footer,
        footer_html=footer_html,
    )


def notice_document(heading: str, content_html: str) -> str:
    """A one-message email: a plain heading above, the brand line below."""
    s = get_email_styles()
    header_html = EMAIL_HEADER.format(
        brand_mark_html=brand_mark_html(s),
        s_eyebrow=s.s_eyebrow,
        s_h1=s.s_h1,
        heading=html_lib.escape(heading),
    )
    return email_document(header_html, content_html, EMAIL_FOOTER_BRAND)
