"""Ingestion contracts: ids, activity names, error types, presets and payload dataclasses (05-07).

Sandbox-safe on purpose: dataclasses, constants and one pure helper, importing only the
standard library, `datetime` and `temporalio.common`. The workflow module imports it inside
`workflow.unsafe.imports_passed_through()`; it never imports the exception classes whose names
it holds as strings, and `libs` never imports it (the presets live here, beside the table they
derive from, A26a).

Every payload is ids, hashes and counts (A8): chunk text, vectors and chunk-key lists never
travel through activity arguments, results or workflow history (T-05-23, T-05-46). Text is
handed over through staged `building` rows in the store.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from temporalio.common import RetryPolicy

# --- ids, names, limits ---------------------------------------------------------------------

CORPUS_WORKFLOW_ID = "ingest-corpus"
CATALOG_ENTITY_TYPES: tuple[str, ...] = ("clinics", "departments", "providers")
STATUSES: tuple[str, ...] = ("unchanged", "replaced", "created", "deleted", "failed")

EMBED_BATCHES_PER_CALL = 50
"""At most 1,600 chunks per embed activity attempt (about 63 s at the measured 25.5 chunks/s)."""

RECORD_FAILURE_SAMPLE = 20
"""A21: the most failed-record ids any result carries; the count stays exact."""

RECORD_SLICE = 1000
"""Records chunked and detector-checked per parse-pool call between heartbeats (A21)."""

CATALOG_STAGE_TIMEOUT_DEFAULT_S = 1800
"""A21: the documented conservative default start-to-close of ACT_STAGE_CATALOG: a ceiling and
not an estimate. 05-08 sets the live value from the measured first full run."""

# I2: the plural catalog source (workflow id, documents.source_id, generation source) to the
# singular RenderedRecord.entity_type it stores. `availability_templates` is an input export of
# provider records and never a source.
ENTITY_TYPE_OF_SOURCE: dict[str, str] = {
    "clinics": "clinic",
    "departments": "department",
    "providers": "provider",
}

# A23: a catalog record fails only for a safety reason. Equal to 05-04's RecordFailure.error_type.
UNSAFE_FIELD = "UnsafeField"
PATIENT_SHAPED_TEXT = "PatientShapedText"
RECORD_ERROR_TYPES: tuple[str, ...] = (UNSAFE_FIELD, PATIENT_SHAPED_TEXT)

# Heartbeat detail vocabulary of stage_catalog (A21): a phase name and integers only.
HEARTBEAT_PHASES: tuple[str, ...] = ("fetch", "render", "chunk", "write")

ACT_PLAN_RUN = "knowledge.plan_run"
ACT_PREPARE_DOCUMENT = "knowledge.prepare_document"
ACT_STAGE_DOCUMENT = "knowledge.stage_document"
ACT_STAGE_CATALOG = "knowledge.stage_catalog"
ACT_EMBED_CHUNKS = "knowledge.embed_chunks"
ACT_ACTIVATE_GENERATION = "knowledge.activate_generation"
ACT_RECORD_STATUS = "knowledge.record_status"
ACT_RETIRE_SOURCE = "knowledge.retire_source"
ACT_AUDIT_RUN = "knowledge.audit_run"

RUN_FAILED_TYPE = "IngestRunFailed"
"""The parent workflow's own failure type; not an activity error and not in ERROR_TYPES."""


# --- catalog sync (Phase 7, 07-02, FRESH-01) -------------------------------------------------

CATALOG_SYNC_WORKFLOW = "CatalogSyncWorkflow"
SYNC_MODES: tuple[str, ...] = ("drain", "full")
SYNC_OUTCOMES: tuple[str, ...] = ("ok", "idle", "busy", "failed")
SYNC_FAILED_TYPE = "CatalogSyncFailed"
"""The sync workflow's own failure type: a child ingestion run failed; the child's error type
travels in the details."""
INVALID_SYNC_INPUT_TYPE = "InvalidSyncInput"
SYNC_DEBOUNCE_DEFAULT_S = 20
SYNC_MAX_WAIT_DEFAULT_S = 120
ACT_SYNC_BEGIN = "knowledge.sync_begin"
ACT_SYNC_FINISH = "knowledge.sync_finish"


