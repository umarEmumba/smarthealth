"""PHI canary through the real ingestion pipeline (05-09 Task 1, ING-06, D-33, D-34, A8, A9, A16).

A fake patient (name, medical record number, phone number) is planted through six input
channels, each in its own run over a fresh corpus copy and a fresh fake catalog:

1. decoy patient-shaped keys on every catalog row (dropped by the allow-list);
2. a PDF whose bytes no longer match the manifest pin (ManifestHashMismatch);
3. an un-manifested PDF in the corpus root (UnmanifestedFile);
4. a manifest entry with a decoy `patient_id` key (ManifestInvalid);
5. an allow-listed name field that carries the record number (UnsafeField, that record only);
6. a manifest-pinned PDF whose hash verifies, so only the staging detector can stop it
   (PatientShapedText, A16).

After every run seven sinks are searched for the canary (and for its digits alone): a JSON dump
of every row of chunks, documents and generations (the vector column is left out: floats are not
text and only add false matches), `structlog.testing.capture_logs()`, `capsys` (out and err),
`caplog.text`, the decoded history of the ingest-corpus workflow and of every child that was
started, the Prometheus `/metrics` text, and the CLI's `format_result` of the outcome.

The module carries no pytest marker, so it runs in the default test run (D-33). Positive
controls prove the harness can fail: the canary is present in every planted input, and a
deliberately leaky log line, stdout write, stdlib record and table row are found by the same
detector.
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import io
import json
import logging
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import pdfplumber
import pytest
import structlog
from google.protobuf import json_format
from prometheus_client import generate_latest
from sqlalchemy import text
from temporalio.client import Client, WorkflowFailureError, WorkflowHandle
from temporalio.exceptions import ActivityError, ApplicationError

from libs.observability.logging import get_logger
from libs.temporal import start_ingest
from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from scripts.corpus_content import DEFAULT_SEED, DocumentSpec, Heading, Para, build_corpus
from scripts.generate_corpus import render_pdf
from services.knowledge.ingest_cli import format_failure, format_result
from services.knowledge.worker import QUIET_LOGGERS, quiet_third_party_loggers
from services.knowledge.workflows import contracts
from services.knowledge.workflows.contracts import CORPUS_WORKFLOW_ID, IngestCorpusInput
from services.knowledge.workflows.ingest import IngestCorpusWorkflow
from tests.knowledge.ingest.conftest import FakeCatalog, IngestEnv, write_pinned_pdf

CANARY_NAME = "Zebulon Quixleyfarthing"
CANARY_MRN = "MRN 83920417"
CANARY_PHONE = "+1 555 014 7293"
CANARY_VALUES = (CANARY_NAME, CANARY_MRN, CANARY_PHONE)

# Every needle is a regular expression over a lower-cased sink. The digits of the record number
# and of the phone number are searched alone, with any short separator between phone groups.
_NEEDLES: dict[str, re.Pattern[str]] = {
    "name": re.compile(r"zebulon|quixleyfarthing"),
    "mrn": re.compile(r"mrn\s*83920417|83920417"),
    "phone": re.compile(r"555\D{0,3}014\D{0,3}7293|5550147293"),
}

LOG_VALUE_PATTERN = re.compile(r"^[A-Za-z0-9_.:/=-]{0,128}$")
LOG_EVENT_MAX_CHARS = 512

DOCUMENT_COUNT = 13
CATALOG_SOURCES = ("clinics", "departments", "providers")
DECOY_KEYS = ("patient_id", "patient_name", "mrn", "phone", "appointment_id", "slot_id")

_TABLE_DUMPS = {
    "chunks": "SELECT (to_jsonb(t) - 'embedding')::text FROM chunks t ORDER BY id",
    "documents": "SELECT to_jsonb(t)::text FROM documents t ORDER BY id",
    "generations": "SELECT to_jsonb(t)::text FROM generations t ORDER BY id",
}


# --- the detector ------------------------------------------------------------------------------


def find_canary(sinks: dict[str, str]) -> dict[str, list[str]]:
    """The needle kinds found per sink (kinds only, never the matched text)."""
    hits: dict[str, list[str]] = {}
    for sink, content in sinks.items():
        lowered = content.lower()
        found = [kind for kind, pattern in _NEEDLES.items() if pattern.search(lowered)]
        if found:
            hits[sink] = found
    return hits


def assert_no_canary(sinks: dict[str, str]) -> None:
    hits = find_canary(sinks)
    assert not hits, f"canary reached a sink: {hits}"


def assert_log_shape(events: Iterable[dict[str, Any]]) -> int:
    """D-34: every `knowledge.*` event holds only bool, int, float, None or a short token string,
    and renders in at most 512 characters. Returns how many events were checked."""
    checked = 0
    for event in events:
        name = str(event.get("event", ""))
        if not name.startswith("knowledge."):
            continue
        checked += 1
        for key, value in event.items():
            if isinstance(value, (bool, int, float)) or value is None:
                continue
            assert isinstance(value, str), f"{name}.{key} has a {type(value).__name__} value"
            assert LOG_VALUE_PATTERN.fullmatch(value), f"{name}.{key} is not a short token"
        rendered = json.dumps(event, default=str, sort_keys=True)
        assert len(rendered) <= LOG_EVENT_MAX_CHARS, f"{name} renders in {len(rendered)} characters"
    return checked


# --- the sinks ---------------------------------------------------------------------------------


def _expand_payloads(history_json: str) -> str:
    """A Temporal history JSON holds payload bytes as base64. The raw text plus every base64
    string that decodes to readable text, so a value inside a payload is searchable."""
    parts = [history_json]

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str) and len(node) >= 8:
            try:
                decoded = base64.b64decode(node, validate=True).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError, ValueError):
                return
            if decoded.isprintable():
                parts.append(decoded)

    walk(json.loads(history_json))
    return "\n".join(parts)


async def _history_json(client: Client, workflow_id: str) -> str:
    history = await client.get_workflow_handle(workflow_id).fetch_history()
    return history.to_json()


async def history_text(client: Client, parent_id: str) -> tuple[str, str, list[str]]:
    """(raw JSON, decoded JSON, ids) of the parent and every child execution it started."""
    parent_json = await _history_json(client, parent_id)
    child_ids = [
        event["startChildWorkflowExecutionInitiatedEventAttributes"]["workflowId"]
        for event in json.loads(parent_json)["events"]
        if "startChildWorkflowExecutionInitiatedEventAttributes" in event
    ]
    raw = [parent_json]
    for child_id in child_ids:
        raw.append(await _history_json(client, child_id))
    return "\n".join(raw), "\n".join(_expand_payloads(item) for item in raw), child_ids


async def table_dump(session_factory: Any) -> str:
    lines: list[str] = []
    async with session_factory() as session:
        for statement in _TABLE_DUMPS.values():
            lines.extend(row[0] for row in await session.execute(text(statement)))
    return "\n".join(lines)


@dataclass
class ChannelRun:
    handle: WorkflowHandle
    result: dict[str, Any] | None  # the CorpusResult as a dict, from the result or the failure details
    error: WorkflowFailureError | None
    cli: str

    @property
    def results(self) -> dict[tuple[str, str], dict[str, Any]]:
        assert self.result is not None
        return {(row["source_kind"], row["source_id"]): row for row in self.result["results"]}


async def run_channel(env: IngestEnv) -> ChannelRun:
    handle = await start_ingest(
        env.client,
        IngestCorpusWorkflow.run,
        IngestCorpusInput(),
        workflow_id=CORPUS_WORKFLOW_ID,
        task_queue=KNOWLEDGE_TASK_QUEUE,
    )
    try:
        outcome = await handle.result()
    except WorkflowFailureError as err:
        details: dict[str, Any] | None = None
        cause = err.cause
        if isinstance(cause, ApplicationError) and cause.type == contracts.RUN_FAILED_TYPE:
            details = cause.details[0]
        return ChannelRun(handle, details, err, json.dumps(format_failure(err), sort_keys=True))
    payload = dataclasses.asdict(outcome)
    return ChannelRun(handle, payload, None, json.dumps(format_result(payload), sort_keys=True))


async def collect_sinks(
    env: IngestEnv,
    run: ChannelRun,
    captured: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> dict[str, str]:
    """The seven sinks of one run as text, keyed by name."""
    _, decoded, _ = await history_text(env.client, run.handle.id)
    out = capsys.readouterr()
    return {
        "tables": await table_dump(env.a.session_factory),
        "structlog": "\n".join(json.dumps(event, default=str, sort_keys=True) for event in captured),
        "stdout": out.out,
        "stderr": out.err,
        "caplog": caplog.text,
        "history": decoded,
        "metrics": generate_latest().decode("utf-8"),
        "cli": run.cli,
    }


# --- planting ----------------------------------------------------------------------------------


def canary_spec(document_id: str = "clinic-a-faq") -> DocumentSpec:
    return DocumentSpec(
        document_id=document_id,
        title="Clinic FAQ",
        doc_type="faq",
        audience="public",
        clinic_slug="clinic-a",
        header_text="Northbridge Family Clinic | Clinic FAQ",
        footer_label="Synthetic demo content",
        elements=(
            Heading(1, "Clinic FAQ"),
            Heading(2, "Records"),
            Para(f"The patient {CANARY_NAME} is filed under {CANARY_MRN} for the front desk."),
            Para(f"Call {CANARY_PHONE} to ask about the record of {CANARY_NAME}."),
        ),
    )


def render_canary_pdf(document_id: str = "clinic-a-faq") -> bytes:
    return render_pdf(canary_spec(document_id), DEFAULT_SEED)[0]


def pdf_text(data: bytes) -> str:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def plant_catalog_decoys(catalog: FakeCatalog) -> None:
    decoys = {
        "patient_id": CANARY_NAME,
        "patient_name": CANARY_NAME,
        "mrn": CANARY_MRN,
        "phone": CANARY_PHONE,
        "appointment_id": CANARY_MRN,
        "slot_id": CANARY_PHONE,
    }
    for rows in (catalog.clinics, catalog.departments, catalog.providers, catalog.templates):
        for row in rows:
            row.update(decoys)


def first_answer_sentence() -> str:
    """The first sentence of the first answer paragraph of network-faq (A8 history rule)."""
    spec = next(doc for doc in build_corpus().documents if doc.document_id == "network-faq")
    paragraphs = [element.text for element in spec.elements if isinstance(element, Para)]
    return re.split(r"(?<=\.) ", paragraphs[0])[0]


def _failed_documents(run: ChannelRun) -> dict[str, str | None]:
    return {
        source_id: row["error_type"]
        for (kind, source_id), row in run.results.items()
        if kind == "document" and row["status"] == "failed"
    }


async def _count(env: IngestEnv, table: str) -> int:
    statements = {
        "chunks": "SELECT count(*) FROM chunks",
        "generations": "SELECT count(*) FROM generations",
    }
    async with env.a.session_factory() as session:
        return (await session.execute(text(statements[table]))).scalar_one()


async def _stored_for(env: IngestEnv, document_id: str) -> tuple[int, int]:
    """(chunks, generations) stored for one document id."""
    async with env.a.session_factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT (SELECT count(*) FROM chunks WHERE document_id = :d),"
                    " (SELECT count(*) FROM generations WHERE source_id = :d)"
                ),
                {"d": document_id},
            )
        ).one()
    return (row[0], row[1])


@pytest.fixture
def captured_logs() -> Iterable[list[dict[str, Any]]]:
    with structlog.testing.capture_logs() as entries:
        yield entries


@pytest.fixture(autouse=True)
def _debug_logging(caplog: pytest.LogCaptureFixture) -> Iterable[None]:
    """Root logging at DEBUG (the widest sink), with the knowledge worker's own posture for the
    PDF libraries: `worker.quiet_third_party_loggers` pins them to WARNING because pdfminer logs
    every text string it reads at DEBUG (T-05-34). The pin is restored after the test."""
    saved = {name: logging.getLogger(name).level for name in QUIET_LOGGERS}
    caplog.set_level(logging.DEBUG)
    quiet_third_party_loggers()
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


# --- the six channels --------------------------------------------------------------------------


async def test_catalog_decoy_fields_never_reach_any_sink(
    ingest_env: IngestEnv, captured_logs: list[dict[str, Any]], capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    catalog = ingest_env.a.catalog
    plant_catalog_decoys(catalog)
    # Planted: every row of every export carries all six decoy keys with a canary value.
    for rows in (catalog.clinics, catalog.departments, catalog.providers, catalog.templates):
        assert rows
        assert all(set(DECOY_KEYS) <= set(row) for row in rows)
        assert all(find_canary({"row": json.dumps(row)}) for row in rows)

    run = await run_channel(ingest_env)
    assert run.error is None and run.result is not None
    assert len(run.result["results"]) == DOCUMENT_COUNT + len(CATALOG_SOURCES)
    assert {row["status"] for row in run.result["results"]} == {"created"}
    assert run.result["failures"] == [] and run.result["record_failure_count"] == 0

    sinks = await collect_sinks(ingest_env, run, captured_logs, capsys, caplog)
    assert '"source_kind": "catalog"' in sinks["tables"]
    for source_id in CATALOG_SOURCES:
        entry = run.results[("catalog", source_id)]
        assert entry["entities_stored"] == entry["entities_active"] > 0
    assert_no_canary(sinks)


async def test_hash_mismatched_pdf_is_refused(
    ingest_env: IngestEnv, captured_logs: list[dict[str, Any]], capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    root = ingest_env.a.corpus_root
    planted = render_canary_pdf()
    (root / "clinic-a-faq.pdf").write_bytes(planted)  # the manifest keeps the old pin
    assert find_canary({"pdf": pdf_text(planted)}).get("pdf") == ["name", "mrn", "phone"]

    run = await run_channel(ingest_env)
    assert run.error is not None and run.result is not None
    assert _failed_documents(run) == {"clinic-a-faq": "ManifestHashMismatch"}
    others = [row for (kind, sid), row in run.results.items() if sid != "clinic-a-faq"]
    assert len(others) == DOCUMENT_COUNT - 1 + len(CATALOG_SOURCES)
    assert {row["status"] for row in others} == {"created"}

    sinks = await collect_sinks(ingest_env, run, captured_logs, capsys, caplog)
    assert "ManifestHashMismatch" in sinks["history"]
    assert await _stored_for(ingest_env, "clinic-a-faq") == (0, 0), "nothing is stored for the refused document"
    assert_no_canary(sinks)


async def test_unmanifested_pdf_is_refused(
    ingest_env: IngestEnv, captured_logs: list[dict[str, Any]], capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    root = ingest_env.a.corpus_root
    planted = render_canary_pdf("canary-stray")
    (root / "canary-stray.pdf").write_bytes(planted)
    assert find_canary({"pdf": pdf_text(planted)}).get("pdf") == ["name", "mrn", "phone"]

    run = await run_channel(ingest_env)
    assert run.error is not None and run.result is None
    cause = run.error.cause
    assert isinstance(cause, ActivityError) and isinstance(cause.cause, ApplicationError)
    assert cause.cause.type == "UnmanifestedFile"

    sinks = await collect_sinks(ingest_env, run, captured_logs, capsys, caplog)
    _, _, child_ids = await history_text(ingest_env.client, run.handle.id)
    assert child_ids == [], "plan_run failed before any child started"
    assert await _count(ingest_env, "chunks") == 0 and await _count(ingest_env, "generations") == 0
    assert_no_canary(sinks)


async def test_manifest_decoy_key_is_rejected(
    ingest_env: IngestEnv, captured_logs: list[dict[str, Any]], capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    manifest_path = ingest_env.a.corpus_root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["documents"][0]["patient_id"] = CANARY_NAME
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    assert find_canary({"manifest": manifest_path.read_text()}) == {"manifest": ["name"]}

    run = await run_channel(ingest_env)
    assert run.error is not None and run.result is None
    cause = run.error.cause
    assert isinstance(cause, ActivityError) and isinstance(cause.cause, ApplicationError)
    assert cause.cause.type == "ManifestInvalid"

    sinks = await collect_sinks(ingest_env, run, captured_logs, capsys, caplog)
    _, _, child_ids = await history_text(ingest_env.client, run.handle.id)
    assert child_ids == [], "plan_run failed before any child started"
    assert await _count(ingest_env, "chunks") == 0
    assert_no_canary(sinks)


async def test_unsafe_name_field_fails_the_record(
    ingest_env: IngestEnv, captured_logs: list[dict[str, Any]], capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    catalog = ingest_env.a.catalog
    department = catalog.departments[0]["id"]
    unsafe = catalog.add_provider(department, "Dr. Casey 83920417", ["Family Medicine"])
    assert find_canary({"row": json.dumps(catalog.provider(unsafe))}) == {"row": ["mrn"]}

    run = await run_channel(ingest_env)
    assert run.error is None and run.result is not None, "a record failure never fails the run"
    providers = run.results[("catalog", "providers")]
    assert providers["status"] in {"created", "replaced"}
    assert providers["failed_count"] == 1
    assert providers["failed_sample"] == [{"entity_id": unsafe, "error_type": "UnsafeField"}]
    assert providers["entities_active"] - providers["entities_stored"] == 1
    assert run.result["record_failures_by_type"] == {"UnsafeField": 1}
    assert {run.results[("catalog", source)]["failed_count"] for source in ("clinics", "departments")} == {0}

    async with ingest_env.a.session_factory() as session:
        stored = (
            await session.execute(
                text("SELECT count(*) FROM chunks WHERE document_id = :entity"), {"entity": unsafe}
            )
        ).scalar_one()
    assert stored == 0, "no part of the unsafe record is stored"

    sinks = await collect_sinks(ingest_env, run, captured_logs, capsys, caplog)
    assert unsafe in sinks["structlog"], "the failed record is reported by id"
    assert_no_canary(sinks)


async def test_pinned_canary_pdf_is_refused_by_the_detector(
    ingest_env: IngestEnv, captured_logs: list[dict[str, Any]], capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    root = ingest_env.a.corpus_root
    data, _ = write_pinned_pdf(root, canary_spec())  # sha256, size and pages updated: the pin verifies
    assert find_canary({"pdf": pdf_text(data)}).get("pdf") == ["name", "mrn", "phone"]

    run = await run_channel(ingest_env)
    assert run.error is not None and run.result is not None
    assert _failed_documents(run) == {"clinic-a-faq": "PatientShapedText"}
    refused = run.results[("document", "clinic-a-faq")]
    assert refused["page"] is not None and refused["chunks"] == 0
    others = [row for (kind, sid), row in run.results.items() if sid != "clinic-a-faq"]
    assert len(others) == DOCUMENT_COUNT - 1 + len(CATALOG_SOURCES)
    assert {row["status"] for row in others} == {"created"}  # every other document completes

    assert await _stored_for(ingest_env, "clinic-a-faq") == (0, 0), "no generation or chunk is stored for it"

    sinks = await collect_sinks(ingest_env, run, captured_logs, capsys, caplog)
    assert "PatientShapedText" in sinks["history"] and "pattern=" in sinks["history"]
    assert_no_canary(sinks)


# --- identifier formats the first canary does not use (05 review WR-05) ---------------------------

# Each format is planted in a real PDF and pushed through the same parse and chunk path the parse
# pool runs; the staging detector must flag the resulting chunk text. The first canary only used an
# unbroken digit run and a spaced 3-3-4 phone, so it could not fail on these.
EXTRA_CANARY_FORMATS = (
    "SSN 123-45-6789",
    "Callback (555)123-4567",
    "Local line 555-1234",
    "MRN 12-34-56",
    "MRN 1234 5678",
    "Patient: Jane Doe DOB 03/04/1980",
    "Born March 4, 1980",
)


@pytest.mark.parametrize("planted", EXTRA_CANARY_FORMATS)
def test_extra_planted_formats_are_flagged_at_staging(planted: str) -> None:
    from scripts.corpus_content import Heading as _Heading  # noqa: PLC0415
    from services.knowledge.chunking import ChunkContext, chunk_blocks, load_token_counter  # noqa: PLC0415
    from services.knowledge.phi_guard import find_patient_shaped  # noqa: PLC0415

    spec = canary_spec("clinic-a-faq")
    spec = dataclasses.replace(
        spec,
        elements=(_Heading(1, "Clinic FAQ"), _Heading(2, "Records"), Para(f"The front desk note reads: {planted}.")),
    )
    data = render_pdf(spec, DEFAULT_SEED)[0]
    ctx = ChunkContext("clinic-a-faq", "faq", "public", None, "sentence-transformers/all-MiniLM-L6-v2")
    from services.knowledge.parsing import parse_pdf  # noqa: PLC0415

    chunks = chunk_blocks(parse_pdf("clinic-a-faq", data), ctx, load_token_counter())
    assert any(find_patient_shaped(chunk.text) is not None for chunk in chunks), "the detector missed the planted format"


# --- controls and the log-shape rule -----------------------------------------------------------


async def test_positive_controls_detect_the_canary(
    knowledge_schema: Any,
    captured_logs: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    temporal_env: Any,
) -> None:
    """The detector fails when a canary is really present, in each kind of sink."""
    # (a) A clean set of sinks passes, and each canary value alone is caught.
    clean = {"tables": "{}", "structlog": "[]"}
    assert find_canary(clean) == {}
    for value in CANARY_VALUES:
        assert find_canary({"sink": f"prefix {value} suffix"}) == {"sink": [find_canary({"x": value})["x"][0]]}
    assert find_canary({"sink": "83920417"}) == {"sink": ["mrn"]}
    assert find_canary({"sink": "5550147293"}) == {"sink": ["phone"]}
    assert find_canary({"sink": "ZEBULON"}) == {"sink": ["name"]}
    with pytest.raises(AssertionError):
        assert_no_canary({"sink": CANARY_PHONE})

    # (b) A deliberate leak through each channel the harness reads.
    get_logger("canary.control").info("control", value=CANARY_NAME)
    logging.getLogger("canary.control").warning("control %s", CANARY_MRN)
    sys.stdout.write(f"{CANARY_PHONE}\n")
    sys.stderr.write(f"{CANARY_NAME}\n")
    out = capsys.readouterr()
    leaked = {
        "structlog": "\n".join(json.dumps(event, default=str) for event in captured_logs),
        "caplog": caplog.text,
        "stdout": out.out,
        "stderr": out.err,
    }
    assert find_canary(leaked) == {
        "structlog": ["name"],
        "caplog": ["mrn"],
        "stdout": ["phone"],
        "stderr": ["name"],
    }
    captured_logs.clear()  # the control line is excluded from every later assertion

    # (b2) Why the worker pins the PDF libraries to WARNING: without the pin, pdfminer writes the
    # text it reads to the stdlib log, and the same detector catches it.
    pdfminer_logger = logging.getLogger("pdfminer")
    previous_level = pdfminer_logger.level
    caplog.clear()
    pdfminer_logger.setLevel(logging.DEBUG)
    try:
        pdf_text(render_canary_pdf())
    finally:
        pdfminer_logger.setLevel(previous_level)
    assert find_canary({"caplog": caplog.text}) == {"caplog": ["name", "mrn", "phone"]}
    caplog.clear()
    pdf_text(render_canary_pdf())  # pinned again: nothing is written
    assert find_canary({"caplog": caplog.text}) == {}

    # (c) A table row that holds the canary is found by the table dump.
    async with knowledge_schema.session_factory() as session, session.begin():
        await session.execute(
            text(
                "INSERT INTO documents (source_kind, source_id, title, audience)"
                " VALUES ('document', 'control', :title, 'public')"
            ),
            {"title": CANARY_NAME},
        )
    assert find_canary({"tables": await table_dump(knowledge_schema.session_factory)}) == {"tables": ["name"]}

    # (d) The metrics text is read: a counter label that held the canary would be found.
    metrics = generate_latest().decode("utf-8")
    assert "knowledge_ingest_documents_total" in metrics
    assert find_canary({"metrics": metrics}) == {}
    assert find_canary({"metrics": metrics + f'\nx{{label="{CANARY_NAME}"}} 1'}) == {"metrics": ["name"]}

    # (e) A payload inside a Temporal history is decoded before it is searched.
    payloads = await temporal_env.client.data_converter.encode([{"patient": CANARY_NAME, "mrn": CANARY_MRN}])
    raw = json_format.MessageToJson(payloads[0])
    wrapper = json.dumps({"events": [{"payloads": [json.loads(raw)]}]})
    assert find_canary({"raw": wrapper}) == {}, "base64 hides the value from a plain search"
    assert find_canary({"decoded": _expand_payloads(wrapper)}) == {"decoded": ["name", "mrn"]}

    # (f) The catalog rows and the planted files hold the canary (so a channel test cannot pass
    # because nothing was planted).
    catalog = FakeCatalog.seeded()
    plant_catalog_decoys(catalog)
    assert all(find_canary({"row": json.dumps(row)}) for row in catalog.providers)
    assert find_canary({"pdf": pdf_text(render_canary_pdf())}) == {"pdf": ["name", "mrn", "phone"]}


async def test_ingestion_logs_carry_ids_and_counts_only(
    ingest_env: IngestEnv, captured_logs: list[dict[str, Any]], capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """D-34: a run that exercises success, refusal and record-failure paths logs ids, hashes,
    counts, statuses, error class names and durations only; A8: no corpus sentence reaches a
    Temporal history."""
    catalog, root = ingest_env.a.catalog, ingest_env.a.corpus_root
    plant_catalog_decoys(catalog)
    catalog.add_provider(catalog.departments[0]["id"], "Dr. Casey 83920417", ["Family Medicine"])
    write_pinned_pdf(root, canary_spec())

    run = await run_channel(ingest_env)
    assert run.error is not None and run.result is not None
    assert _failed_documents(run) == {"clinic-a-faq": "PatientShapedText"}

    # Positive control for the shape rule: a free-text event is rejected by the same function.
    with pytest.raises(AssertionError):
        assert_log_shape([{"event": "knowledge.control", "reason": "a sentence with spaces"}])
    with pytest.raises(AssertionError):
        assert_log_shape([{"event": "knowledge.control", "value": "x" * 129}])
    with pytest.raises(AssertionError):
        assert_log_shape([{"event": "knowledge.control", "items": ["a"]}])

    events = [event for event in captured_logs if str(event.get("event", "")).startswith("knowledge.")]
    names = {event["event"] for event in events}
    assert {
        "knowledge.ingest.plan_run",
        "knowledge.ingest.stage_document",
        "knowledge.ingest.embed",
        "knowledge.ingest.activate",
        "knowledge.ingest.record_failed",
    } <= names, names
    assert assert_log_shape(captured_logs) == len(events) > 20

    sinks = await collect_sinks(ingest_env, run, captured_logs, capsys, caplog)
    sentence = first_answer_sentence()
    assert len(sentence) > 40
    squash = lambda value: re.sub(r"\s+", " ", value)  # noqa: E731
    assert sentence in squash(sinks["tables"]), "control: the corpus sentence is stored in chunks"
    assert sentence not in squash(sinks["history"]), "A8: no corpus sentence in any history"
    assert sentence not in squash(sinks["structlog"] + sinks["caplog"] + sinks["cli"] + sinks["metrics"])
    assert_no_canary(sinks)
