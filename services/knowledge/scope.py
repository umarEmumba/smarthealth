"""Search scope: which chunks a verified caller may be shown (Phase 6, RET-02, OD-2).

Pure: stdlib and `libs.auth.roles` only, so the rule can be tested without a database, an
HTTP stack or an embedder, and the API import graph stays free of them.

The scope is derived ONLY from the verified token (role and clinic claim) plus, at most, a
requested clinic. Rule table (C is the parsed token clinic), evaluated in this order:

  * a role outside `ROLE_AUDIENCES`: `ScopeDenied` (fail closed);
  * admin, no request: every audience, every clinic, whatever its clinic claim;
  * admin, request X: admin audiences, clinic X plus network-wide rows;
  * non-admin whose clinic claim is present but malformed: `ScopeDenied` (owner decision
    2026-12-12, fail closed: a broken claim must never be read as "no clinic");
  * non-admin with C: role audiences, clinic C plus network-wide rows; a request for any
    other clinic is `ScopeDenied`;
  * patient with an absent claim: public rows across clinics;
  * provider or front_desk with an absent claim: network-wide rows only;
  * a non-admin with an absent claim that requests any clinic: `ScopeDenied`.

`ScopeDenied` carries a fixed message and never any identifier.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from libs.auth.roles import Role

# Confirmed for RET-02 (it began as the Phase 5 golden-set stand-in): which chunk audiences each
# role may be shown. The keys are exactly the `libs.auth.roles.Role` values.
ROLE_AUDIENCES: Mapping[str, frozenset[str]] = {
    "patient": frozenset({"public"}),
    "provider": frozenset({"public", "staff"}),
    "front_desk": frozenset({"public", "staff"}),
    "admin": frozenset({"public", "staff", "admin"}),
}


@dataclass(frozen=True, slots=True)
class Principal:
    """The two verified token claims scope depends on."""

    role: Role
    clinic_id: str | None


@dataclass(frozen=True, slots=True)
class SearchScope:
    """What the SQL predicate enforces: audiences, and either every clinic or one plus network-wide."""

    audiences: frozenset[str]
    clinic_all: bool
    clinic_id: uuid.UUID | None


class ScopeDenied(Exception):
    """The caller asked for, or holds a claim that grants, more than its scope allows."""

    def __init__(self) -> None:
        super().__init__("scope denied")


def parse_clinic_claim(raw: object) -> uuid.UUID | None:
    """`None` for an absent (or JSON null) claim; the UUID for a valid one; `ScopeDenied` otherwise.

    Scheduling maps a malformed claim to `None`; search deliberately does not (fail closed).
    """
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            return uuid.UUID(raw)
        except ValueError:
            pass
    raise ScopeDenied


def _role_value(role: object) -> str:
    return role.value if isinstance(role, Role) else str(role)


def resolve_scope(principal: Principal, requested_clinic: uuid.UUID | None) -> SearchScope:
    role = _role_value(principal.role)
    audiences = ROLE_AUDIENCES.get(role)
    if audiences is None:
        raise ScopeDenied

    if role == Role.ADMIN.value:
        if requested_clinic is None:
            return SearchScope(audiences, clinic_all=True, clinic_id=None)
        return SearchScope(audiences, clinic_all=False, clinic_id=requested_clinic)

    clinic = parse_clinic_claim(principal.clinic_id)
    if clinic is not None:
        if requested_clinic is not None and requested_clinic != clinic:
            raise ScopeDenied
        return SearchScope(audiences, clinic_all=False, clinic_id=clinic)

    if requested_clinic is not None:
        raise ScopeDenied
    if role == Role.PATIENT.value:
        return SearchScope(audiences, clinic_all=True, clinic_id=None)
    return SearchScope(audiences, clinic_all=False, clinic_id=None)


__all__ = [
    "ROLE_AUDIENCES",
    "Principal",
    "ScopeDenied",
    "SearchScope",
    "parse_clinic_claim",
    "resolve_scope",
]