def document_workflow_id(document_id: str) -> str:
    return f"ingest-document-{document_id}"


def catalog_workflow_id(entity: str) -> str:
    return f"ingest-catalog-{entity}"


# --- error types (A26a: one table) ----------------------------------------------------------

# Each domain exception class name -> its ApplicationError type (the class name without a
# trailing "Error"). The owning module is named per row; this module never imports them.
ERROR_TYPES: dict[str, str] = {
    # 05-02 parser
    "OcrRequiredError": "OcrRequired",
    "HiddenTextError": "HiddenText",
    "PdfStructureError": "PdfStructure",
    # 05-01 manifest
    "ManifestInvalid": "ManifestInvalid",
    "ManifestHashMismatch": "ManifestHashMismatch",
    "UnsafeManifestPath": "UnsafeManifestPath",
    "UnmanifestedFile": "UnmanifestedFile",
    # 05-03 chunker
    "ChunkOverBudget": "ChunkOverBudget",
    # 05-04 renderer
    "UnsafeFieldError": UNSAFE_FIELD,
    "RecordContractError": "RecordContract",
    # Phase 4 catalog client
    "CatalogPagingError": "CatalogPaging",
    # 05-06 repository
    "IncompleteGenerationError": "IncompleteGeneration",
    "GenerationStateError": "GenerationState",
    # embedder client
    "EmbedderContractError": "EmbedderContract",
    "TruncatedChunkError": "TruncatedChunk",
    # activities module
    "UnknownDocumentError": "UnknownDocument",
    "UnknownClinicError": "UnknownClinic",
    "AmbiguousClinicError": "AmbiguousClinic",
    "PatientShapedTextError": PATIENT_SHAPED_TEXT,
}

# Derived, never hand-maintained. `EmbedderUnavailable` is deliberately absent from the table so
# Temporal retries it.
INGEST_NON_RETRYABLE: list[str] = sorted(set(ERROR_TYPES.values()))


def error_type_of(class_name: str) -> str:
    """The ApplicationError type for a cause class name: the table, else the name with a
    trailing "Error" removed (a transient `EmbedderUnavailable`, an activity `TimeoutError`)."""
    known = ERROR_TYPES.get(class_name)
    if known is not None:
        return known
    if class_name.endswith("Error") and len(class_name) > len("Error"):
        return class_name[: -len("Error")]
    return class_name


# --- activity presets (sandbox-safe: datetime and temporalio.common only) -------------------


def _retry() -> RetryPolicy:
    return RetryPolicy(
        initial_interval=timedelta(seconds=1),
        backoff_coefficient=2.0,
        maximum_interval=timedelta(seconds=30),
        maximum_attempts=5,
        non_retryable_error_types=INGEST_NON_RETRYABLE,
    )


INGEST_ACTIVITY: dict = {
    "start_to_close_timeout": timedelta(seconds=120),
    "schedule_to_close_timeout": timedelta(minutes=10),
    "retry_policy": _retry(),
}

EMBED_ACTIVITY: dict = {
    "start_to_close_timeout": timedelta(seconds=180),
    "heartbeat_timeout": timedelta(seconds=60),
    "schedule_to_close_timeout": timedelta(minutes=15),
    "retry_policy": _retry(),
}

# No start_to_close and no schedule_to_close: the corpus workflow adds start_to_close from its
# input (A21), so no constant of the workflow's own decides how long full-scope staging may run.
CATALOG_STAGE_ACTIVITY: dict = {
    "heartbeat_timeout": timedelta(seconds=120),
    "retry_policy": _retry(),
}


# A sync bookkeeping activity touches only the dirty-queue table: short, and retried like the rest.
SYNC_ACTIVITY: dict = {
    "start_to_close_timeout": timedelta(seconds=30),
    "schedule_to_close_timeout": timedelta(minutes=5),
    "retry_policy": _retry(),
}


