"""Tests for app.email.digest.send_digest_email — no-key, success, error paths."""

from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.email import digest
from app.email.digest import send_digest_email


def _patch_client(monkeypatch):
    @asynccontextmanager
    async def _ctx(*args, **kwargs):
        yield MagicMock()

    monkeypatch.setattr(digest.httpx, "AsyncClient", MagicMock(side_effect=_ctx))


@pytest.mark.asyncio
async def test_no_api_key_skips_send(monkeypatch, make_event):
    monkeypatch.setattr(digest.settings, "RESEND_API_KEY", "")
    post = AsyncMock()
    monkeypatch.setattr(digest, "http_post", post)

    await send_digest_email("u@example.com", "en", [make_event()], date(2026, 7, 21), 1)

    post.assert_not_awaited()


@pytest.mark.asyncio
async def test_success_calls_http_post(monkeypatch, make_event):
    monkeypatch.setattr(digest.settings, "RESEND_API_KEY", "re_key")
    monkeypatch.setattr(digest.settings, "RESEND_FROM_ADDRESS", "d@radar.example")
    monkeypatch.setattr(digest.settings, "FRONTEND_URL", "https://app.radar.example")
    _patch_client(monkeypatch)
    post = AsyncMock()
    monkeypatch.setattr(digest, "http_post", post)

    await send_digest_email(
        "u@example.com",
        "en",
        [make_event(why_go=["a", "b", "c"])],
        date(2026, 7, 21),
        7,
    )

    post.assert_awaited_once()
    _args, kwargs = post.call_args
    body = kwargs["json_body"]
    assert body["from"] == "d@radar.example"
    assert body["to"] == ["u@example.com"]
    assert body["subject"]
    assert body["html"]
    assert "app.radar.example/en/unsubscribe?token=" in body["html"]
    [mark] = body["attachments"]
    assert mark["content_id"] == "event-radar-mark"
    headers = body["headers"]
    assert headers["List-Unsubscribe"].startswith("<")
    assert "/email/unsubscribe?token=" in headers["List-Unsubscribe"]
    assert headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


@pytest.mark.asyncio
async def test_http_error_raises_runtime_error(monkeypatch, make_event):
    monkeypatch.setattr(digest.settings, "RESEND_API_KEY", "re_key")
    _patch_client(monkeypatch)

    resp = MagicMock(status_code=422, text="bad")
    err = httpx.HTTPStatusError("boom", request=MagicMock(), response=resp)
    monkeypatch.setattr(digest, "http_post", AsyncMock(side_effect=err))

    with pytest.raises(RuntimeError, match="Resend returned 422"):
        await send_digest_email(
            "u@example.com", "en", [make_event()], date(2026, 7, 21), 1
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "prefix"), [("et", ""), ("en", "/en"), ("ru", "/ru")]
)
async def test_unsubscribe_link_carries_locale_prefix(
    monkeypatch, make_event, locale, prefix
):
    # #499 — the in-body unsubscribe link opens the recipient's locale; the
    # List-Unsubscribe header (backend one-click endpoint) stays unprefixed.
    monkeypatch.setattr(digest.settings, "RESEND_API_KEY", "re_key")
    monkeypatch.setattr(digest.settings, "FRONTEND_URL", "https://app.radar.example")
    monkeypatch.setattr(digest.settings, "BACKEND_URL", "https://api.radar.example")
    _patch_client(monkeypatch)
    post = AsyncMock()
    monkeypatch.setattr(digest, "http_post", post)

    await send_digest_email(
        "u@example.com", locale, [make_event()], date(2026, 7, 21), 7
    )

    body = post.call_args.kwargs["json_body"]
    assert f'href="https://app.radar.example{prefix}/unsubscribe?token=' in body["html"]
    assert body["headers"]["List-Unsubscribe"].startswith(
        "<https://api.radar.example/email/unsubscribe?token="
    )
