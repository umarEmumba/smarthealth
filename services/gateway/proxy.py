"""Thin reverse proxy: forward one request to one upstream, unchanged.

Guarantees (D-07, STRIDE T-01.1-12/13):
  * One route -> one service. No fan-out, no aggregation, no enrichment, no
    rewriting of the upstream body: status, body bytes and headers (minus
    hop-by-hop ones) come back exactly as the owning service produced them.
  * The upstream URL is built from the RAW request path (`scope["raw_path"]`),
    so percent-encoding is preserved end to end — an encoded `?` can never turn
    into a query string and an encoded `/` can never become a path separator.
  * Hop-by-hop headers, and any header the client named in `Connection`, are
    dropped; `x-forwarded-for` / `x-forwarded-proto` are always OVERWRITTEN
    with values the gateway observed itself (a client cannot spoof its address).
  * The upstream call is made exactly ONCE with an explicit timeout — no retry,
    for any method (a retried POST could double-apply a write). Upstream
    failure maps to 503 (unreachable) / 504 (timed out), never a hang or a 500.

  * The one streaming route (`POST /api/assistant/chat`, `routing.STREAMING_ROUTES`) is
    relayed frame by frame by `forward_stream` instead of being buffered whole. Its single
    exception to "returned unchanged" is ONE fixed error frame the gateway appends when a
    relayed stream would otherwise end without a terminal event (upstream broke, went silent
    beyond the idle bound, outlived the maximum, or ended without a `final` or `error`
    event). No other byte is ever added or altered (OD-10-7).

Logs carry the upstream name, request path and a failure code only — never headers, tokens,
bodies or relayed bytes (PHI / credential safety).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import anyio
import httpx
from fastapi import Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from libs.http import outgoing_headers
from libs.observability.logging import get_logger

log = get_logger(__name__)

# Hop-by-hop headers (RFC 9110 §7.6.1) plus the ones the gateway must own:
# `host` / `content-length` are recomputed for the upstream call, and the
# forwarding headers are overwritten below rather than trusted from the client.
HOP_BY_HOP_HEADERS: frozenset[str] = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
        "x-forwarded-for",
        "x-forwarded-proto",
    }
)

# Request headers the gateway never forwards as sent: `accept-encoding` is
# dropped so httpx advertises only the encodings it can itself decode (we
# return decoded bytes and strip content-encoding); the W3C trace headers are
# replaced by the gateway span's own context (see `_forward_headers`).
_REPLACED_REQUEST_HEADERS: frozenset[str] = frozenset(
    {"accept-encoding", "traceparent", "tracestate"}
)

# Response-only: httpx has already decoded the upstream body, so the encoding
# header no longer describes the bytes we hand back.
_RESPONSE_STRIP = HOP_BY_HOP_HEADERS | {"content-encoding"}


# The fixed frame appended when a relayed stream ends without a terminal event (OD-10-7).
# The bytes depend only on the code, never on anything the upstream sent.
_STREAM_ERROR_CODES: frozenset[str] = frozenset(
    {"upstream_interrupted", "upstream_idle", "stream_timeout"}
)


def _stream_error_frame(code: str) -> bytes:
    assert code in _STREAM_ERROR_CODES
    return f'event: error\ndata: {{"code":"{code}","retryable":true}}\n\n'.encode("ascii")


# A terminal event starts a line: `event: final` or `event: error`. The marker is searched in
# the previous chunk's last bytes joined to the current chunk, so a marker split across two
# chunks is still seen. The stream start counts as a line start (tail seeded with a newline).
_TERMINAL_MARKERS: tuple[bytes, ...] = (b"\nevent: final", b"\nevent: error")
_TAIL_BYTES = 16
_STREAM_WRITE_TIMEOUT_SECONDS = 10.0
_SSE_CONTENT_TYPE = "text/event-stream"


def _connection_listed(request: Request) -> set[str]:
    """Header names the client listed in `Connection` (they are hop-by-hop for
    this hop by definition, RFC 9110 §7.6.1)."""
    listed: set[str] = set()
    for value in request.headers.getlist("connection"):
        listed.update(token.strip().lower() for token in value.split(",") if token.strip())
    return listed


def _forward_headers(request: Request) -> list[tuple[str, str]]:
    """Upstream request headers: the client's (minus hop-by-hop), the gateway's
    own forwarding headers, and the gateway span's trace context.

    Any inbound `traceparent` / `tracestate` is dropped first and re-injected
    from the CURRENT span, so the gateway's server span is the parent of the
    upstream server span and a client cannot splice a foreign parent in."""
    dropped = HOP_BY_HOP_HEADERS | _connection_listed(request)
    headers: list[tuple[str, str]] = []
    for raw_name, raw_value in request.headers.raw:
        name = raw_name.decode("latin-1")
        lowered = name.lower()
        if lowered in dropped or lowered in _REPLACED_REQUEST_HEADERS:
            continue
        headers.append((name, raw_value.decode("latin-1")))

    if request.client is not None:
        headers.append(("x-forwarded-for", request.client.host))
    headers.append(("x-forwarded-proto", request.url.scheme))
    headers.extend(outgoing_headers().items())
    return headers


def _upstream_url(request: Request, base_url: str) -> str:
    raw_path: bytes = request.scope.get("raw_path") or request.url.path.encode("ascii", "ignore")
    url = base_url.rstrip("/") + raw_path.decode("ascii", "ignore")
    query: bytes = request.scope.get("query_string", b"")
    if query:
        url += "?" + query.decode("ascii", "ignore")
    return url


async def forward(
    request: Request,
    *,
    upstream_name: str,
    base_url: str,
    http: httpx.AsyncClient,
    timeout: float,
) -> Response:
    path = request.url.path
    try:
        upstream = await http.request(
            request.method,
            _upstream_url(request, base_url),
            headers=_forward_headers(request),
            content=await request.body(),
            timeout=timeout,
        )
    except httpx.TimeoutException:
        log.warning("gateway.upstream.timeout", upstream=upstream_name, path=path)
        return JSONResponse(status_code=504, content={"detail": "upstream service timed out"})
    except httpx.TransportError:
        log.warning("gateway.upstream.unavailable", upstream=upstream_name, path=path)
        return JSONResponse(status_code=503, content={"detail": "upstream service unavailable"})

    response = Response(content=upstream.content, status_code=upstream.status_code)
    _copy_upstream_headers(response, upstream)
    return response


def _copy_upstream_headers(response: Response, upstream: httpx.Response) -> None:
    """Copy the upstream headers minus hop-by-hop ones and the stale encoding header."""
    for name, value in upstream.headers.multi_items():
        if name.lower() in _RESPONSE_STRIP:
            continue
        # append (not assign) so repeated headers such as Set-Cookie survive.
        response.headers.append(name, value)


async def _close_shielded(upstream: httpx.Response, iterator: AsyncIterator[bytes] | None) -> None:
    """Close the upstream stream even while the surrounding scope is being cancelled.

    A client disconnect cancels the response task group; the cancellation is level-triggered, so
    an unshielded await here would be cancelled again before the close completed."""
    with anyio.CancelScope(shield=True):
        if iterator is not None and hasattr(iterator, "aclose"):
            try:
                await iterator.aclose()  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 - closing must never raise out of the relay
                pass
        try:
            await upstream.aclose()
        except Exception:  # noqa: BLE001
            pass


async def _relay(
    upstream: httpx.Response,
    *,
    upstream_name: str,
    path: str,
    idle_timeout: float,
    max_seconds: float,
) -> AsyncIterator[bytes]:
    """Yield the upstream bytes as they arrive; guarantee one terminal event.

    Bounds are enforced here (not through httpx read timeouts, which a mock transport ignores):
    each wait for the next chunk is limited to the smaller of the idle bound and the time left
    of the maximum. The upstream is closed on every exit, including a client disconnect."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max_seconds
    iterator: AsyncIterator[bytes] | None = None
    tail = b"\n"
    terminal_seen = False
    failure: str | None = None
    try:
        iterator = upstream.aiter_raw().__aiter__()
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                failure = "stream_timeout"
                break
            wait = min(idle_timeout, remaining)
            try:
                async with asyncio.timeout(wait):
                    chunk = await iterator.__anext__()
            except StopAsyncIteration:
                if not terminal_seen:
                    failure = "upstream_interrupted"
                break
            except TimeoutError:
                failure = "stream_timeout" if remaining <= idle_timeout else "upstream_idle"
                break
            except httpx.TimeoutException:
                failure = "stream_timeout" if deadline - loop.time() <= 0 else "upstream_idle"
                break
            except (httpx.HTTPError, httpx.StreamError):
                failure = "upstream_interrupted"
                break
            if not chunk:
                continue
            if not terminal_seen:
                joined = tail + chunk
                terminal_seen = any(marker in joined for marker in _TERMINAL_MARKERS)
                tail = joined[-_TAIL_BYTES:]
            yield chunk

        if failure is not None:
            if terminal_seen:
                # A terminal event already reached the client: never add a second one.
                failure = None
            else:
                log.warning(
                    "gateway.stream.terminated", upstream=upstream_name, path=path, code=failure
                )
                yield _stream_error_frame(failure)
    finally:
        await _close_shielded(upstream, iterator)