# --- payloads (ids, hashes and counts only) -------------------------------------------------


@dataclass
class IngestCorpusInput:
    document_ids: list[str] | None = None
    include_catalog: bool = True
    include_image_only: bool = False
    # A21: read from the input, never from settings, so the workflow sandbox rule holds.
    catalog_stage_timeout_seconds: int = CATALOG_STAGE_TIMEOUT_DEFAULT_S


@dataclass
class DocumentRef:
    document_id: str
    manifest: str = "corpus"  # "corpus" or "fixtures"
    clinic_id: str | None = None


@dataclass
class RunPlan:
    documents: list[DocumentRef]
    unresolved: dict[str, str]  # document_id -> "UnknownClinic" | "AmbiguousClinic"
    vanished: list[str]
    # Set only under catalog scope "corpus-clinics" when a manifest clinic did not resolve: the
    # error type stage_catalog then fails with (an additive field to the plan's RunPlan).
    catalog_clinic_error: str | None = None
    # The clinic ids stage_catalog is scoped to ("corpus-clinics" only); None means every clinic.
    catalog_clinic_ids: list[str] | None = None


@dataclass
class PrepareResult:
    status: str  # "unchanged" | "changed"
    document_hash: str


@dataclass
class StageDocumentInput:
    ref: DocumentRef
    document_hash: str


@dataclass
class CatalogStageInput:
    as_of: str
    clinic_ids: list[str] | None = None
    # An unresolved corpus clinic under "corpus-clinics" (an additive field): stage_catalog
    # raises the matching non-retryable error before doing any work.
    clinic_error: str | None = None


@dataclass
class FailedRecordRef:
    """A failed catalog record: its id and a RECORD_ERROR_TYPES value, nothing else (A26e)."""

    entity_id: str
    error_type: str


@dataclass
class StageResult:
    source_kind: str
    source_id: str
    generation_id: str | None
    to_embed: int
    unchanged: int
    removed: int  # a count only, never a key list (A26c)
    total: int
    entities_active: int = 0
    entities_stored: int = 0
    failed_count: int = 0
    failed_by_type: dict[str, int] = field(default_factory=dict)
    failed_sample: list[FailedRecordRef] = field(default_factory=list)


@dataclass
class CatalogStageResult:
    results: list[StageResult]  # one per CATALOG_ENTITY_TYPES entry, in that order


@dataclass
class CatalogRef:
    entity_type: str
    stage: StageResult


@dataclass
class EmbedInput:
    generation_id: str
    max_batches: int


@dataclass
class EmbedResult:
    embedded: int
    batches: int
    remaining: int


@dataclass
class ActivateInput:
    generation_id: str
    source_kind: str
    source_id: str
    clinic_id: str | None
    document_hash: str  # "" for a catalog source


@dataclass
class ActivateResult:
    status: str
    carried: int
    removed: int
    pruned: int


@dataclass
class StatusInput:
    source_kind: str
    source_id: str
    status: str
    clinic_id: str | None = None
    document_hash: str | None = None


@dataclass
class DocumentResult:
    source_kind: str
    source_id: str
    status: str
    chunks: int = 0
    embedded: int = 0
    error_type: str | None = None
    page: int | None = None
    entities_active: int = 0
    entities_stored: int = 0
    failed_count: int = 0
    failed_by_type: dict[str, int] = field(default_factory=dict)
    failed_sample: list[FailedRecordRef] = field(default_factory=list)


@dataclass
class CorpusResult:
    workflow_id: str
    results: list[DocumentResult]
    failures: list[str]
    record_failure_count: int
    record_failures_by_type: dict[str, int]
    record_failure_sample: list[str]  # "{source_id}:{entity_id}:{error_type}", at most RECORD_FAILURE_SAMPLE


@dataclass
class AuditInput:
    workflow_id: str
    run_id: str
    outcome: str
    counts: dict[str, int]


