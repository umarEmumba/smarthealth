"""Idempotent catalog seed for the two corpus clinics (plan 05-08, A2, owner-confirmed A24).

The corpus documents describe two clinics, their departments, providers and weekly schedules
(`scripts.corpus_content.CATALOG_SEED`). This script makes the live catalog agree with them,
through the PUBLISHED gateway as an admin, exactly as an external client would:

  1. logs in (env CORPUS_SEED_ADMIN_EMAIL / CORPUS_SEED_ADMIN_PASSWORD; the password is read from
     the environment only and never printed);
  2. lists the active clinics (paged) and then the departments, providers and availability
     templates of the seeded clinics;
  3. `plan_seed` (pure) returns only the creations that are missing, matching existing active rows
     by exact name: clinic name, department name within the clinic, provider full name within the
     department, template by day_of_week, start_time and end_time;
  4. creates the missing rows through POST /api/clinics, /api/clinics/{id}/departments,
     /api/providers and /api/providers/{id}/availability.

A second run creates nothing. Two active clinics with the same seed name stop the run with a
`SeedError` naming the slug (a third is never created). Provider availability templates use a
fixed `effective_from` and a 30 minute slot so the seed is deterministic.

Usage:
    CORPUS_SEED_ADMIN_EMAIL=... CORPUS_SEED_ADMIN_PASSWORD=... \\
        python scripts/seed_corpus_clinics.py [--gateway-url URL]

stdout carries counts only. Exit codes: 0 success, 1 a failure talking to the gateway, 2 a missing
admin variable. LOCAL STACK ONLY.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Repo root on sys.path (bootstrap_admin.py precedent), so the script works when invoked by path.
_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT))

import httpx  # noqa: E402

from scripts.corpus_content import CATALOG_SEED, ClinicSeed  # noqa: E402

MANIFEST_PATH = _REPO_ROOT / "data" / "corpus" / "manifest.json"
ADMIN_ENV = ("CORPUS_SEED_ADMIN_EMAIL", "CORPUS_SEED_ADMIN_PASSWORD")
DEFAULT_GATEWAY_URL = "http://localhost:8000"
EFFECTIVE_FROM = "2026-01-01"
SLOT_DURATION_MINUTES = 30
PAGE_LIMIT = 200
TOKEN_REFRESH_SECONDS = 10 * 60  # access tokens live 15 minutes
RATE_LIMIT_RETRIES = 6
RATE_LIMIT_WAIT_SECONDS = 10.0

Window = tuple[int, str, str]  # (day_of_week, "HH:MM", "HH:MM")


class SeedError(RuntimeError):
    """A failure the operator can act on; the message never carries a secret."""


@dataclass
class ExistingCatalog:
    """What the live catalog already holds for the seeded names (active rows only)."""

    clinics: Mapping[str, Collection[str]] = field(default_factory=dict)  # name -> clinic ids
    departments: Mapping[tuple[str, str], Collection[str]] = field(default_factory=dict)  # (clinic id, name)
    providers: Mapping[tuple[str, str], Collection[str]] = field(default_factory=dict)  # (department id, name)
    templates: Mapping[str, Collection[Window]] = field(default_factory=dict)  # provider id -> windows


@dataclass(frozen=True)
class SeedAction:
    """One missing creation. `kind` is clinic, department, provider or template; the fields below
    name the parents by seed name, so the executor resolves ids at run time."""

    kind: str
    clinic_slug: str
    department: str | None = None
    provider: str | None = None
    window: Window | None = None


def plan_seed(
    existing: ExistingCatalog,
    clinics: Mapping[str, str],
    seed: Mapping[str, ClinicSeed],
) -> list[SeedAction]:
    """Only the creations that are missing, parents before children (pure).

    `clinics` maps slug -> clinic name (the manifest); `seed` maps slug -> its roster. Two active
    clinics with one seed name raise `SeedError` naming the slug."""
    actions: list[SeedAction] = []
    for slug, roster in seed.items():
        name = clinics[slug]
        clinic_ids = list(existing.clinics.get(name, ()))
        if len(clinic_ids) > 1:
            raise SeedError(f"{slug}: {len(clinic_ids)} active clinics are named like the seed clinic")
        clinic_id = clinic_ids[0] if clinic_ids else None
        if clinic_id is None:
            actions.append(SeedAction("clinic", slug))
        for department in roster.departments:
            department_ids = (
                list(existing.departments.get((clinic_id, department.name), ())) if clinic_id else []
            )
            department_id = department_ids[0] if department_ids else None
            if department_id is None:
                actions.append(SeedAction("department", slug, department.name))
            for provider in department.providers:
                provider_ids = (
                    list(existing.providers.get((department_id, provider.full_name), ()))
                    if department_id
                    else []
                )
                provider_id = provider_ids[0] if provider_ids else None
                if provider_id is None:
                    actions.append(SeedAction("provider", slug, department.name, provider.full_name))
                present = set(existing.templates.get(provider_id, ())) if provider_id else set()
                for window in provider.weekly:
                    if window not in present:
                        actions.append(
                            SeedAction("template", slug, department.name, provider.full_name, window)
                        )
    return actions


# --- gateway access ----------------------------------------------------------------------------


class _Gateway:
    """An admin session: login, renewal before expiry, one retry rule for the gateway's 429."""

    def __init__(self, client: httpx.AsyncClient, email: str, password: str) -> None:
        self._client, self._email, self._password = client, email, password
        self._token = ""
        self._obtained = 0.0

    async def _headers(self) -> dict[str, str]:
        if not self._token or time.monotonic() - self._obtained > TOKEN_REFRESH_SECONDS:
            response = await self._send("POST", "/api/auth/login", json={"email": self._email, "password": self._password})
            self._token = _expect(response, 200, "login")["access_token"]
            self._obtained = time.monotonic()
        return {"Authorization": f"Bearer {self._token}"}

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                response = await self._client.request(method, path, **kwargs)
            except httpx.HTTPError as exc:
                raise SeedError(f"{method} {path}: {type(exc).__name__}") from exc
            if response.status_code != 429 or attempt == RATE_LIMIT_RETRIES:
                return response
            await asyncio.sleep(RATE_LIMIT_WAIT_SECONDS)
        raise AssertionError("unreachable")  # pragma: no cover

    async def get(self, path: str, **params: Any) -> httpx.Response:
        return await self._send("GET", path, headers=await self._headers(), params=params or None)

    async def post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        return await self._send("POST", path, headers=await self._headers(), json=body)


