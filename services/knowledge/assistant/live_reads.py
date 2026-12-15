"""The assistant's one read-only door to Part A (Phase 11, 11-01; BOOK-02, OD-11-2, OD-11-3).

This is the ONLY assistant module allowed to import an HTTP client (a static test pins that). It
sends GET and nothing else, to exactly three allow-listed paths, with the caller's own bearer token
and no service secret of its own (the assistant holds none):

    GET {scheduling}/api/slots                 live availability for one provider and window
    GET {analytics}/api/analytics/summary      aggregate counts for a window
    GET {analytics}/api/analytics/timeseries   a per-day series for one metric

Any other path, including every booking, hold, appointment, patient, visit and `/internal/` route,
raises `ReadOnlyViolation` before a request is built. Part A re-applies role and clinic checks to
the caller's token, so the assistant can never read more than the caller may. The calls go to
direct internal URLs from settings, never through the gateway (that would charge every user's call
to the assistant's one per-IP budget).

BOOK-02 as amended by the owner on 2026-12-15: the assistant never creates booking, hold or
appointment state. Part A's idempotent, bounded on-demand slot generation behind `GET /api/slots`
(audited under the asking user) is accepted by the owner (OD-11-3); no opt-out parameter is added.

Failure is closed and uniform (T-11-02, T-11-05): every failure is `LiveDataUnavailable` with one of
four fixed codes, never retried, redirects never followed, and neither the token, the query values
nor any response body reaches a message, a repr or a log event. The only log is
`assistant.live_read.failed` with `resource` and `code`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

import httpx
from fastapi import Request
from pydantic import SecretStr

from libs.http import get_internal_http_client, outgoing_headers
from libs.observability.logging import get_logger

log = get_logger(__name__)

SLOTS_PATH = "/api/slots"
ANALYTICS_SUMMARY_PATH = "/api/analytics/summary"
ANALYTICS_TIMESERIES_PATH = "/api/analytics/timeseries"

# path -> the service that owns it. Exact membership only; no prefix, case folding or normalising.
ALLOWED_PATHS: Mapping[str, str] = MappingProxyType(
    {
        SLOTS_PATH: "scheduling",
        ANALYTICS_SUMMARY_PATH: "analytics",
        ANALYTICS_TIMESERIES_PATH: "analytics",
    }
)
# path -> a short fixed label for the failure log (OD-11-11: `resource` is already allow-listed).
_RESOURCE_LABELS: Mapping[str, str] = MappingProxyType(
    {
        SLOTS_PATH: "slots",
        ANALYTICS_SUMMARY_PATH: "analytics_summary",
        ANALYTICS_TIMESERIES_PATH: "analytics_timeseries",
    }
)

LIVE_TIMEOUT = "live_timeout"
LIVE_DENIED = "live_denied"
LIVE_UNAVAILABLE = "live_unavailable"
LIVE_MALFORMED = "live_malformed"


class ReadOnlyViolation(Exception):
    """A path outside the allow-list was requested. Raised before any I/O; the message is fixed."""

    def __init__(self) -> None:
        super().__init__("path is not on the read-only allow-list")


class LiveDataUnavailable(Exception):
    """A live read failed. `code` is one of four fixed values; the message is the code and nothing else."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class LiveReader:
    """GET-only reader bound to one caller's bearer token. The token never appears in repr or str."""

    client: httpx.AsyncClient
    scheduling_url: str
    analytics_url: str
    timeout_seconds: float
    max_bytes: int
    token: SecretStr = field(repr=False)

    def _base_for(self, service: str) -> str:
        return self.scheduling_url if service == "scheduling" else self.analytics_url

    async def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> list[Any] | dict[str, Any]:
        """GET one allow-listed path and return the parsed JSON list or object, or raise."""
        if not isinstance(path, str) or path not in ALLOWED_PATHS:
            raise ReadOnlyViolation
        resource = _RESOURCE_LABELS[path]
        url = self._base_for(ALLOWED_PATHS[path]).rstrip("/") + path
        headers = outgoing_headers({"authorization": f"Bearer {self.token.get_secret_value()}"})
        failure: str | None = None
        response: httpx.Response | None = None
        try:
            response = await self.client.get(
                url,
                params=dict(params) if params else None,
                headers=headers,
                timeout=self.timeout_seconds,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            failure = LIVE_TIMEOUT
        except Exception:  # noqa: BLE001 - every transport failure is one fixed code; nothing is chained
            failure = LIVE_UNAVAILABLE
        if response is None:
            # Raised outside the handler so the lower exception is neither the cause nor the context.
            raise _failure(resource, failure or LIVE_UNAVAILABLE)

        status = response.status_code
        if status in (401, 403):
            raise _failure(resource, LIVE_DENIED)
        if status != 200:
            # 3xx included: a redirect is never followed, and its target is never read.
            raise _failure(resource, LIVE_UNAVAILABLE)
        if len(response.content) > self.max_bytes:
            raise _failure(resource, LIVE_MALFORMED)
        try:
            parsed: Any = response.json()
        except ValueError:
            parsed = None
        if not isinstance(parsed, list | dict):
            raise _failure(resource, LIVE_MALFORMED)
        return parsed


def _failure(resource: str, code: str) -> LiveDataUnavailable:
    log.warning("assistant.live_read.failed", resource=resource, code=code)
    return LiveDataUnavailable(code)


async def reader_for(request: Request, token: str, settings: Any) -> LiveReader:
    """A reader over the app's internal HTTP client (tests inject `app.state.internal_http_client`)."""
    client = await get_internal_http_client(request)
    return LiveReader(
        client=client,
        scheduling_url=settings.scheduling_service_url,
        analytics_url=settings.analytics_service_url,
        timeout_seconds=settings.live_read_timeout_seconds,
        max_bytes=settings.live_read_max_bytes,
        token=SecretStr(token),
    )


__all__ = [
    "ALLOWED_PATHS",
    "ANALYTICS_SUMMARY_PATH",
    "ANALYTICS_TIMESERIES_PATH",
    "LIVE_DENIED",
    "LIVE_MALFORMED",
    "LIVE_TIMEOUT",
    "LIVE_UNAVAILABLE",
    "SLOTS_PATH",
    "LiveDataUnavailable",
    "LiveReader",
    "ReadOnlyViolation",
    "reader_for",
]
