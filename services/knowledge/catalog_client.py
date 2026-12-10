"""Catalog reads for the knowledge service (Phase 4, plan 04-08, KNW-04, D-14 to D-16).

The knowledge service learns about clinics, departments and providers ONLY through the
export routes their owners publish for it:

    Organization  GET /internal/catalog/clinics      (audience "organization")
    Organization  GET /internal/catalog/departments  (audience "organization")
    Provider      GET /internal/catalog/providers    (audience "provider")
    Provider      GET /internal/catalog/availability-templates (audience "provider", Phase 5)

It never calls the Patient service and has no Patient URL (the architecture test in
`tests/knowledge/test_no_patient_client.py` enforces both). Each request carries a bearer
service token minted by Identity for the knowledge client and for the audience of the owner
being called (`ServiceTokenProvider.get(audience)`, which caches per audience).

`CatalogClient.iter_pages` walks one entity page by page with the keyset cursor the exports
return: `{items: [...], next_after: <id>|null}`, ordered by id. It stops on `next_after: null`
and treats anything else suspicious as `CatalogPagingError` rather than looping forever
(T-04-37): a body without an `items` list, a `next_after` that is not a string or null, a
cursor that does not advance (equal to the one just sent, or one already seen), and a walk
that reaches `max_pages` while the owner still reports more.

Logging carries the entity, page count, row count and outcome only, never a name (D-13,
T-04-39). The command line entry point prints counts only.

    python -m services.knowledge.catalog_client
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
from collections.abc import AsyncIterator, Mapping
from typing import Any, Protocol

import httpx

from libs.auth.service_tokens import ServiceTokenProvider, ServiceTokenUnavailable, load_client_secret
from libs.internal_client import UpstreamServiceUnavailable, internal_request
from libs.observability.logging import get_logger

log = get_logger(__name__)

# entity -> (owning service, which is also the token audience; path on that service)
CATALOG_ROUTES: dict[str, tuple[str, str]] = {
    "clinics": ("organization", "/internal/catalog/clinics"),
    "departments": ("organization", "/internal/catalog/departments"),
    "providers": ("provider", "/internal/catalog/providers"),
    "availability_templates": ("provider", "/internal/catalog/availability-templates"),
}

DEFAULT_PAGE_SIZE = 100
DEFAULT_MAX_PAGES = 10_000


class CatalogPagingError(Exception):
    """An export answered in a way a keyset walk cannot trust (malformed page, stuck cursor,
    or no end in sight). Never retryable: the owner's contract was broken."""


class _TokenSource(Protocol):
    async def get(self, audience: str) -> str: ...


class CatalogClient:
    """Walks the Organization and Provider export routes with the knowledge client's tokens."""

    def __init__(
        self,
        tokens: _TokenSource,
        http: httpx.AsyncClient,
        base_urls: Mapping[str, str],
        page_size: int = DEFAULT_PAGE_SIZE,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> None:
        self._tokens = tokens
        self._http = http
        self._base_urls = {owner: url.rstrip("/") for owner, url in base_urls.items()}
        self._page_size = page_size
        self._max_pages = max_pages

    async def iter_pages(self, entity: str, *, include_inactive: bool = True) -> AsyncIterator[list[dict[str, Any]]]:
        """Yield each page's `items` in order until the owner reports no further page."""
        owner, path = CATALOG_ROUTES[entity]
        base_url = self._base_urls[owner]

        after: str | None = None
        seen: set[str] = set()
        pages = 0
        count = 0
        try:
            while True:
                if pages >= self._max_pages:
                    raise CatalogPagingError(f"{entity}: still more pages after {self._max_pages}")
                params: dict[str, str | int] = {
                    "limit": self._page_size,
                    "include_inactive": "true" if include_inactive else "false",
                }
                if after is not None:
                    params["after"] = after
                token = await self._tokens.get(owner)
                url = str(httpx.URL(f"{base_url}{path}", params=params))
                body = await internal_request(self._http, "GET", url, token=token, service=owner)

                items = body.get("items") if isinstance(body, dict) else None
                if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
                    raise CatalogPagingError(f"{entity}: page has no items list")
                next_after = body.get("next_after")
                if next_after is not None and not isinstance(next_after, str):
                    raise CatalogPagingError(f"{entity}: next_after is neither a string nor null")
                if next_after is not None and (next_after == after or next_after in seen):
                    raise CatalogPagingError(f"{entity}: cursor did not advance")

                pages += 1
                count += len(items)
                yield items
                if next_after is None:
                    break
                seen.add(next_after)
                after = next_after
        except Exception as exc:
            log.warning("catalog.walk", entity=entity, pages=pages, count=count, outcome=type(exc).__name__)
            raise
        log.info("catalog.walk", entity=entity, pages=pages, count=count, outcome="complete")

    async def fetch_all(self, entity: str, *, include_inactive: bool = True) -> list[dict[str, Any]]:
        """Every row of `entity`, in the owner's id order."""
        rows: list[dict[str, Any]] = []
        async for items in self.iter_pages(entity, include_inactive=include_inactive):
            rows.extend(items)
        return rows


def build_catalog_client(settings: Any, http: httpx.AsyncClient) -> CatalogClient:
    """The default client for a deployed knowledge container: its own secret file, Identity's
    mint, and the two owners' base URLs from the settings."""
    tokens = ServiceTokenProvider(
        "knowledge",
        load_client_secret(settings.client_secret_path),
        settings.identity_service_url,
        http=http,
    )
    return CatalogClient(
        tokens,
        http,
        {"organization": settings.organization_service_url, "provider": settings.provider_service_url},
    )


async def _walk_counts(client: CatalogClient) -> dict[str, Any]:
    counts: dict[str, int] = {}
    inactive: dict[str, int] = {}
    for entity in CATALOG_ROUTES:
        rows = await client.fetch_all(entity)
        counts[entity] = len(rows)
        inactive[entity] = sum(1 for row in rows if row.get("is_active") is False)
    return {**counts, "inactive": inactive}


async def _main() -> int:
    from libs.http import _get_default_client  # noqa: PLC0415
    from services.knowledge.config import settings  # noqa: PLC0415

    # Keep stdout for the counts alone. Structured logs go to the stdout at the time a logger
    # is first used (redirected to stderr here); httpx's own per-request INFO lines go through
    # a stdlib handler bound to the original stdout, so that logger is quieted for the walk.
    noisy = [logging.getLogger(name) for name in ("httpx", "httpcore")]
    previous = [logger.level for logger in noisy]
    for logger in noisy:
        logger.setLevel(logging.WARNING)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            try:
                client = build_catalog_client(settings, _get_default_client())
                result = await _walk_counts(client)
            except (ServiceTokenUnavailable, UpstreamServiceUnavailable, CatalogPagingError) as exc:
                result = {"error": type(exc).__name__}
                code = 1
            else:
                code = 0
    finally:
        for logger, level in zip(noisy, previous, strict=True):
            logger.setLevel(level)
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
