"""HTML templates for emails (markup only — styling lives in styles.py).

Table-based layout with inlined styles so the card design (mirroring the
website) survives email clients that strip <style> blocks. All style values
are passed in as {s_*} placeholders sourced from app.email.styles.

EMAIL_DOCUMENT is the shared page shell (header/content/footer rows) used by
every email type; DIGEST_* and MAGIC_LINK_* templates fill its three slots.
"""

# {css} is inserted as a .format() *value*, so literal braces inside it are not
# reinterpreted as placeholders — only literal braces in this template string are.
EMAIL_DOCUMENT = """\
<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="{color_scheme}">
<meta name="supported-color-schemes" content="{color_scheme}">
<style>{css}</style></head>
<body class="e-page" style="{s_page}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="e-page" style="{s_page}">
<tr><td align="center">
<table role="presentation" class="container" width="600" cellpadding="0" cellspacing="0" border="0" style="{s_container}">
<tr><td class="pad" style="{s_header_pad}">
{header_html}
</td></tr>
<tr><td class="pad" style="{s_content_pad}">
{content_html}
</td></tr>
<tr><td class="pad e-footer" style="{s_footer}">
{footer_html}
</td></tr>
</table>
</td></tr>
</table>
</body></html>"""

# Dial brand mark above each header's eyebrow. alt="" so an image-blocking
# client shows the EVENT RADAR eyebrow text alone, with no broken-image noise.
EMAIL_BRAND_MARK = (
    '<img src="{src}" width="32" height="32" alt="" style="{s_brand_mark}">'
)

DIGEST_HEADER = """\
{brand_mark_html}
<p style="{s_eyebrow}">EVENT RADAR</p>
<h1 class="e-h1" style="{s_h1}">{subject_label}</h1>
<p class="e-date" style="{s_date}">{date_str}</p>
<table role="presentation" align="center" cellpadding="0" cellspacing="0" border="0" style="{s_feed_btn_wrap}"><tr><td>
<a href="{feed_url}" class="cta-btn" style="{s_feed_btn}">{open_feed_label}</a>
</td></tr></table>"""

DIGEST_FOOTER = """\
<a href="{unsubscribe_url}" class="e-footer-link" style="{s_footer_link}">{settings_label}</a>
&nbsp;·&nbsp; Event Radar, Tallinn"""

DIGEST_EMPTY_STATE = '<p class="e-body-text" style="{s_body_text}">{text}</p>'

MAGIC_LINK_HEADER = """\
{brand_mark_html}
<p style="{s_eyebrow}">EVENT RADAR</p>
<h1 class="e-h1" style="{s_h1}">{heading}</h1>"""

MAGIC_LINK_BODY = """\
<p class="e-body-text" style="{s_body_text}">{intro}</p>
<table role="presentation" align="center" cellpadding="0" cellspacing="0" border="0" style="{s_feed_btn_wrap}"><tr><td>
<a href="{verify_url}" class="cta-btn" style="{s_feed_btn}">{cta_label}</a>
</td></tr></table>
<p class="e-muted" style="{s_muted_note}">{ignore_note}</p>"""

# Account-security notice (no CTA) — identity_link.py's "Google sign-in linked".
ACCOUNT_NOTICE_BODY = """\
<p class="e-body-text" style="{s_body_text}">{intro}</p>
<p class="e-muted" style="{s_muted_note}">{note}</p>"""

EMAIL_FOOTER_BRAND = "Event Radar, Tallinn"

REPORT_OUTCOME_HEADER = """\
{brand_mark_html}
<p style="{s_eyebrow}">EVENT RADAR</p>
<h1 class="e-h1" style="{s_h1}">{heading}</h1>"""

REPORT_OUTCOME_BODY = """\
<p class="e-body-text" style="{s_body_text}">{intro}</p>
<p class="e-body-text" style="{s_body_text}">{note}</p>
<table role="presentation" align="center" cellpadding="0" cellspacing="0" border="0" style="{s_feed_btn_wrap}"><tr><td>
<a href="{event_url}" class="cta-btn" style="{s_feed_btn}">{cta_label}</a>
</td></tr></table>"""

CLAIM_RESOLUTION_HEADER = """\
{brand_mark_html}
<p style="{s_eyebrow}">EVENT RADAR</p>
<h1 class="e-h1" style="{s_h1}">{heading}</h1>"""

CLAIM_RESOLUTION_BODY = """\
<p class="e-body-text" style="{s_body_text}">{intro}</p>
<p class="e-body-text" style="{s_body_text}">{note}</p>
<table role="presentation" align="center" cellpadding="0" cellspacing="0" border="0" style="{s_feed_btn_wrap}"><tr><td>
<a href="{dashboard_url}" class="cta-btn" style="{s_feed_btn}">{cta_label}</a>
</td></tr></table>"""

