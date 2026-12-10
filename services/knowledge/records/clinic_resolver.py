"""Corpus clinic slug to catalog clinic id (Phase 5, D-05, A2 owner-confirmed in A24).

No clinic slug exists in the catalog and no clinic A or B is seeded, so the corpus manifest maps
each `clinic_slug` to the exact `name` of a catalog clinic. A slug resolves only when exactly one
ACTIVE clinic carries that exact name (case-sensitive, no trimming, no fuzzy match):

    zero matches        -> unresolved "UnknownClinic"
    two or more matches -> unresolved "AmbiguousClinic"

The resolver never raises for a missing clinic and never guesses; the ingestion workflow fails only
the documents whose clinic is unresolved (D-05, D-28). A wrong scope here would bind a corpus
document to the wrong clinic (T-05-16), which is why ambiguity is reported and not broken by a tie.

Pure code (D-01): rows come from the Organization clinics export, nothing is read from a database.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

UNKNOWN_CLINIC = "UnknownClinic"
AMBIGUOUS_CLINIC = "AmbiguousClinic"


@dataclass(frozen=True)
class ClinicResolution:
    """`resolved`: slug to clinic id. `unresolved`: slug to a fixed reason string."""

    resolved: dict[str, str]
    unresolved: dict[str, str]


def resolve_clinic_ids(
    slug_to_name: Mapping[str, str],
    clinic_rows: Iterable[Mapping[str, Any]],
    *,
    slugs: Iterable[str] | None = None,
) -> ClinicResolution:
    """Resolve the requested slugs (all of `slug_to_name` when `slugs` is None)."""
    ids_by_name: dict[str, list[str]] = {}
    for row in clinic_rows:
        if row.get("is_active") is True:
            ids_by_name.setdefault(row["name"], []).append(str(row["id"]))

    requested = list(slug_to_name) if slugs is None else list(dict.fromkeys(slugs))
    resolved: dict[str, str] = {}
    unresolved: dict[str, str] = {}
    for slug in requested:
        name = slug_to_name.get(slug)
        matches = ids_by_name.get(name, []) if name is not None else []
        if len(matches) == 1:
            resolved[slug] = matches[0]
        elif not matches:
            unresolved[slug] = UNKNOWN_CLINIC
        else:
            unresolved[slug] = AMBIGUOUS_CLINIC
    return ClinicResolution(resolved=resolved, unresolved=unresolved)


__all__ = ["AMBIGUOUS_CLINIC", "UNKNOWN_CLINIC", "ClinicResolution", "resolve_clinic_ids"]
