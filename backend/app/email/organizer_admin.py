"""Admin notices for a new organizer submission or claim (#738), sent to the
contact address with a link to the matching admin queue. A single attempt via
send_resend_email; the caller catches and logs a failure."""

import html
from datetime import datetime

from app._generated.shared_constants import CLAIM_KIND_PUBLISHER, CLAIM_STATUS_APPROVED
from app.config import settings
from app.constants.claims import CLAIM_AUTOMATED_VERIFICATION_MECHANISMS
from app.constants.core import ADMIN_CLAIMS_PATH, ADMIN_SUBMISSIONS_PATH, TALLINN_TZ
from app.constants.email import ADMIN_NOTICE_DATETIME_FORMAT
from app.constants.events import EVENT_STATUS_PUBLISHED
from app.email.resend import send_resend_email
from app.email.templates import (
    CLAIM_NOTIFY_HTML,
    CLAIM_NOTIFY_JUSTIFICATION_HTML,
    CLAIM_NOTIFY_JUSTIFICATION_TEXT,
    CLAIM_NOTIFY_KIND_PUBLISHER,
    CLAIM_NOTIFY_KIND_SERIES,
    CLAIM_NOTIFY_OUTCOME_GRANTED,
    CLAIM_NOTIFY_OUTCOME_PROOF,
    CLAIM_NOTIFY_OUTCOME_REVIEW,
    CLAIM_NOTIFY_SUBJECT,
    CLAIM_NOTIFY_SUBJECT_GRANTED,
    CLAIM_NOTIFY_SUBJECT_PROOF,
    CLAIM_NOTIFY_SUBJECT_REVIEW,
    CLAIM_NOTIFY_TEXT,
    SUBMISSION_NOTIFY_HTML,
    SUBMISSION_NOTIFY_OUTCOME_LIVE,
    SUBMISSION_NOTIFY_OUTCOME_NOT_LIVE,
    SUBMISSION_NOTIFY_OUTCOME_WAITING,
    SUBMISSION_NOTIFY_SUBJECT,
    SUBMISSION_NOTIFY_SUBJECT_LIVE,
    SUBMISSION_NOTIFY_SUBJECT_NOT_LIVE,
    SUBMISSION_NOTIFY_SUBJECT_WAITING,
    SUBMISSION_NOTIFY_TEXT,
)
from app.models.claims import Claim
from app.models.organizers import Organizer


def _organizer_label(organizer: Organizer) -> str:
    if organizer.name:
        return f"{organizer.name} ({organizer.email})"
    return organizer.email


def _submission_outcome(
    event_status: str | None, organizer_verified: bool
) -> tuple[str, str]:
    """(subject wording, body wording)."""
    if event_status == EVENT_STATUS_PUBLISHED:
        return SUBMISSION_NOTIFY_SUBJECT_LIVE, SUBMISSION_NOTIFY_OUTCOME_LIVE
    if not organizer_verified:
        return SUBMISSION_NOTIFY_SUBJECT_WAITING, SUBMISSION_NOTIFY_OUTCOME_WAITING
    return (
        SUBMISSION_NOTIFY_SUBJECT_NOT_LIVE,
        SUBMISSION_NOTIFY_OUTCOME_NOT_LIVE.format(status=event_status),
    )


async def send_submission_notice(
    *,
    event_id: int,
    title: str,
    starts_at: datetime,
    event_status: str | None,
    organizer: Organizer,
) -> None:
    """Takes plain event values, not the Event: publish_pending() may have
    expired it by the time the caller sends."""
    title = " ".join(title.split())
    subject_outcome, outcome = _submission_outcome(event_status, organizer.verified)
    href = f"{settings.FRONTEND_URL}{ADMIN_SUBMISSIONS_PATH}"
    fields = {
        "title": title,
        "starts_at": starts_at.astimezone(TALLINN_TZ).strftime(
            ADMIN_NOTICE_DATETIME_FORMAT
        ),
        "organizer": _organizer_label(organizer),
        "outcome": outcome,
    }
    escaped = {k: html.escape(v) for k, v in fields.items()}
    await send_resend_email(
        {
            "to": [settings.CONTACT_TO_ADDRESS],
            "subject": SUBMISSION_NOTIFY_SUBJECT.format(
                outcome=subject_outcome, title=title
            ),
            "html": SUBMISSION_NOTIFY_HTML.format(**escaped, href=href),
            "text": SUBMISSION_NOTIFY_TEXT.format(**fields, href=href),
        },
        log_label="submission notice",
        log_ref=f"event_id={event_id}",
    )


def _claim_outcome(claim: Claim) -> tuple[str, str]:
    """(subject wording, body wording). A pending claim's mechanism says who
    acts next: the organizer for an automated one, the admin for the rest."""
    if claim.status == CLAIM_STATUS_APPROVED:
        return CLAIM_NOTIFY_SUBJECT_GRANTED, CLAIM_NOTIFY_OUTCOME_GRANTED
    if claim.verification_mechanism in CLAIM_AUTOMATED_VERIFICATION_MECHANISMS:
        return CLAIM_NOTIFY_SUBJECT_PROOF, CLAIM_NOTIFY_OUTCOME_PROOF
    return CLAIM_NOTIFY_SUBJECT_REVIEW, CLAIM_NOTIFY_OUTCOME_REVIEW


async def send_claim_notice(claim: Claim, title: str, organizer: Organizer) -> None:
    title = " ".join(title.split())
    subject_outcome, outcome = _claim_outcome(claim)
    href = f"{settings.FRONTEND_URL}{ADMIN_CLAIMS_PATH}"
    if claim.status == CLAIM_STATUS_APPROVED:
        href = f"{href}?status={CLAIM_STATUS_APPROVED}"
    fields = {
        "title": title,
        "kind": (
            CLAIM_NOTIFY_KIND_PUBLISHER
            if claim.kind == CLAIM_KIND_PUBLISHER
            else CLAIM_NOTIFY_KIND_SERIES
        ),
        "organizer": _organizer_label(organizer),
        "mechanism": claim.verification_mechanism or "-",
        "outcome": outcome,
    }
    escaped = {k: html.escape(v) for k, v in fields.items()}
    justification_html = justification_text = ""
    if claim.justification:
        justification_html = CLAIM_NOTIFY_JUSTIFICATION_HTML.format(
            text=html.escape(claim.justification)
        )
        justification_text = CLAIM_NOTIFY_JUSTIFICATION_TEXT.format(
            text=claim.justification
        )
    await send_resend_email(
        {
            "to": [settings.CONTACT_TO_ADDRESS],
            "subject": CLAIM_NOTIFY_SUBJECT.format(
                outcome=subject_outcome, title=title
            ),
            "html": CLAIM_NOTIFY_HTML.format(
                **escaped, justification_line=justification_html, href=href
            ),
            "text": CLAIM_NOTIFY_TEXT.format(
                **fields, justification_line=justification_text, href=href
            ),
        },
        log_label="claim notice",
        log_ref=f"claim_id={claim.id}",
    )
