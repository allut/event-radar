"""Real `httpx` responses for tests that read a body. A MagicMock response answers whatever it is told
to, so it hides an unread or unreadable body; `test_code_rules.py` refuses one."""

from collections.abc import AsyncIterator
from typing import Any

import httpx

REQUEST = httpx.Request("GET", "https://upstream.example/x")


def json_response(body: Any) -> httpx.Response:
    return httpx.Response(200, json=body, request=REQUEST)


def text_response(body: str) -> httpx.Response:
    return httpx.Response(200, text=body, request=REQUEST)


def http_status_error(
    status: int,
    headers: dict[str, str] | None = None,
    *,
    json: Any = None,
    text: str | None = None,
) -> httpx.HTTPStatusError:
    """What `raise_for_status()` raises for a response with this status and body."""
    response = httpx.Response(
        status, headers=headers, json=json, text=text, request=REQUEST
    )
    return httpx.HTTPStatusError(f"HTTP {status}", request=REQUEST, response=response)


def streamed_response(
    status: int, *chunks: bytes, headers: dict[str, str] | None = None
) -> httpx.Response:
    """A response whose body is still unread, as one off the wire is. httpx buffers a
    bytes, text or json body at once, which hides a read of an unread one (#674)."""

    async def body() -> AsyncIterator[bytes]:
        for chunk in chunks:
            yield chunk

    return httpx.Response(status, content=body(), headers=headers)
