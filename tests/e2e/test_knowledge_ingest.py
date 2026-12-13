"""Real-stack ingestion checks (plan 05-08, ING-05, ING-04, ING-03; ROADMAP Phase 5 criteria 2 to 4).

Nothing runs in-process except the assertions. A corpus run is started the way an operator starts
it: the CLI inside the `knowledge-worker` container (`docker compose exec`), against the real
Temporal server, embedder, Organization and Provider exports. The checks then read:

* Temporal's own visibility (`describe` of `ingest-corpus` and of every child workflow);
* the knowledge store through `settings.database_url` (the published localhost Postgres port);
* the catalog owners' databases read-only through `docker compose exec postgres psql`, to compute
  the active entity sets independently of the CLI (A23).

Run (stack up): `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_ingest.py -m e2e`.
Without a reachable gateway the tests skip, unless `SMARTHEALTH_E2E_REQUIRE_STACK=1`, in which
case they fail so a missing stack is never green. All data is synthetic. The admin password and
the CLI output carry no secret and no chunk text; failures print ids and counts only.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import subprocess
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
import yaml
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool
from temporalio.client import Client
from temporalio.service import RPCError
from temporalio.api.enums.v1 import WorkflowExecutionStatus

from scripts.seed_corpus_clinics import seed_catalog
from services.knowledge.chunking.chunker import CHUNKER_VERSION
from services.knowledge.config import settings
from services.knowledge.phi_guard import find_patient_shaped
from services.knowledge.workflows.contracts import CATALOG_ENTITY_TYPES, RECORD_FAILURE_SAMPLE
from tests.conftest import insert_admin_user, unique_email

pytestmark = pytest.mark.e2e

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"
MANIFEST = json.loads((REPO_ROOT / "data" / "corpus" / "manifest.json").read_text())
GATEWAY_URL = os.environ.get("SMARTHEALTH_GATEWAY_URL", "http://localhost:8000").rstrip("/")
TEMPORAL_ADDRESS = os.environ.get("SMARTHEALTH_TEMPORAL_ADDRESS", "localhost:7233")
CLI_HANG_GUARD_SECONDS = 3600  # a failure bound, not an estimate
EXPECTED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
CORPUS_CLINIC_NAMES = tuple(MANIFEST["clinics"].values())
DOCUMENT_IDS = [d["document_id"] for d in MANIFEST["documents"]]
ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
SLOT_WORD = re.compile(r"\bslots?\b", re.IGNORECASE)
FORBIDDEN_COLUMN_PARTS = ("patient", "appointment", "slot")
ORDINAL = re.compile(r"^record(?:-(\d+))?$")

# Shared between the full-run and repeat-run tests so a settled run is not repeated needlessly.
_STATE: dict[str, Any] = {}


# --- helpers ---------------------------------------------------------------------------------


@pytest_asyncio.fixture
async def gateway() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=GATEWAY_URL, timeout=30.0) as http:
        try:
            await http.get("/health")
        except httpx.TransportError as exc:
            message = f"gateway not reachable at {GATEWAY_URL} ({type(exc).__name__}); start the stack first"
            if os.environ.get("SMARTHEALTH_E2E_REQUIRE_STACK") == "1":
                pytest.fail(message)
            pytest.skip(message)
        yield http


def _compose_scope() -> str:
    compose = yaml.safe_load(COMPOSE_FILE.read_text())
    return str(compose["services"]["knowledge-worker"]["environment"]["KNOWLEDGE_CATALOG_SCOPE"])


def _run_cli() -> dict[str, Any]:
    """One full corpus run through the CLI inside the worker container; the parsed stdout object."""
    completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [
            "docker",
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "exec",
            "-T",
            "knowledge-worker",
            "python",
            "-m",
            "services.knowledge.ingest_cli",
        ],
        capture_output=True,
        text=True,
        timeout=CLI_HANG_GUARD_SECONDS,
        check=False,
    )
    lines = [line for line in completed.stdout.strip().splitlines() if line.strip()]
    assert lines, f"CLI printed nothing on stdout (exit {completed.returncode}): {completed.stderr[-400:]}"
    result = json.loads(lines[-1])
    assert len(lines) == 1, "stdout must carry exactly one JSON object"
    assert completed.returncode == 0, f"CLI exit {completed.returncode}: {json.dumps(result)[:800]}"
    return result


def _psql(database: str, sql: str) -> list[str]:
    """Read-only psql through the postgres container; unaligned, tuples only."""
    assert '"' not in sql
    completed = subprocess.run(  # noqa: S603 - fixed argv; sql is a literal in this file
        [
            "docker",
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "exec",
            "-T",
            "postgres",
            "sh",
            "-c",
            f'psql -U "$POSTGRES_USER" -d {database} -At -c "{sql}"',
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, f"psql {database} failed: {completed.stderr[-300:]}"
    return [line for line in completed.stdout.splitlines() if line]


def _ids(database: str, sql: str) -> set[str]:
    return set(_psql(database, sql))


def _pairs(database: str, sql: str) -> list[tuple[str, str]]:
    out = []
    for line in _psql(database, sql):
        left, right = line.split("|")
        out.append((left, right))
    return out


def _active_entity_ids(corpus_only: bool = False) -> dict[str, set[str]]:
    """Active clinics, active departments of active clinics, active providers of those
    departments, read independently of the CLI (A23). `corpus_only` restricts to the seeded
    corpus clinics and what sits under them."""
    names = ",".join(f"'{name}'" for name in CORPUS_CLINIC_NAMES)
    clinics = _ids("organization_db", "select id from clinics where is_active")
    corpus_clinics = _ids("organization_db", f"select id from clinics where is_active and name in ({names})")
    dept_rows = _pairs(
        "organization_db",
        "select d.id, d.clinic_id from departments d join clinics c on c.id = d.clinic_id "
        "where d.is_active and c.is_active",
    )
    departments = {did for did, _ in dept_rows}
    corpus_departments = {did for did, cid in dept_rows if cid in corpus_clinics}
    provider_rows = _pairs("provider_db", "select id, department_id from providers where is_active")
    providers = {pid for pid, did in provider_rows if did in departments}
    corpus_providers = {pid for pid, did in provider_rows if did in corpus_departments}
    if corpus_only:
        return {"clinics": corpus_clinics, "departments": corpus_departments, "providers": corpus_providers}
    return {"clinics": clinics, "departments": departments, "providers": providers}


def _part_number(ordinal: str) -> int:
    """`record` is part 1, `record-2` part 2, ... (A23)."""
    match = ORDINAL.match(ordinal)
    assert match is not None, f"unexpected catalog ordinal {ordinal!r}"
    return 1 if match.group(1) is None else int(match.group(1))


def _engine():
    return create_async_engine(settings.database_url, poolclass=NullPool)


async def _snapshot(conn: AsyncConnection) -> dict[str, list[tuple[Any, ...]]]:
    snaps: dict[str, list[tuple[Any, ...]]] = {}
    chunks = await conn.execute(text("select id, xmin::text, generation_id from chunks order by id"))
    snaps["chunks"] = [tuple(row) for row in chunks]
    gens = await conn.execute(text("select id, xmin::text from generations order by id"))
    snaps["generations"] = [tuple(row) for row in gens]
    docs = await conn.execute(text("select id, xmin::text from documents order by id"))
    snaps["documents"] = [tuple(row) for row in docs]
    return snaps


async def _temporal() -> Client:
    return await Client.connect(TEMPORAL_ADDRESS)


async def _assert_completed(client: Client, workflow_id: str) -> None:
    description = await client.get_workflow_handle(workflow_id).describe()
    assert description.status is not None
    assert description.status.value == WorkflowExecutionStatus.WORKFLOW_EXECUTION_STATUS_COMPLETED, (
        f"{workflow_id}: {description.status.name}"
    )


async def _ensure_seed(gateway: httpx.AsyncClient) -> dict[str, int]:
    # A caller that already holds an admin account (SMARTHEALTH_E2E_ADMIN_EMAIL and _PASSWORD, as the
    # Phase 7 freshness e2e documents) supplies it, so no further account is created in identity_db.
    email, password = os.environ.get("SMARTHEALTH_E2E_ADMIN_EMAIL"), os.environ.get("SMARTHEALTH_E2E_ADMIN_PASSWORD")
    if not (email and password):
        email, password = unique_email("e2e-corpus-seed"), secrets.token_urlsafe(24)
        await insert_admin_user(email, password)
    return await seed_catalog(gateway, email, password)


KNOWLEDGE_SCHEDULE_IDS = ("knowledge-catalog-sync-drain", "knowledge-catalog-sync-full")
SCHEDULE_QUIET_SECONDS = 300  # a failure bound for an open ingest-corpus run, not an estimate


async def _set_schedules_paused(paused: bool, only: tuple[str, ...] = KNOWLEDGE_SCHEDULE_IDS) -> list[str]:
    """Pause (only those running now) or unpause the named knowledge Schedules that exist; the ids changed."""
    client = await _temporal()
    changed: list[str] = []
    for schedule_id in only:
        handle = client.get_schedule_handle(schedule_id)
        try:
            description = await handle.describe()
        except RPCError:
            continue  # Phase 7 is not rolled out on this stack: nothing to pause
        if paused and not description.schedule.state.paused:
            await handle.pause(note="phase 5 ingest e2e")
            changed.append(schedule_id)
        elif not paused:
            await handle.unpause(note="phase 5 ingest e2e (done)")
            changed.append(schedule_id)
    return changed


async def _wait_for_ingest_run_to_close() -> None:
    """Wait for an open `ingest-corpus` run (a CLI run or a sync round's child) to close."""
    client = await _temporal()
    deadline = asyncio.get_running_loop().time() + SCHEDULE_QUIET_SECONDS
    while True:
        try:
            description = await client.get_workflow_handle("ingest-corpus").describe()
        except RPCError:
            return  # never started on this stack
        if description.status is None or description.status.value != WorkflowExecutionStatus.WORKFLOW_EXECUTION_STATUS_RUNNING:
            return
        assert asyncio.get_running_loop().time() < deadline, "an ingest-corpus run stayed open"
        await asyncio.sleep(3)


@pytest.fixture(scope="module", autouse=True)
def knowledge_schedules_paused() -> Iterator[None]:
    """Phase 7 Schedules start an `ingest-corpus` child every 30 s and 15 min; pause both for this
    module so a sync round cannot interleave with the CLI runs and snapshots below, wait for any
    open run to close, and unpause in teardown even when a test failed (T-07-34)."""
    changed = asyncio.run(_set_schedules_paused(True))
    try:
        asyncio.run(_wait_for_ingest_run_to_close())
        yield
    finally:
        if changed:
            asyncio.run(_set_schedules_paused(False, tuple(changed)))


# --- tests -----------------------------------------------------------------------------------


async def test_seed_is_idempotent(gateway: httpx.AsyncClient) -> None:
    await _ensure_seed(gateway)  # the first call may create or may find everything in place
    second = await _ensure_seed(gateway)
    assert second == {"clinics": 0, "departments": 0, "providers": 0, "templates": 0}, second


async def test_full_run_is_visible_in_temporal_and_the_store(gateway: httpx.AsyncClient) -> None:
    await _ensure_seed(gateway)
    scope = _compose_scope()

    result = await asyncio.to_thread(_run_cli)
    _STATE["settled"] = result

    # --- the CLI result
    assert result["status"] == "completed", result
    assert result["failures"] == [], result["failures"]
    by_source = {(r["source_kind"], r["source_id"]): r for r in result["results"]}
    for document_id in DOCUMENT_IDS:
        assert ("document", document_id) in by_source, f"missing result for {document_id}"
    for entity in CATALOG_ENTITY_TYPES:
        assert ("catalog", entity) in by_source, f"missing catalog result for {entity}"
    assert all(r["status"] != "failed" for r in result["results"]), [
        (r["source_id"], r["error_type"]) for r in result["results"] if r["status"] == "failed"
    ]
    counts = result["catalog_counts"]
    assert set(counts) == set(CATALOG_ENTITY_TYPES)
    record_failures = result["record_failures"]
    assert len(record_failures["sample"]) <= RECORD_FAILURE_SAMPLE
    assert sum(record_failures["by_type"].values()) == record_failures["count"]
    assert record_failures["count"] == sum(c["failed"] for c in counts.values())

    # --- Temporal visibility
    client = await _temporal()
    await _assert_completed(client, "ingest-corpus")
    for document_id in DOCUMENT_IDS:
        await _assert_completed(client, f"ingest-document-{document_id}")
    for entity in CATALOG_ENTITY_TYPES:
        await _assert_completed(client, f"ingest-catalog-{entity}")

    # --- independent active sets
    active = _active_entity_ids(corpus_only=scope != "all")
    corpus = _active_entity_ids(corpus_only=True)

    engine = _engine()
    try:
        async with engine.connect() as conn:
            # embedded, budgeted, versioned
            row = (
                await conn.execute(
                    text(
                        "select count(*), "
                        "count(*) filter (where c.embedding is null), "
                        "coalesce(max(c.token_count), 0), "
                        "count(*) filter (where c.model <> :model), "
                        "count(*) filter (where c.dimension <> 384), "
                        "count(*) filter (where c.content_hash !~ '^[0-9a-f]{64}$'), "
                        "count(*) filter (where c.chunker_version <> :cv) "
                        "from chunks c join generations g on g.id = c.generation_id where g.status = 'active'"
                    ),
                    {"model": EXPECTED_MODEL, "cv": CHUNKER_VERSION},
                )
            ).one()
            total, unembedded, max_tokens, wrong_model, wrong_dim, bad_hash, bad_version = row
            assert total > 0
            assert unembedded == 0, f"{unembedded} active chunks without an embedding"
            assert max_tokens <= 200, f"max token_count {max_tokens}"
            assert (wrong_model, wrong_dim, bad_hash, bad_version) == (0, 0, 0, 0), row

            # A19 page rule
            doc_bad = (
                await conn.execute(
                    text(
                        "select count(*) from chunks c join generations g on g.id = c.generation_id "
                        "where g.status = 'active' and g.source_kind = 'document' and "
                        "(c.page is null or c.page < 1 or c.section is null or c.section = '')"
                    )
                )
            ).scalar_one()
            assert doc_bad == 0, f"{doc_bad} active document chunks without a page or section"
            cat_page = (
                await conn.execute(
                    text(
                        "select count(*) from chunks c join generations g on g.id = c.generation_id "
                        "where g.status = 'active' and g.source_kind = 'catalog' and c.page is not null"
                    )
                )
            ).scalar_one()
            assert cat_page == 0, f"{cat_page} catalog chunks carry a page (no page may be fabricated)"

            # stored entity ids per catalog type, and the ordinals of each
            stored: dict[str, set[str]] = {}
            ordinals: dict[str, dict[str, list[str]]] = {}
            for entity in CATALOG_ENTITY_TYPES:
                rows = await conn.execute(
                    text(
                        "select c.document_id, c.ordinal from chunks c join generations g on g.id = c.generation_id "
                        "where g.status = 'active' and g.source_kind = 'catalog' and g.source_id = :entity"
                    ),
                    {"entity": entity},
                )
                per: dict[str, list[str]] = {}
                for document_id, ordinal in rows:
                    per.setdefault(document_id, []).append(ordinal)
                ordinals[entity] = per
                stored[entity] = set(per)

            # every seeded corpus entity has at least one chunk and a gapless ordinal run (A23)
            for entity in CATALOG_ENTITY_TYPES:
                for entity_id in corpus[entity]:
                    parts = ordinals[entity].get(entity_id)
                    assert parts, f"seeded {entity} entity has no active chunk"
                    numbers = sorted(_part_number(o) for o in parts)
                    assert numbers == list(range(1, len(numbers) + 1)), f"ordinal gap for a seeded {entity} entity"

            # stored versus active per entity type (A23)
            failed_by_type = {entity: by_source[("catalog", entity)]["error_type"] for entity in CATALOG_ENTITY_TYPES}
            assert all(value is None for value in failed_by_type.values())
            for entity in CATALOG_ENTITY_TYPES:
                active_ids = active[entity]
                assert stored[entity] <= active_ids, (
                    f"{entity}: {len(stored[entity] - active_ids)} stored entities are not active"
                )
                assert len(stored[entity]) == counts[entity]["stored"], (entity, len(stored[entity]), counts[entity])
                assert len(active_ids) == counts[entity]["active"], (entity, len(active_ids), counts[entity])
                assert len(active_ids - stored[entity]) == counts[entity]["failed"], (
                    entity,
                    len(active_ids - stored[entity]),
                    counts[entity],
                )
                assert not (corpus[entity] - stored[entity]), f"a seeded {entity} entity is among the failed records"

            # every sampled failed record is active, unstored and outside the corpus clinics
            for entry in record_failures["sample"]:
                source_id, entity_id, error_type = entry.split(":")
                assert source_id in CATALOG_ENTITY_TYPES and error_type in {"UnsafeField", "PatientShapedText"}
                assert entity_id in active[source_id], "a sampled failed record is not an active entity"
                assert entity_id not in stored[source_id], "a sampled failed record has a stored chunk"
                assert entity_id not in corpus[source_id], "a failed record is a seeded corpus entity"

            # scope evidence (A14)
            corpus_clinics = corpus["clinics"]
            outside = (
                await conn.execute(
                    text(
                        "select count(*) from chunks c join generations g on g.id = c.generation_id "
                        "where g.status = 'active' and g.source_kind = 'catalog' "
                        "and c.clinic_id is not null and not (c.clinic_id::text = any(:corpus))"
                    ),
                    {"corpus": sorted(corpus_clinics)},
                )
            ).scalar_one()
            if scope == "all":
                assert outside >= 1, "scope all stored no catalog chunk outside the corpus clinics"
            else:
                assert outside == 0, "a waiver of D-18 was recorded but a non-corpus clinic is stored"

            # no patient, appointment or slot column (success criterion 3)
            columns = (
                await conn.execute(
                    text(
                        "select table_name, column_name from information_schema.columns "
                        "where table_schema = 'public' and table_name in ('generations', 'documents', 'chunks')"
                    )
                )
            ).all()
            offenders = [
                (t, c) for t, c in columns if any(part in c.lower() for part in FORBIDDEN_COLUMN_PARTS)
            ]
            assert offenders == [], offenders

            # no active chunk text is patient-shaped (A16)
            shaped = 0
            streamed = await conn.stream(
                text(
                    "select c.text from chunks c join generations g on g.id = c.generation_id where g.status = 'active'"
                ).execution_options(yield_per=2000)
            )
            async for (chunk_text,) in streamed:
                if find_patient_shaped(chunk_text) is not None:
                    shaped += 1
            assert shaped == 0, f"{shaped} active chunks trip the patient-shaped detector"

            # the seeded corpus clinics' catalog texts say nothing about slots or dates
            seeded_texts = await conn.stream(
                text(
                    "select c.text from chunks c join generations g on g.id = c.generation_id "
                    "where g.status = 'active' and g.source_kind = 'catalog' and c.clinic_id::text = any(:corpus)"
                ),
                {"corpus": sorted(corpus_clinics)},
            )
            seen = 0
            async for (chunk_text,) in seeded_texts:
                seen += 1
                assert SLOT_WORD.search(chunk_text) is None, "a seeded catalog chunk mentions a slot"
                assert ISO_DATE.search(chunk_text) is None, "a seeded catalog chunk carries an ISO date"
            assert seen > 0
    finally:
        await engine.dispose()


async def test_repeat_runs_write_nothing(gateway: httpx.AsyncClient) -> None:
    await _ensure_seed(gateway)
    if "settled" not in _STATE:
        _STATE["settled"] = await asyncio.to_thread(_run_cli)  # run A
    engine = _engine()
    try:
        async with engine.connect() as conn:
            before = await _snapshot(conn)
        run_b = await asyncio.to_thread(_run_cli)
        assert run_b["status"] == "completed"
        assert all(r["status"] == "unchanged" for r in run_b["results"]), [
            (r["source_id"], r["status"]) for r in run_b["results"] if r["status"] != "unchanged"
        ]
        async with engine.connect() as conn:
            after_b = await _snapshot(conn)
        assert after_b["chunks"] == before["chunks"], "run B changed a chunk row"
        assert after_b["generations"] == before["generations"], "run B changed a generations row"

        run_c = await asyncio.to_thread(_run_cli)
        assert all(r["status"] == "unchanged" for r in run_c["results"])
        async with engine.connect() as conn:
            after_c = await _snapshot(conn)
        assert after_c == after_b, "run C changed chunks, generations or documents"
    finally:
        await engine.dispose()
