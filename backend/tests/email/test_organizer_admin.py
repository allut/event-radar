"""Admin notices for a new organizer submission or claim (#738): content,
outcome wording and escaping, read off the payload posted to Resend."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from app.email import organizer_admin

# 15:00 UTC in June is 18:00 in Tallinn.
STARTS_AT = datetime(2090, 6, 1, 15, 0, tzinfo=timezone.utc)


def payload(post) -> dict:
    post.assert_awaited_once()
    return post.call_args.kwargs["json"]


class TestSubmissionNotice:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("verified", "status", "subject_outcome", "body_outcome"),
        [
            (True, "published", "live", "Live"),
            (
                False,
                "classified",
                "waiting for approval",
                "Waiting for approval: the organizer is unverified",
            ),
            (True, "draft", "not live", "Not live (current status: draft)"),
            (True, "classified", "not live", "Not live (current status: classified)"),
        ],
    )
    async def test_reports_the_outcome(
        self,
        admin_notice_post,
        make_organizer,
        verified,
        status,
        subject_outcome,
        body_outcome,
    ):
        await organizer_admin.send_submission_notice(
            event_id=42,
            title="Jazz\n Night",
            starts_at=STARTS_AT,
            event_status=status,
            organizer=make_organizer(verified=verified, name="Acme"),
        )

        body = payload(admin_notice_post)
        assert body["to"] == ["owner@radar.example"]
        assert body["subject"] == f"New submission ({subject_outcome}): Jazz Night"
        for part in (body["html"], body["text"]):
            assert body_outcome in part
            assert "2090-06-01 18:00" in part
            assert "Acme (organizer@example.com)" in part
            assert "https://radar.example/admin/submissions" in part

    @pytest.mark.asyncio
    async def test_escapes_html_and_shows_a_nameless_organizer_by_email(
        self, admin_notice_post, make_organizer
    ):
        await organizer_admin.send_submission_notice(
            event_id=42,
            title="<b>Rave</b>",
            starts_at=STARTS_AT,
            event_status="published",
            organizer=make_organizer(verified=True, name=None),
        )

        body = payload(admin_notice_post)
        assert "&lt;b&gt;Rave&lt;/b&gt;" in body["html"]
        assert "<b>" not in body["html"]
        assert "Organizer: organizer@example.com\n" in body["text"]


def make_claim(**overrides) -> MagicMock:
    claim = MagicMock()
    claim.id = 7
    claim.kind = "publisher"
    claim.status = "pending"
    claim.verification_mechanism = "admin_review"
    claim.justification = None
    for key, value in overrides.items():
        setattr(claim, key, value)
    return claim


REVIEW = ("Action needed: claim to review", "Needs admin review")
PROOF = (
    "New claim (waiting for the organizer's proof)",
    "Waiting for the organizer's proof, nothing to do",
)
GRANTED = ("New claim (auto-granted)", "Auto-granted")


class TestClaimNotice:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("status", "mechanism", "expected", "queue"),
        [
            ("approved", "fienta_token", GRANTED, "?status=approved"),
            ("approved", "piletilevi_mailbox", GRANTED, "?status=approved"),
            ("pending", "admin_review", REVIEW, ""),
            ("pending", "piletilevi_mailbox", REVIEW, ""),
            ("pending", "fienta_token", PROOF, ""),
            ("pending", "dns_txt", PROOF, ""),
            ("pending", "piletilevi_promoter", PROOF, ""),
        ],
    )
    async def test_reports_the_outcome(
        self, admin_notice_post, make_organizer, status, mechanism, expected, queue
    ):
        await organizer_admin.send_claim_notice(
            make_claim(status=status, verification_mechanism=mechanism),
            "Jazz\n Night",
            make_organizer(name="Acme"),
        )

        subject, outcome = expected
        body = payload(admin_notice_post)
        assert body["to"] == ["owner@radar.example"]
        assert body["subject"] == f"{subject}: Jazz Night"
        assert f"Outcome: {outcome}\n" in body["text"]
        assert f"Open: https://radar.example/admin/claims{queue}\n" in body["text"]
        assert f"'https://radar.example/admin/claims{queue}'" in body["html"]
        assert "Claim kind: Publisher\n" in body["text"]
        assert f"Verification: {mechanism}\n" in body["text"]
        assert "Organizer: Acme (organizer@example.com)\n" in body["text"]
        assert "Justification" not in body["html"] + body["text"]

    @pytest.mark.asyncio
    async def test_escapes_title_name_and_justification(
        self, admin_notice_post, make_organizer
    ):
        await organizer_admin.send_claim_notice(
            make_claim(kind="series", justification="I run <i>it</i>"),
            "<b>Rave</b>",
            make_organizer(name="<u>Acme</u>"),
        )

        body = payload(admin_notice_post)
        for escaped in (
            "&lt;b&gt;Rave&lt;/b&gt;",
            "&lt;u&gt;Acme&lt;/u&gt;",
            "I run &lt;i&gt;it&lt;/i&gt;",
        ):
            assert escaped in body["html"]
        assert not any(tag in body["html"] for tag in ("<b>", "<u>", "<i>"))
        assert "Claim kind: Series\n" in body["text"]
        assert "Justification: I run <i>it</i>\n" in body["text"]
