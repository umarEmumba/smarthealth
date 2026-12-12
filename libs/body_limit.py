"""Shared request-body cap: 413 above `max_bytes` (T-04-22 embedder, RET-05 knowledge search).

Lifted unchanged in behaviour from the embedder so every service that takes a bounded JSON body
uses ONE implementation. `max_bytes` is a zero-argument callable read on every request, so a
setting patched in a test (or reloaded) takes effect without rebuilding the app.

A declared Content-Length over the cap is refused before a single body byte is read; a body with
no length (chunked) is counted as it streams and refused the moment it passes the cap, so an
oversized request never reaches JSON parsing; FastAPI's own 400 for an unreadable body is
rewritten to 413 when the cap was the cause. The 413 body is a fixed string and never echoes the
request.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TOO_LARGE_BODY = b'{"detail":"request body too large"}'


class _BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_bytes: Callable[[], int]) -> None:
        self.app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self._max_bytes()
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None:
            try:
                too_large = int(declared) > limit
            except ValueError:
                too_large = True
            if too_large:
                await self._reject(scope, receive, send)
                return

        seen = 0
        exceeded = False
        started = False

        async def counting_receive() -> Message:
            nonlocal seen, exceeded
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    exceeded = True
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            # FastAPI turns an error raised while reading the body into its own 400. When the
            # cap was the cause, that response is replaced by a 413 so the status is truthful.
            nonlocal started
            if exceeded:
                if message["type"] == "http.response.start" and not started:
                    started = True
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 413,
                            "headers": [
                                (b"content-type", b"application/json"),
                                (b"content-length", str(len(TOO_LARGE_BODY)).encode()),
                            ],
                        }
                    )
                elif message["type"] == "http.response.body" and started:
                    if not message.get("more_body", False):
                        await send(
                            {"type": "http.response.body", "body": TOO_LARGE_BODY, "more_body": False}
                        )
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _BodyTooLarge:
            if started:
                raise
            await self._reject(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(status_code=413, content={"detail": "request body too large"})
        await response(scope, receive, send)


__all__ = ["TOO_LARGE_BODY", "BodyLimitMiddleware"]