async def forward_stream(
    request: Request,
    *,
    upstream_name: str,
    base_url: str,
    http: httpx.AsyncClient,
    connect_timeout: float,
    idle_timeout: float,
    max_seconds: float,
) -> Response:
    """Relay a Server-Sent-Events upstream frame by frame (OD-10-7).

    An upstream answer that is not a 200 `text/event-stream` (401, 422, 503, JSON ...) is read
    whole and returned exactly as `forward` would return it. Otherwise the body is streamed with
    the idle and maximum bounds and the terminal-event guarantee of `_relay`."""
    path = request.url.path
    upstream_request = http.build_request(
        request.method,
        _upstream_url(request, base_url),
        headers=_forward_headers(request),
        content=await request.body(),
        timeout=httpx.Timeout(
            connect=connect_timeout,
            read=idle_timeout,
            write=_STREAM_WRITE_TIMEOUT_SECONDS,
            pool=connect_timeout,
        ),
    )
    try:
        upstream = await http.send(upstream_request, stream=True)
    except httpx.TimeoutException:
        log.warning("gateway.upstream.timeout", upstream=upstream_name, path=path)
        return JSONResponse(status_code=504, content={"detail": "upstream service timed out"})
    except httpx.TransportError:
        log.warning("gateway.upstream.unavailable", upstream=upstream_name, path=path)
        return JSONResponse(status_code=503, content={"detail": "upstream service unavailable"})

    is_event_stream = upstream.status_code == 200 and upstream.headers.get(
        "content-type", ""
    ).lower().startswith(_SSE_CONTENT_TYPE)
    if not is_event_stream:
        try:
            body = await upstream.aread()
        except httpx.TimeoutException:
            log.warning("gateway.upstream.timeout", upstream=upstream_name, path=path)
            return JSONResponse(status_code=504, content={"detail": "upstream service timed out"})
        except httpx.TransportError:
            log.warning("gateway.upstream.unavailable", upstream=upstream_name, path=path)
            return JSONResponse(
                status_code=503, content={"detail": "upstream service unavailable"}
            )
        finally:
            await _close_shielded(upstream, None)
        buffered = Response(content=body, status_code=upstream.status_code)
        _copy_upstream_headers(buffered, upstream)
        return buffered

    streaming = StreamingResponse(
        _relay(
            upstream,
            upstream_name=upstream_name,
            path=path,
            idle_timeout=idle_timeout,
            max_seconds=max_seconds,
        ),
        status_code=200,
    )
    _copy_upstream_headers(streaming, upstream)
    if "cache-control" not in streaming.headers:
        streaming.headers["cache-control"] = "no-cache"
    if "x-accel-buffering" not in streaming.headers:
        streaming.headers["x-accel-buffering"] = "no"
    return streaming
