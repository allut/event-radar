"""The admin gets one email per created submission or claim (#738), read off
what each entry point posts to Resend."""

import logging
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException

from app.auth.tokens import generate_organizer_claim_link_token
from app.claims.verification import VerificationResult
from app.constants.ingestion import SOURCE_SLUG_PILETILEVI
from app.constants.log_events import LOG_EVENT_EMAIL_SEND_FAILED
from app.constants.organizer import ORGANIZER_DAILY_SUBMISSION_CAP
from app.routers.organizer_claims import (
    ClaimLinkVerifyBody,
    CreateClaimBody,
    create_own_claim,
    verify_claim_link,
)
from app.routers.organizer_events import SubmitEventBody, submit_event
from tests.claims.conftest import fake_event_source


def admin_emails(post) -> list[dict]:
    return [
        call.kwargs["json"]
        for call in post.await_args_list
        if call.kwargs["json"]["to"] == ["owner@radar.example"]
    ]


def send_failures(caplog) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if getattr(r, "event", None) == LOG_EVENT_EMAIL_SEND_FAILED
    ]


class TestSubmissionNotice:
    @pytest.fixture
    def submit(self, mock_db, make_request, make_organizer, make_event):
        async def _submit(
            *,
            submitted_today: int = 0,
            verified: bool = True,
            classify_ok: bool = True,
            final_status: str = "published",
            **body,
        ) -> dict:
            event = make_event(event_id=42, title="Jazz Night", status="draft")
            mock_db.scalar.side_effect = [
                submitted_today,
                MagicMock(id=1, slug="user_submission"),
                final_status,
            ]

            async def expire_event(*args, **kwargs) -> dict:
                # publish_pending()'s bulk UPDATE expires the event, so a later
                # attribute read fails under the async session.
                del event.title_orig, event.starts_at
                return {"published": 1}

            router = "app.routers.organizer_events"
            with ExitStack() as stack:
                for target, mock in (
                    ("insert_normalized_event", AsyncMock(return_value=event)),
                    ("classify_event", AsyncMock(return_value=classify_ok)),
                    ("publish_pending", AsyncMock(side_effect=expire_event)),
                ):
                    stack.enter_context(patch(f"{router}.{target}", mock))
                return await submit_event(
                    SubmitEventBody(
                        title="Jazz Night",
                        starts_at="2090-06-01T18:00:00+03:00",
                        **body,
                    ),
                    make_request(method="POST", path="/organizer/events"),
                    make_organizer(organizer_id=5, verified=verified),
                    mock_db,
                )

        return _submit

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("setup", "subject"),
        [
            ({}, "New submission (live): Jazz Night"),
            (
                {"verified": False, "final_status": "classified"},
                "New submission (waiting for approval): Jazz Night",
            ),
            (
                {"classify_ok": False, "final_status": "draft"},
                "New submission (not live): Jazz Night",
            ),
            # Classified, but the publish gate rejected it.
            (
                {"final_status": "classified"},
                "New submission (not live): Jazz Night",
            ),
        ],
    )
    async def test_sends_one_email_with_the_outcome(
        self, admin_notice_post, submit, setup, subject
    ):
        await submit(**setup)

        assert [e["subject"] for e in admin_emails(admin_notice_post)] == [subject]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "setup",
        [
            {"submitted_today": ORGANIZER_DAILY_SUBMISSION_CAP},
            {"image_url": "https://evil.example.com/tracker.png"},
        ],
    )
    async def test_rejected_submission_sends_none(
        self, admin_notice_post, submit, setup
    ):
        with pytest.raises(HTTPException):
            await submit(**setup)

        admin_notice_post.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_failed_send_keeps_the_submission_and_is_logged(
        self, admin_notice_post, submit, caplog
    ):
        admin_notice_post.side_effect = httpx.ConnectError("boom")

        result = await submit()

        assert result["id"] == 42
        assert result["status"] == "published"
        assert len(send_failures(caplog)) == 1