EVENT_BLOCK = (
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="{s_card_wrap}">'
    "<tr><td>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="e-card" style="{s_card}">'
    "<tr><td>{image_html}</td></tr>"
    '<tr><td style="{s_body}">'
    '<p style="{s_meta}"><span style="{s_time}">{time_str}</span>{venue_html}{price_html}</p>'
    "<p>{title_link}</p>"
    "{bullets_html}"
    "</td></tr>"
    "{tickets_row_html}"
    "</table>"
    "</td></tr>"
    "</table>"
)

EVENT_IMAGE = '<a href="{event_href}"><img src="{image_url}" alt="{title}" width="600" style="{s_img}"></a>'

EVENT_IMAGE_BAND = (
    '<a href="{event_href}" style="text-decoration:none;"><table role="presentation" width="100%" '
    'cellpadding="0" cellspacing="0" border="0" class="e-band" style="{s_band}"><tr><td align="center">'
    '<p style="{s_band_diamond}">&#9670;</p>'
    '<p class="e-band-cat" style="{s_band_category}">{category}</p>'
    "</td></tr></table></a>"
)

EVENT_VENUE = ' <span class="e-venue" style="{s_venue}">&middot; {venue}</span>'
EVENT_PRICE_PILL = '<span class="e-price" style="{s_price_pill}">{price}</span>'
EVENT_TITLE_LINK = '<a href="{href}" class="event-title-link e-title" style="{s_title_link}">{title}</a>'
EVENT_BULLET = '<p class="e-bullet" style="{s_bullet_row}"><span style="{s_diamond}">&#9670;</span>{text}</p>'
EVENT_TICKETS_ROW = (
    '<tr><td class="e-ticket-row" style="{s_footer_row}">'
    '<a href="{href}" class="tickets-link" style="{s_tickets_link}">{label}</a>'
    "</td></tr>"
)

# The Sponsored slot in the digest (#611): a sharp-cornered, gold-tinted frame
# around the unchanged event block. "sponsor" avoids bare ad/ads hooks that
# content blockers hide.
DIGEST_SPONSORED_BLOCK = (
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="{s_sponsor_wrap}">'
    "<tr><td>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="e-sponsor" style="{s_sponsor}">'
    '<tr><td style="{s_sponsor_head}">'
    '<p class="e-sponsor-label" style="{s_sponsor_label}">{label}</p>'
    '<p class="e-muted" style="{s_sponsor_org}">{advertiser}</p>'
    "</td></tr>"
    '<tr><td style="{s_sponsor_body}">{event_block}</td></tr>'
    '<tr><td style="{s_sponsor_foot}">'
    '<p class="e-muted" style="{s_sponsor_note}">{explanation}</p>'
    '<p style="margin:0;"><a href="{stop_url}" class="e-footer-link" style="{s_sponsor_stop}">{stop_label}</a></p>'
    "</td></tr>"
    "</table>"
    "</td></tr>"
    "</table>"
)

CONTACT_HTML_BODY = "<p><strong>From:</strong> {name} ({email})</p><p>{message}</p>"
CONTACT_TEXT_BODY = "From: {name} ({email})\n\n{message}"
CONTACT_SUBJECT = "Contact form — {name}"
EMAIL_LINE_BREAK = "<br>"

REPORT_NOTIFY_SUBJECT = "New report — {title}"
REPORT_NOTIFY_SUBJECT_PROMOTED = "New report on a promoted event — {title}"
REPORT_NOTIFY_TEXT_BODY = (
    "Event: {title} ({event_href})\n"
    "Source: {source}\n"
    "Reason(s): {reason}\n"
    "Detail: {detail}\n"
    "Report count: {count}\n"
    "Illegal allegation: {is_illegal}\n"
    "Reporter: {reporter_email}\n\n"
    "Review in the admin console:\n{console_href}\n"
)

DIGEST_TIME_FORMAT = "%H:%M"
DIGEST_PRICE_SEPARATOR = " · "

REPORT_NOTIFY_EVENT_LINE = (
    "<p><strong>Event:</strong> {title} (<a href='{href}'>{href}</a>)</p>"
)
REPORT_NOTIFY_SOURCE_LINE = "<p><strong>Source:</strong> <a href='{url}'>{url}</a></p>"
REPORT_NOTIFY_REASON_LINE = "<p><strong>Reason(s):</strong> {reason}</p>"
REPORT_NOTIFY_DETAIL_LINE = "<p><strong>Detail:</strong> {detail}</p>"
REPORT_NOTIFY_COUNT_LINE = "<p><strong>Report count:</strong> {count}</p>"
REPORT_NOTIFY_ILLEGAL_LINE = "<p><strong>Illegal allegation:</strong> {is_illegal}</p>"
REPORT_NOTIFY_REPORTER_LINE = "<p><strong>Reporter:</strong> {email}</p>"
REPORT_NOTIFY_REVIEW_LINE = "<p><a href='{href}'>Review in the admin console</a></p>"


