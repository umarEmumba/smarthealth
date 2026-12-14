"""Raw ASGI driver for streaming responses (Phase 10, 10-01).

`httpx.ASGITransport` collects the whole response body before it returns, so it cannot show
that a frame leaves the app before the answer is complete. This driver runs the ASGI app in a
task and exposes each `http.response.body` payload at the moment the app sends it.

`parse_sse` turns a finished body into `(event name, data)` pairs.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any


class AsgiStream:
    def __init__(self, task: asyncio.Task[None], queue: asyncio.Queue[dict[str, Any]], disconnected: asyncio.Event) -> None:
        self._task = task
        self._queue = queue
        self._disconnected = disconnected
        self._done = False
        self.status: int = 0
        self.headers: list[tuple[str, str]] = []

    async def _start(self) -> None:
        message = await self._next_message()
        if message is None:
            raise RuntimeError("the app finished without sending a response")
        if message["type"] != "http.response.start":
            raise RuntimeError(f"unexpected first ASGI message: {message['type']}")
        self.status = message["status"]
        self.headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in message.get("headers", [])]

    async def _next_message(self) -> dict[str, Any] | None:
        """The next message the app sent, or None once the app has finished and the queue is drained."""
        if self._done:
            return None
        getter = asyncio.ensure_future(self._queue.get())
        waiter = asyncio.ensure_future(asyncio.shield(self._task))
        try:
            await asyncio.wait({getter, waiter}, return_when=asyncio.FIRST_COMPLETED)
            if getter.done():
                return getter.result()
            # The app finished; drain anything it queued right before returning.
            getter.cancel()
            if not self._queue.empty():
                return self._queue.get_nowait()
            self._done = True
            waiter.result()  # re-raise an app exception
            return None
        finally:
            for fut in (getter, waiter):
                if not fut.done():
                    fut.cancel()

    def header(self, name: str) -> str | None:
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return None

    async def chunks(self) -> AsyncIterator[bytes]:
        """Each body payload, yielded when the app sends it, until the final (more_body false) message."""
        while True:
            message = await self._next_message()
            if message is None:
                return
            if message["type"] != "http.response.body":
                continue
            body = message.get("body", b"")
            if body:
                yield body
            if not message.get("more_body", False):
                return

    async def read_all(self) -> bytes:
        return b"".join([chunk async for chunk in self.chunks()])

    async def disconnect(self) -> None:
        self._disconnected.set()

    async def aclose(self) -> None:
        self._disconnected.set()
        if not self._task.done():
            self._task.cancel()
        try:
            await self._task
        except (asyncio.CancelledError, Exception):
            pass


async def open_asgi_stream(
    app: Any,
    *,
    method: str = "POST",
    path: str,
    headers: list[tuple[str, str]] | dict[str, str] | None = None,
    body: bytes = b"",
    client: tuple[str, int] = ("203.0.113.7", 5000),
) -> AsgiStream:
    """Start `app` on one request and return once the response head (status, headers) has been sent."""
    raw_path, _, query = path.partition("?")
    header_items = list(headers.items()) if isinstance(headers, dict) else list(headers or [])
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in header_items]
    if not any(k == b"content-length" for k, _ in raw_headers):
        raw_headers.append((b"content-length", str(len(body)).encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": raw_path,
        "raw_path": raw_path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": raw_headers,
        "client": client,
        "server": ("testserver", 80),
    }

    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    disconnected = asyncio.Event()
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        await queue.put(message)

    task = asyncio.ensure_future(app(scope, receive, send))
    stream = AsgiStream(task, queue, disconnected)
    try:
        await stream._start()
    except BaseException:
        await stream.aclose()
        raise
    return stream


def parse_sse(body: bytes) -> list[tuple[str, dict[str, Any]]]:
    """Split on blank lines; read the `event:` name and the single `data:` JSON line; skip `:` comments."""
    events: list[tuple[str, dict[str, Any]]] = []
    for block in body.decode("utf-8").split("\n\n"):
        name: str | None = None
        data: str | None = None
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                name = value
            elif field == "data":
                data = value
        if name is None and data is None:
            continue
        if name is None or data is None:
            raise ValueError("malformed SSE frame")
        events.append((name, json.loads(data)))
    return events
