"""Pure tests for the search scope rule table (Phase 6, 06-04, RET-02, OD-2 as amended 2026-12-12).

No database, no HTTP stack, no embedder: `services.knowledge.scope` is pure. The rows below
are written out by hand from the owner's table, not derived from the module, so a change to
the policy has to change a test.
"""

from __future__ import annotations

import uuid

import pytest

from libs.auth.roles import Role
from services.knowledge.scope import (
    ROLE_AUDIENCES,
    Principal,
    ScopeDenied,
    SearchScope,
    parse_clinic_claim,
    resolve_scope,
)

CLINIC_C = uuid.uuid4()
CLINIC_D = uuid.uuid4()
PUBLIC = frozenset({"public"})
STAFF = frozenset({"public", "staff"})
ADMIN = frozenset({"public", "staff", "admin"})
MALFORMED = "not-a-uuid"
NON_ADMIN_ROLES = [Role.PATIENT, Role.PROVIDER, Role.FRONT_DESK]


def _audiences(role: Role) -> frozenset[str]:
    return {Role.PATIENT: PUBLIC, Role.PROVIDER: STAFF, Role.FRONT_DESK: STAFF, Role.ADMIN: ADMIN}[role]


DENIED = "denied"

# (role, token clinic claim, requested clinic, expected SearchScope or DENIED)
RULE_ROWS: list[tuple[Role, str | None, uuid.UUID | None, SearchScope | str]] = [
    # admin: every audience; the claim is irrelevant
    (Role.ADMIN, None, None, SearchScope(ADMIN, clinic_all=True, clinic_id=None)),
    (Role.ADMIN, str(CLINIC_C), None, SearchScope(ADMIN, clinic_all=True, clinic_id=None)),
    (Role.ADMIN, None, CLINIC_D, SearchScope(ADMIN, clinic_all=False, clinic_id=CLINIC_D)),
    (Role.ADMIN, str(CLINIC_C), CLINIC_D, SearchScope(ADMIN, clinic_all=False, clinic_id=CLINIC_D)),
    # bound non-admin: own clinic plus network-wide; any other clinic is denied
    *[
        row
        for role in NON_ADMIN_ROLES
        for row in (
            (role, str(CLINIC_C), None, SearchScope(_audiences(role), clinic_all=False, clinic_id=CLINIC_C)),
            (role, str(CLINIC_C), CLINIC_C, SearchScope(_audiences(role), clinic_all=False, clinic_id=CLINIC_C)),
            (role, str(CLINIC_C), CLINIC_D, DENIED),
        )
    ],
    # absent claim: patient sees public rows of every clinic; staff see network-wide rows only
    (Role.PATIENT, None, None, SearchScope(PUBLIC, clinic_all=True, clinic_id=None)),
    (Role.PROVIDER, None, None, SearchScope(STAFF, clinic_all=False, clinic_id=None)),
    (Role.FRONT_DESK, None, None, SearchScope(STAFF, clinic_all=False, clinic_id=None)),
    # absent claim plus any requested clinic is denied
    *[(role, None, CLINIC_C, DENIED) for role in NON_ADMIN_ROLES],
]


def _row_id(row: tuple[Role, str | None, uuid.UUID | None, SearchScope | str]) -> str:
    role, claim, requested, expected = row
    claim_label = "absent" if claim is None else "bound"
    request_label = "no-request" if requested is None else "request"
    outcome = "denied" if expected == DENIED else "scope"
    return f"{role.value}-{claim_label}-{request_label}-{outcome}"


@pytest.mark.parametrize("row", RULE_ROWS, ids=[_row_id(row) for row in RULE_ROWS])
def test_resolve_scope(row: tuple[Role, str | None, uuid.UUID | None, SearchScope | str]) -> None:
    role, claim, requested, expected = row
    principal = Principal(role=role, clinic_id=claim)

    if expected == DENIED:
        with pytest.raises(ScopeDenied):
            resolve_scope(principal, requested)
    else:
        assert resolve_scope(principal, requested) == expected


def test_parse_clinic_claim_absent_valid_and_malformed() -> None:
    assert parse_clinic_claim(None) is None
    assert parse_clinic_claim(str(CLINIC_C)) == CLINIC_C
    for malformed in ("", MALFORMED, 123):
        with pytest.raises(ScopeDenied):
            parse_clinic_claim(malformed)


@pytest.mark.parametrize("role", NON_ADMIN_ROLES, ids=lambda role: role.value)
def test_malformed_clinic_claim_fails_closed(role: Role) -> None:
    principal = Principal(role=role, clinic_id=MALFORMED)

    for requested in (None, CLINIC_C):
        with pytest.raises(ScopeDenied):
            resolve_scope(principal, requested)


def test_malformed_clinic_claim_does_not_affect_admin() -> None:
    malformed = Principal(role=Role.ADMIN, clinic_id=MALFORMED)
    absent = Principal(role=Role.ADMIN, clinic_id=None)

    assert resolve_scope(malformed, None) == resolve_scope(absent, None)
    assert resolve_scope(malformed, None) == SearchScope(ADMIN, clinic_all=True, clinic_id=None)
    assert resolve_scope(malformed, CLINIC_D) == resolve_scope(absent, CLINIC_D)
    assert resolve_scope(malformed, CLINIC_D) == SearchScope(ADMIN, clinic_all=False, clinic_id=CLINIC_D)


def test_unknown_role_is_denied() -> None:
    with pytest.raises(ScopeDenied):
        resolve_scope(Principal(role="superuser", clinic_id=None), None)  # type: ignore[arg-type]
    with pytest.raises(ScopeDenied):
        resolve_scope(Principal(role="superuser", clinic_id=str(CLINIC_C)), CLINIC_C)  # type: ignore[arg-type]


def test_scope_denied_message_is_fixed() -> None:
    assert str(ScopeDenied()) == "scope denied"
    with pytest.raises(ScopeDenied) as caught:
        resolve_scope(Principal(role=Role.PATIENT, clinic_id=MALFORMED), CLINIC_C)
    assert str(caught.value) == "scope denied"
    assert MALFORMED not in str(caught.value) and str(CLINIC_C) not in str(caught.value)


def test_golden_reexports_the_same_table() -> None:
    import services.knowledge.golden as golden

    assert golden.ROLE_AUDIENCES is ROLE_AUDIENCES
    assert {role.value for role in Role} == set(ROLE_AUDIENCES)
    assert dict(ROLE_AUDIENCES) == {role.value: _audiences(role) for role in Role}