# Admin notice: a scheduled or live Promotion's event became restricted (#612).
PROMOTION_RESTRICTION_NOTIFY_SUBJECT = (
    "Promotion paused: {restriction} restriction — {title}"
)
PROMOTION_RESTRICTION_NOTIFY_HTML = (
    "<p>The event <strong>{title}</strong> was newly flagged with the Promotion "
    "restriction <strong>{restriction}</strong>. Its Promotion #{promotion_id} "
    "({start} to {end}) is paused until you clear it or end it early.</p>"
    "<p><a href='{href}'>Review in the admin console</a></p>"
)
PROMOTION_RESTRICTION_NOTIFY_TEXT = (
    "The event {title} was newly flagged with the Promotion restriction "
    "{restriction}. Its Promotion #{promotion_id} ({start} to {end}) is paused "
    "until you clear it or end it early.\n\nReview: {href}\n"
)

# Admin notice: a new Promotion request (#614).
PROMOTION_REQUEST_NOTIFY_SUBJECT = "New Promotion request: {title}"
PROMOTION_REQUEST_NOTIFY_HTML = (
    "<p>{organizer} requested a Promotion of <strong>{title}</strong> "
    "({start} to {end}) for {advertiser}.</p>"
    "<p><a href='{href}'>Review in the admin console</a></p>"
)
PROMOTION_REQUEST_NOTIFY_TEXT = (
    "{organizer} requested a Promotion of {title} ({start} to {end}) for "
    "{advertiser}.\n\nReview: {href}\n"
)
# Admin notices for card payments (#618, #619): one generic shape, the headline
# says what happened. Sent to the contact address with a deep link.
PROMOTION_PAYMENT_NOTIFY_SUBJECT = "[Event Radar] {headline}"
PROMOTION_PAYMENT_NOTIFY_HTML = "<p><strong>{headline}</strong></p><p>{detail}</p><p><a href='{href}'>Open in the admin console</a></p>"
PROMOTION_PAYMENT_NOTIFY_TEXT = "{headline}\n\n{detail}\n\nOpen: {href}\n"

# Admin notice: an organizer submitted an event (#738).
SUBMISSION_NOTIFY_SUBJECT = "New submission ({outcome}): {title}"
SUBMISSION_NOTIFY_HTML = (
    "<p><strong>Event:</strong> {title}</p>"
    "<p><strong>Starts:</strong> {starts_at} (Tallinn)</p>"
    "<p><strong>Organizer:</strong> {organizer}</p>"
    "<p><strong>Outcome:</strong> {outcome}</p>"
    "<p><a href='{href}'>Open in the admin console</a></p>"
)
SUBMISSION_NOTIFY_TEXT = (
    "Event: {title}\n"
    "Starts: {starts_at} (Tallinn)\n"
    "Organizer: {organizer}\n"
    "Outcome: {outcome}\n\n"
    "Open: {href}\n"
)
SUBMISSION_NOTIFY_SUBJECT_LIVE = "live"
SUBMISSION_NOTIFY_SUBJECT_WAITING = "waiting for approval"
SUBMISSION_NOTIFY_SUBJECT_NOT_LIVE = "not live"
SUBMISSION_NOTIFY_OUTCOME_LIVE = "Live"
SUBMISSION_NOTIFY_OUTCOME_WAITING = "Waiting for approval: the organizer is unverified"
SUBMISSION_NOTIFY_OUTCOME_NOT_LIVE = "Not live (current status: {status})"

# Admin notice: an organizer created a claim (#738). The subject says whether
# the admin has to act.
CLAIM_NOTIFY_SUBJECT = "{outcome}: {title}"
CLAIM_NOTIFY_HTML = (
    "<p><strong>Event:</strong> {title}</p>"
    "<p><strong>Claim kind:</strong> {kind}</p>"
    "<p><strong>Organizer:</strong> {organizer}</p>"
    "<p><strong>Verification:</strong> {mechanism}</p>"
    "{justification_line}"
    "<p><strong>Outcome:</strong> {outcome}</p>"
    "<p><a href='{href}'>Open in the admin console</a></p>"
)
CLAIM_NOTIFY_JUSTIFICATION_HTML = "<p><strong>Justification:</strong> {text}</p>"
CLAIM_NOTIFY_TEXT = (
    "Event: {title}\n"
    "Claim kind: {kind}\n"
    "Organizer: {organizer}\n"
    "Verification: {mechanism}\n"
    "{justification_line}"
    "Outcome: {outcome}\n\n"
    "Open: {href}\n"
)
CLAIM_NOTIFY_JUSTIFICATION_TEXT = "Justification: {text}\n"
CLAIM_NOTIFY_KIND_PUBLISHER = "Publisher"
CLAIM_NOTIFY_KIND_SERIES = "Series"
CLAIM_NOTIFY_SUBJECT_GRANTED = "New claim (auto-granted)"
CLAIM_NOTIFY_SUBJECT_REVIEW = "Action needed: claim to review"
CLAIM_NOTIFY_SUBJECT_PROOF = "New claim (waiting for the organizer's proof)"
CLAIM_NOTIFY_OUTCOME_GRANTED = "Auto-granted"
CLAIM_NOTIFY_OUTCOME_REVIEW = "Needs admin review"
CLAIM_NOTIFY_OUTCOME_PROOF = "Waiting for the organizer's proof, nothing to do"