def _expect(response: httpx.Response, status: int, what: str) -> Any:
    if response.status_code != status:
        # Status and a short body only; request bodies (credentials) are never echoed.
        raise SeedError(f"{what}: expected {status}, got {response.status_code}: {response.text[:200]}")
    return response.json()


def _window_of(row: Mapping[str, Any]) -> Window:
    return (int(row["day_of_week"]), str(row["start_time"])[:5], str(row["end_time"])[:5])


async def _active_clinics_named(gateway: _Gateway, names: Collection[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    offset = 0
    while True:
        rows = _expect(await gateway.get("/api/clinics", limit=PAGE_LIMIT, offset=offset), 200, "list clinics")
        for row in rows:
            if row["name"] in names and row.get("is_active", True):
                found.setdefault(row["name"], []).append(row["id"])
        if len(rows) < PAGE_LIMIT:
            return found
        offset += PAGE_LIMIT


async def _read_existing(gateway: _Gateway, clinics: Mapping[str, str]) -> ExistingCatalog:
    clinic_ids = await _active_clinics_named(gateway, set(clinics.values()))
    departments: dict[tuple[str, str], list[str]] = {}
    providers: dict[tuple[str, str], list[str]] = {}
    templates: dict[str, list[Window]] = {}
    for ids in clinic_ids.values():
        if len(ids) != 1:
            continue  # plan_seed raises for a duplicate; nothing below it is read
        clinic_id = ids[0]
        rows = _expect(await gateway.get(f"/api/clinics/{clinic_id}/departments"), 200, "list departments")
        for department in rows:
            departments.setdefault((clinic_id, department["name"]), []).append(department["id"])
            offset = 0
            while True:
                page = _expect(
                    await gateway.get(
                        "/api/providers", department_id=department["id"], limit=PAGE_LIMIT, offset=offset
                    ),
                    200,
                    "list providers",
                )
                for provider in page:
                    providers.setdefault((department["id"], provider["full_name"]), []).append(provider["id"])
                    avail = _expect(
                        await gateway.get(f"/api/providers/{provider['id']}/availability"),
                        200,
                        "list availability",
                    )
                    templates.setdefault(provider["id"], []).extend(_window_of(t) for t in avail)
                if len(page) < PAGE_LIMIT:
                    break
                offset += PAGE_LIMIT
    return ExistingCatalog(clinics=clinic_ids, departments=departments, providers=providers, templates=templates)


async def seed_catalog(client: httpx.AsyncClient, admin_email: str, admin_password: str) -> dict[str, int]:
    """Create what is missing; returns the number created per kind (all zero on a second run)."""
    manifest = json.loads(MANIFEST_PATH.read_text())
    clinics: dict[str, str] = dict(manifest["clinics"])
    gateway = _Gateway(client, admin_email, admin_password)

    existing = await _read_existing(gateway, clinics)
    actions = plan_seed(existing, clinics, CATALOG_SEED)

    created = {"clinics": 0, "departments": 0, "providers": 0, "templates": 0}
    clinic_ids: dict[str, str] = {slug: ids[0] for slug, name in clinics.items() if (ids := list(existing.clinics.get(name, ())))}
    department_ids: dict[tuple[str, str], str] = {}
    provider_ids: dict[tuple[str, str, str], str] = {}
    for slug, clinic_id in clinic_ids.items():
        for (cid, dname), ids in existing.departments.items():
            if cid == clinic_id:
                department_ids[(slug, dname)] = next(iter(ids))
    for (did, pname), ids in existing.providers.items():
        for (slug, dname), known in department_ids.items():
            if known == did:
                provider_ids[(slug, dname, pname)] = next(iter(ids))

    for action in actions:
        slug = action.clinic_slug
        if action.kind == "clinic":
            body = _expect(
                await gateway.post(
                    "/api/clinics", {"name": clinics[slug], "timezone": CATALOG_SEED[slug].timezone}
                ),
                201,
                "create clinic",
            )
            clinic_ids[slug] = body["id"]
            created["clinics"] += 1
        elif action.kind == "department":
            assert action.department is not None
            body = _expect(
                await gateway.post(f"/api/clinics/{clinic_ids[slug]}/departments", {"name": action.department}),
                201,
                "create department",
            )
            department_ids[(slug, action.department)] = body["id"]
            created["departments"] += 1
        elif action.kind == "provider":
            assert action.department is not None and action.provider is not None
            roster = next(d for d in CATALOG_SEED[slug].departments if d.name == action.department)
            specs = next(p for p in roster.providers if p.full_name == action.provider)
            body = _expect(
                await gateway.post(
                    "/api/providers",
                    {
                        "department_id": department_ids[(slug, action.department)],
                        "full_name": action.provider,
                        "specialties": list(specs.specialties),
                    },
                ),
                201,
                "create provider",
            )
            provider_ids[(slug, action.department, action.provider)] = body["id"]
            created["providers"] += 1
        else:
            assert action.department is not None and action.provider is not None and action.window is not None
            day, start, end = action.window
            _expect(
                await gateway.post(
                    f"/api/providers/{provider_ids[(slug, action.department, action.provider)]}/availability",
                    {
                        "day_of_week": day,
                        "start_time": start,
                        "end_time": end,
                        "slot_duration_minutes": SLOT_DURATION_MINUTES,
                        "effective_from": EFFECTIVE_FROM,
                    },
                ),
                201,
                "create availability template",
            )
            created["templates"] += 1
    return created


async def _run(gateway_url: str, email: str, password: str) -> dict[str, int]:
    async with httpx.AsyncClient(base_url=gateway_url.rstrip("/"), timeout=30.0) as client:
        return await seed_catalog(client, email, password)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the two corpus clinics (idempotent).")
    parser.add_argument("--gateway-url", default=os.environ.get("SMARTHEALTH_GATEWAY_URL", DEFAULT_GATEWAY_URL))
    args = parser.parse_args(argv)

    email, password = os.environ.get(ADMIN_ENV[0]), os.environ.get(ADMIN_ENV[1])
    if not email or not password:
        print(f"missing environment variable(s): {', '.join(n for n in ADMIN_ENV if not os.environ.get(n))}", file=sys.stderr)
        return 2
    try:
        created = asyncio.run(_run(args.gateway_url, email, password))
    except SeedError as exc:
        print(f"seed failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(created))
    return 0


if __name__ == "__main__":
    sys.exit(main())