@dataclass
class SyncInput:
    mode: str
    stage_timeout_seconds: int = CATALOG_STAGE_TIMEOUT_DEFAULT_S
    debounce_seconds: int = SYNC_DEBOUNCE_DEFAULT_S
    max_wait_seconds: int = SYNC_MAX_WAIT_DEFAULT_S


@dataclass
class SyncResult:
    mode: str
    outcome: str
    embedded: int = 0
    due: int = 0
    cleared: int = 0
    statuses: dict[str, str] = field(default_factory=dict)  # catalog source id -> round status
    error_type: str | None = None


@dataclass
class BeginInput:
    mode: str
    debounce_seconds: int = SYNC_DEBOUNCE_DEFAULT_S
    max_wait_seconds: int = SYNC_MAX_WAIT_DEFAULT_S


@dataclass
class BeginResult:
    t0: str  # ISO-8601 with offset, read from the database clock before the round starts
    due: int
    backlog: int
    oldest_age_seconds: float


@dataclass
class FinishInput:
    mode: str
    outcome: str
    t0: str
    embedded: int = 0


@dataclass
class FinishResult:
    cleared: int


def catalog_only_input(stage_timeout_seconds: int) -> IngestCorpusInput:
    """The corpus run a sync round and `--catalog-only` start: no document, the catalog only."""
    return IngestCorpusInput(
        document_ids=[],
        include_catalog=True,
        include_image_only=False,
        catalog_stage_timeout_seconds=stage_timeout_seconds,
    )


__all__ = [
    "ACT_ACTIVATE_GENERATION",
    "ACT_AUDIT_RUN",
    "ACT_EMBED_CHUNKS",
    "ACT_PLAN_RUN",
    "ACT_PREPARE_DOCUMENT",
    "ACT_RECORD_STATUS",
    "ACT_RETIRE_SOURCE",
    "ACT_STAGE_CATALOG",
    "ACT_STAGE_DOCUMENT",
    "ACT_SYNC_BEGIN",
    "ACT_SYNC_FINISH",
    "CATALOG_ENTITY_TYPES",
    "CATALOG_STAGE_ACTIVITY",
    "CATALOG_STAGE_TIMEOUT_DEFAULT_S",
    "CATALOG_SYNC_WORKFLOW",
    "CORPUS_WORKFLOW_ID",
    "EMBED_ACTIVITY",
    "EMBED_BATCHES_PER_CALL",
    "ENTITY_TYPE_OF_SOURCE",
    "ERROR_TYPES",
    "HEARTBEAT_PHASES",
    "INGEST_ACTIVITY",
    "INGEST_NON_RETRYABLE",
    "INVALID_SYNC_INPUT_TYPE",
    "PATIENT_SHAPED_TEXT",
    "RECORD_ERROR_TYPES",
    "RECORD_FAILURE_SAMPLE",
    "RECORD_SLICE",
    "RUN_FAILED_TYPE",
    "STATUSES",
    "SYNC_ACTIVITY",
    "SYNC_DEBOUNCE_DEFAULT_S",
    "SYNC_FAILED_TYPE",
    "SYNC_MAX_WAIT_DEFAULT_S",
    "SYNC_MODES",
    "SYNC_OUTCOMES",
    "UNSAFE_FIELD",
    "ActivateInput",
    "ActivateResult",
    "AuditInput",
    "BeginInput",
    "BeginResult",
    "CatalogRef",
    "CatalogStageInput",
    "CatalogStageResult",
    "CorpusResult",
    "DocumentRef",
    "DocumentResult",
    "EmbedInput",
    "EmbedResult",
    "FailedRecordRef",
    "FinishInput",
    "FinishResult",
    "IngestCorpusInput",
    "PrepareResult",
    "RunPlan",
    "StageDocumentInput",
    "StageResult",
    "StatusInput",
    "SyncInput",
    "SyncResult",
    "catalog_only_input",
    "catalog_workflow_id",
    "document_workflow_id",
    "error_type_of",
]
