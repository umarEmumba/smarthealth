"""Operational-record rendering for the catalog (Phase 5, ING-04, Half A: pure code).

Public names re-exported from `renderers`. No SQLAlchemy, Temporal, httpx, asyncpg, catalog
client or embedder client import anywhere in this package (D-01, A13).
"""

from services.knowledge.records.renderers import (
    ALLOWED_FIELDS,
    NAME_MAX_CHARS,
    NAME_MAX_TOKENS,
    WEEKDAYS,
    CatalogRender,
    ListSpec,
    RecordContractError,
    RecordFailure,
    RenderedRecord,
    UnsafeFieldError,
    allow_list,
    check_name_field,
    render_catalog,
    split_into_parts,
    weekly_hours_sentence,
    weekly_windows,
)

__all__ = [
    "ALLOWED_FIELDS",
    "NAME_MAX_CHARS",
    "NAME_MAX_TOKENS",
    "WEEKDAYS",
    "CatalogRender",
    "ListSpec",
    "RecordContractError",
    "RecordFailure",
    "RenderedRecord",
    "UnsafeFieldError",
    "allow_list",
    "check_name_field",
    "render_catalog",
    "split_into_parts",
    "weekly_hours_sentence",
    "weekly_windows",
]
