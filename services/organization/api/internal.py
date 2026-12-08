"""Internal reference lookups for other services (D-05 consumer side, D-06).

Identity, Patient and Provider call these at write time before accepting a
reference to a clinic or department, forwarding the original caller's token:

    GET /internal/clinics/{clinic_id}         -> {id, is_active, timezone}
    GET /internal/departments/{department_id} -> {id, clinic_id, is_active}

Design rules (STRIDE T-01.1-14):
  * Not routed by the gateway (it has no `/internal` prefix) and excluded from
    OpenAPI (`include_in_schema=False`).
  * Authenticated, role-allowlisted callers only (`require_internal_caller`).
    Service tokens must carry `aud=organization` and come from an allowed
    caller: clinics {identity, scheduling}, departments {scheduling} (plan 02-01).
  * A missing id and an out-of-clinic-scope id return the IDENTICAL 404, so
    existence cannot be probed across clinics.
  * INACTIVE rows are reported (`is_active: false`), never hidden: the caller
    turns "inactive" into a 422 (RESEARCH Pitfall 5, D-06). That is why the
    id-only `org_repo.get_department` (no `is_active` filter) is used here.
  * Minimal fields only; reads are not audited (Phase 1 does not audit reads).
  * Organization makes no outbound call from here or anywhere (no reverse
    check, no cascade — D-06).

Catalog exports for the knowledge service (Phase 4, KNW-04, D-14..D-16):

    GET /internal/catalog/clinics     -> {items: [{id, name, timezone, is_active}], next_after}
    GET /internal/catalog/departments -> {items: [{id, clinic_id, name, is_active}], next_after}

Database-per-service forbids the knowledge service from reading organization_db, so
these two guarded routes are the only way catalog content reaches it.
  * Knowledge service tokens only (`aud=organization`, `sub=service:knowledge`) and
    NO user role at all: an admin, front desk, provider or patient token is 403, as
    is any other service token (T-04-12). No token is 401. A token minted for another
    audience (for example `provider`) is 401, not 403, because the shared guard
    decodes with the expected audience first and maps that failure to 401 (owner
    decision 1, 2026-12-07, an amendment of D-16's "403 for a wrong audience"; the
    guard is unchanged and the Provider internal module documents the same thing).
  * Explicit field-by-field allow-list (D-14): the export models are built from named
    row attributes, never from the ORM row, and `response_model` is the second line
    of defence. No account link, email, phone or timestamp is exported. D-14's
    description and type fields are omitted because the clinic and department schemas
    have no such columns, and the flag is exported as `is_active` (owner decision 2,
    2026-12-07, an amendment of D-14).
  * Keyset paging by primary key (D-15): `limit` 1..500 (default 100), `after` is the
    previous page's `next_after`. Unlike the public list routes (offset/limit with a
    total) this internal export carries no total and is stable under concurrent
    writes: no duplicates and no shifting. Caveat: ids are random UUIDs, so a row
    inserted mid-walk with an id below the cursor is seen on the next walk, not this
    one. Deactivated rows are returned with `is_active: false` by default
    (`include_inactive=true`) so the consumer can retire them; `include_inactive=false`
    hides them.
  * Logs carry entity, count, has_more and outcome only, never a name (D-13).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from libs.auth.internal import InternalCaller, clinic_scope_permits, require_internal_caller
from libs.auth.roles import Role
from libs.observability.logging import get_logger
from services.organization.db import get_db
from services.organization.repository import org_repo

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)

log = get_logger(__name__)


class ClinicRef(BaseModel):
    id: uuid.UUID
    is_active: bool
    # IANA zone name (plan 02-03): Scheduling interprets availability templates
    # in it (D-01). Rows written before validation existed are returned as stored.
    timezone: str


class DepartmentRef(BaseModel):
    id: uuid.UUID
    clinic_id: uuid.UUID
    is_active: bool


class ClinicExport(BaseModel):
    id: uuid.UUID
    name: str
    timezone: str
    is_active: bool


class ClinicCatalogPage(BaseModel):
    items: list[ClinicExport]
    next_after: uuid.UUID | None


class DepartmentExport(BaseModel):
    id: uuid.UUID
    clinic_id: uuid.UUID
    name: str
    is_active: bool


class DepartmentCatalogPage(BaseModel):
    items: list[DepartmentExport]
    next_after: uuid.UUID | None


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")


@router.get("/clinics/{clinic_id}", response_model=ClinicRef)
async def lookup_clinic(
    clinic_id: uuid.UUID,
    caller: InternalCaller = Depends(
        require_internal_caller(Role.ADMIN, Role.FRONT_DESK, audience="organization", allowed_services=frozenset({"identity", "scheduling"}))
    ),
    db: AsyncSession = Depends(get_db),
) -> ClinicRef:
    clinic = await org_repo.get_clinic(db, clinic_id)
    if clinic is None or not clinic_scope_permits(caller, clinic.id):
        log.info("internal.clinic_lookup", clinic_id=str(clinic_id), outcome="not_found")
        raise _not_found()

    log.info("internal.clinic_lookup", clinic_id=str(clinic.id), outcome="found")
    return ClinicRef(id=clinic.id, is_active=clinic.is_active, timezone=clinic.timezone)


@router.get("/departments/{department_id}", response_model=DepartmentRef)
async def lookup_department(
    department_id: uuid.UUID,
    caller: InternalCaller = Depends(
        require_internal_caller(Role.ADMIN, Role.PROVIDER, audience="organization", allowed_services=frozenset({"scheduling"}))
    ),
    db: AsyncSession = Depends(get_db),
) -> DepartmentRef:
    department = await org_repo.get_department(db, department_id)
    if department is None or not clinic_scope_permits(caller, department.clinic_id):
        log.info("internal.department_lookup", department_id=str(department_id), outcome="not_found")
        raise _not_found()

    log.info("internal.department_lookup", department_id=str(department.id), outcome="found")
    return DepartmentRef(
        id=department.id, clinic_id=department.clinic_id, is_active=department.is_active
    )


@router.get("/catalog/clinics", response_model=ClinicCatalogPage)
async def export_clinics(
    limit: int = Query(default=100, ge=1, le=500),
    after: uuid.UUID | None = Query(default=None),
    include_inactive: bool = Query(default=True),
    _caller: InternalCaller = Depends(
        require_internal_caller(audience="organization", allowed_services=frozenset({"knowledge"}))
    ),
    db: AsyncSession = Depends(get_db),
) -> ClinicCatalogPage:
    """One keyset page of clinics for the knowledge service (D-14, D-15)."""
    clinics, next_after = await org_repo.page_clinics(
        db, after=after, limit=limit, include_inactive=include_inactive
    )
    items = [
        ClinicExport(id=c.id, name=c.name, timezone=c.timezone, is_active=c.is_active)
        for c in clinics
    ]
    log.info(
        "internal.catalog_export",
        entity="clinic",
        count=len(items),
        has_more=next_after is not None,
        outcome="ok",
    )
    return ClinicCatalogPage(items=items, next_after=next_after)


@router.get("/catalog/departments", response_model=DepartmentCatalogPage)
async def export_departments(
    limit: int = Query(default=100, ge=1, le=500),
    after: uuid.UUID | None = Query(default=None),
    include_inactive: bool = Query(default=True),
    _caller: InternalCaller = Depends(
        require_internal_caller(audience="organization", allowed_services=frozenset({"knowledge"}))
    ),
    db: AsyncSession = Depends(get_db),
) -> DepartmentCatalogPage:
    """One keyset page of departments for the knowledge service (D-14, D-15)."""
    departments, next_after = await org_repo.page_departments(
        db, after=after, limit=limit, include_inactive=include_inactive
    )
    items = [
        DepartmentExport(id=d.id, clinic_id=d.clinic_id, name=d.name, is_active=d.is_active)
        for d in departments
    ]
    log.info(
        "internal.catalog_export",
        entity="department",
        count=len(items),
        has_more=next_after is not None,
        outcome="ok",
    )
    return DepartmentCatalogPage(items=items, next_after=next_after)