class TestClaimNotice:
    @pytest.fixture(params=["signed_in", "magic_link"])
    def claim(self, request, mock_db, make_request, make_organizer, make_event):
        """Create a claim through either entry point, down to create_claim()."""

        async def _claim(
            *,
            mechanism: str = "fienta_token",
            outcome: str = "unproven",
            approved_claim_id: int | None = None,
            own_pending: MagicMock | None = None,
        ) -> dict:
            organizer = make_organizer(organizer_id=5)
            event = make_event(event_id=10, title="Jazz Night")
            # create_claim's scalar order: daily count, event source, approved
            # claim on the target, own pending claim on the target.
            mock_db.scalar.side_effect = [
                0,
                fake_event_source(publisher_id=99),
                approved_claim_id,
                own_pending,
            ]
            with patch(
                "app.claims.lifecycle.verify_fienta_publisher_claim",
                AsyncMock(return_value=VerificationResult(mechanism, outcome)),
            ):
                if request.param == "signed_in":
                    mock_db.get.side_effect = [event]
                    return await create_own_claim(
                        CreateClaimBody(event_id=10),
                        make_request(method="POST", path="/organizer/claims"),
                        MagicMock(),
                        organizer,
                        mock_db,
                    )
                mock_db.get.side_effect = [organizer, event]
                mock_db.execute.return_value.fetchone.return_value = (5,)
                token, _, _ = generate_organizer_claim_link_token(5, 10)
                result = await verify_claim_link(
                    make_request(method="POST", path="/organizer/claims/verify-link"),
                    ClaimLinkVerifyBody(token=token),
                    MagicMock(),
                    mock_db,
                )
                return result["claim"]

        return _claim

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("mechanism", "outcome", "subject"),
        [
            ("fienta_token", "auto_grant", "New claim (auto-granted): Jazz Night"),
            ("admin_review", "unproven", "Action needed: claim to review: Jazz Night"),
            (
                "fienta_token",
                "unproven",
                "New claim (waiting for the organizer's proof): Jazz Night",
            ),
        ],
    )
    async def test_new_claim_sends_one_email(
        self, admin_notice_post, claim, mechanism, outcome, subject
    ):
        await claim(mechanism=mechanism, outcome=outcome)

        assert [e["subject"] for e in admin_emails(admin_notice_post)] == [subject]

    @pytest.mark.asyncio
    async def test_reclaiming_an_own_pending_target_sends_none(
        self, admin_notice_post, claim
    ):
        await claim(own_pending=MagicMock(id=3, status="pending"))

        admin_notice_post.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_refused_claim_sends_none(self, admin_notice_post, claim):
        with pytest.raises(HTTPException):
            await claim(approved_claim_id=3)

        admin_notice_post.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_failed_send_keeps_the_claim_and_is_logged(
        self, admin_notice_post, claim, caplog
    ):
        admin_notice_post.side_effect = httpx.ConnectError("boom")

        result = await claim()

        assert result["status"] == "pending"
        assert len(send_failures(caplog)) == 1


@pytest.mark.asyncio
async def test_series_claim_notice_carries_the_justification(
    admin_notice_post, mock_db, make_request, make_organizer, make_event
):
    mock_db.get.return_value = make_event(event_id=10, title="Jazz Night")
    source = fake_event_source(publisher_id=None, source_slug=SOURCE_SLUG_PILETILEVI)
    mock_db.scalar.side_effect = [0, source, None, None]

    with patch(
        "app.claims.target_resolution.http_get_stored_url",
        AsyncMock(side_effect=httpx.HTTPError("boom")),
    ):
        await create_own_claim(
            CreateClaimBody(event_id=10, justification="I run it"),
            make_request(method="POST", path="/organizer/claims"),
            MagicMock(),
            make_organizer(organizer_id=5),
            mock_db,
        )

    [email] = admin_emails(admin_notice_post)
    assert email["subject"] == "Action needed: claim to review: Jazz Night"
    assert "Claim kind: Series\n" in email["text"]
    assert "Justification: I run it\n" in email["text"]
