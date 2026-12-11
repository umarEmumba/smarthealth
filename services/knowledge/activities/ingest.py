"""Ingestion activities (Phase 5, 05-07, ING-05, D-29, D-30, A8, A16, A26).

`IngestActivities` joins Half A (parser, chunker, renderers, detector) to the 05-06 chunk store.
Every activity argument and result is ids, hashes and counts (A8): chunk text and vectors move
through staged `building` rows, never through Temporal history.

D-29 substitution (recorded in the 05-07 summary): parse, chunk and the staged write are one
`stage_document` activity (and `stage_catalog` for records), because separate activities would
have to return blocks and chunk text as results. `prepare_document` is added for the unchanged
check; `embed_chunks` and `activate_generation` keep their D-29 names. The staged write is
idempotent on (generation_id, chunk key): `stage_generation` replaces a leftover building
generation of the same source.

Parse and chunk run on a small thread pool through `run_in_executor` inside async activities
(D-30). Nothing calls `asyncio.run` in a thread: `libs/db/postgres.py` keys engines by loop.

Errors: a domain exception named in `ERROR_TYPES` becomes a non-retryable `ApplicationError`
through `to_application_error`, the only place this module builds one (A26a). Messages carry
ids, counts and a pattern kind, never a matched value, chunk text or an ordinal (an ordinal
carries a heading slug). A transient embedder failure is not in the table, so Temporal retries
it. Logs and metric labels: ids, counts, durations and fixed sets only (D-34).
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any, Protocol

from prometheus_client import Counter, Histogram
from sqlalchemy import func, select, update
from temporalio import activity
from temporalio.exceptions import ApplicationError

from libs.audit.writer import write_audit
from libs.embedding import SUPPORTED_MODELS
from libs.observability.logging import get_logger
from services.knowledge.chunking import (
    CHUNKER_VERSION,
    Chunk,
    ChunkContext,
    ChunkOverBudget,
    chunk_blocks,
    record_chunks,
    record_fits,
)
from services.knowledge.corpus import (
    FIXTURES_DIR,
    CorpusManifest,
    ManifestDocument,
    ManifestHashMismatch,
    ManifestInvalid,
    UnmanifestedFile,
    UnsafeManifestPath,
    assert_no_unmanifested,
    load_manifest,
    read_verified_bytes,
)
from services.knowledge.embedder_client import (
    EmbedderClient,
    EmbedderContractError,
    TruncatedChunkError,
)
from services.knowledge.parsing import HiddenTextError, OcrRequiredError, ParseError, PdfStructureError, parse_pdf
from services.knowledge.phi_guard import find_patient_shaped
from services.knowledge.records import (
    AMBIGUOUS_CLINIC,
    UNKNOWN_CLINIC,
    RecordContractError,
    RecordFailure,
    RenderedRecord,
    UnsafeFieldError,
    render_catalog,
    resolve_clinic_ids,
)
from services.knowledge.repository.generations import (
    GenerationStateError,
    IncompleteGenerationError,
    SessionFactory,
    SourceRef,
    StagedChunk,
    active_chunk_hashes,
    active_source_ids,
    diff_chunks,
    document_state,
    pending_embeddings,
    stage_generation,
    store_embeddings,
    vanished_sources,
)
from services.knowledge.repository.generations import (
    DocumentMeta,
    activate_generation as repo_activate_generation,
)
from services.knowledge.repository.generations import record_document_status
from services.knowledge.repository.generations import retire_source as repo_retire_source
from services.knowledge.repository.models import Chunk as ChunkRow
from services.knowledge.repository.models import Document, Generation
from services.knowledge.catalog_client import CatalogPagingError
from services.knowledge.workflows.contracts import (
    ACT_ACTIVATE_GENERATION,
    ACT_AUDIT_RUN,
    ACT_EMBED_CHUNKS,
    ACT_PLAN_RUN,
    ACT_PREPARE_DOCUMENT,
    ACT_RECORD_STATUS,
    ACT_RETIRE_SOURCE,
    ACT_STAGE_CATALOG,
    ACT_STAGE_DOCUMENT,
    CATALOG_ENTITY_TYPES,
    ENTITY_TYPE_OF_SOURCE,
    ERROR_TYPES,
    PATIENT_SHAPED_TEXT,
    RECORD_FAILURE_SAMPLE,
    RECORD_SLICE,
    ActivateInput,
    ActivateResult,
    AuditInput,
    CatalogStageInput,
    CatalogStageResult,
    DocumentRef,
    EmbedInput,
    EmbedResult,
    FailedRecordRef,
    IngestCorpusInput,
    PrepareResult,
    RunPlan,
    StageDocumentInput,
    StageResult,
    StatusInput,
)

log = get_logger(__name__)

# --- metrics (labels from fixed sets only, D-34) -------------------------------------------

STAGE_SECONDS = Histogram(
    "knowledge_ingest_stage_seconds",
    "Seconds spent in one ingestion activity, by stage and outcome.",
    ["stage", "outcome"],
    buckets=(0.01, 0.05, 0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 900, 1800),
)
DOCUMENTS_TOTAL = Counter(
    "knowledge_ingest_documents_total", "Ingested sources by final status.", ["status"]
)
CHUNKS_EMBEDDED_TOTAL = Counter(
    "knowledge_ingest_chunks_embedded_total", "Chunks that received a validated vector."
)
RECORDS_FAILED_TOTAL = Counter(
    "knowledge_ingest_records_failed_total",
    "Catalog records that failed for a safety reason, by entity type and error type.",
    ["entity_type", "error_type"],
)

_HASH_SEPARATOR = "\x1f"
_NO_CLINIC = "\x00none"

AUDIT_ACTOR_ID = "service:knowledge"
AUDIT_ACTOR_ROLE = "service"
IMAGE_ONLY_FIXTURE = "fixture-image-only"


# --- the catalog source protocol -----------------------------------------------------------


class CatalogSource(Protocol):
    """Reads one catalog export completely. `on_page` receives the cumulative row count after
    every page so a long walk can heartbeat (A21)."""

    async def fetch_all(
        self, entity: str, *, on_page: Callable[[int], None] | None = None
    ) -> list[dict]: ...


class CatalogClientSource:
    """Adapts `CatalogClient.iter_pages` (which yields pages) to `CatalogSource`; `on_page` is
    called with the cumulative row count after every page."""

    def __init__(self, client: Any) -> None:
        self._client = client

    async def fetch_all(
        self, entity: str, *, on_page: Callable[[int], None] | None = None
    ) -> list[dict]:
        rows: list[dict] = []
        async for items in self._client.iter_pages(entity):
            rows.extend(items)
            if on_page is not None:
                on_page(len(rows))
        return rows


def build_parse_pool(workers: int) -> ThreadPoolExecutor:
    """The 2-thread (by default) pool parse and chunk run on (D-30)."""
    return ThreadPoolExecutor(max_workers=workers, thread_name_prefix="knowledge-parse")


# --- activity-level exceptions -------------------------------------------------------------


class UnknownDocumentError(Exception):
    """A requested document id is not in the manifest."""

    def __init__(self, document_id: str) -> None:
        self.document_id = document_id
        super().__init__(f"unknown document: {document_id}")


class UnknownClinicError(Exception):
    """A clinic slug matches no active catalog clinic (D-05)."""

    def __init__(self, slug: str) -> None:
        self.slug = slug
        super().__init__(f"unknown clinic: {slug}")


class AmbiguousClinicError(Exception):
    """A clinic slug matches more than one active catalog clinic (D-05)."""

    def __init__(self, slug: str) -> None:
        self.slug = slug
        super().__init__(f"ambiguous clinic: {slug}")


class PatientShapedTextError(Exception):
    """A chunk's text looks like a patient identifier (A16). Ids and the pattern kind only."""

    def __init__(self, document_id: str, page: int | None, kind: str) -> None:
        self.document_id = document_id
        self.page = page
        self.kind = kind
        super().__init__(f"source={document_id} page={page} pattern={kind}")


# Exactly the classes named in ERROR_TYPES; the unit test checks the names against the table.
DOMAIN_EXCEPTIONS: tuple[type[Exception], ...] = (
    OcrRequiredError,
    HiddenTextError,
    PdfStructureError,
    ManifestInvalid,
    ManifestHashMismatch,
    UnsafeManifestPath,
    UnmanifestedFile,
    ChunkOverBudget,
    UnsafeFieldError,
    RecordContractError,
    CatalogPagingError,
    IncompleteGenerationError,
    GenerationStateError,
    EmbedderContractError,
    TruncatedChunkError,
    UnknownDocumentError,
    UnknownClinicError,
    AmbiguousClinicError,
    PatientShapedTextError,
)


def _message(error_type: str, exc: Exception) -> str:
    """"{type}: source={id} page={page}" style, ids and counts only (never a value or an ordinal)."""
    if isinstance(exc, ParseError):
        return f"{error_type}: source={exc.doc_id} page={exc.page}"
    if isinstance(exc, PatientShapedTextError):
        return f"{error_type}: source={exc.document_id} page={exc.page} pattern={exc.kind}"
    if isinstance(exc, (ManifestHashMismatch, UnsafeManifestPath)):
        return f"{error_type}: source={exc.document_id}"
    if isinstance(exc, ChunkOverBudget):
        return f"{error_type}: source={exc.document_id}"
    if isinstance(exc, UnsafeFieldError):
        return f"{error_type}: source={exc.entity_id}"
    if isinstance(exc, RecordContractError):
        return f"{error_type}: source={exc.entity_id}"
    if isinstance(exc, (IncompleteGenerationError, GenerationStateError)):
        return f"{error_type}: source={exc.generation_id}"
    if isinstance(exc, UnknownDocumentError):
        return f"{error_type}: source={exc.document_id}"
    if isinstance(exc, (UnknownClinicError, AmbiguousClinicError)):
        return f"{error_type}: source={exc.slug}"
    if isinstance(exc, UnmanifestedFile):
        return f"{error_type}: count={exc.count}"
    if isinstance(exc, TruncatedChunkError):
        return f"{error_type}: count={exc.count}"
    # ManifestInvalid, CatalogPagingError, EmbedderContractError: their messages already carry
    # field locations, entity names, counts or fixed reasons only (their modules guarantee it).
    return f"{error_type}: {exc}"


def to_application_error(exc: Exception) -> ApplicationError:
    """The non-retryable `ApplicationError` of a domain exception: the only place this module
    builds one. The type comes from ERROR_TYPES (A26a); the message carries ids only."""
    error_type = ERROR_TYPES[type(exc).__name__]
    return ApplicationError(_message(error_type, exc), type=error_type, non_retryable=True)


def _document_hash(entry: ManifestDocument, clinic_id: str | None, model: str) -> str:
    """SHA-256 over the verified pdf hash, audience, clinic, chunker version and model."""
    fields = (entry.sha256, entry.audience, clinic_id or _NO_CLINIC, CHUNKER_VERSION, model)
    return hashlib.sha256(_HASH_SEPARATOR.join(fields).encode("utf-8")).hexdigest()


def _uuid_or_none(value: str | None) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None


CRASH_POINTS: tuple[str, ...] = ("after_stage", "after_embed_batch_1", "before_activate")
"""The names passed to the injected crash hook (05-09, ING-05). Production wiring never passes a
hook, so these call sites are no-ops; only the kill-recovery test runner arms one (05 review WR-01)."""


def _no_crash(name: str) -> None:
    """The default crash hook: does nothing. The worker never reads the process environment."""


def _beat(*details: Any) -> None:
    """Heartbeat; a no-op when called outside an activity (a direct unit call)."""
    try:
        activity.heartbeat(*details)
    except RuntimeError:
        return


def _staged(chunk: Chunk) -> StagedChunk:
    return StagedChunk(
        document_id=chunk.document_id,
        ordinal=chunk.ordinal,
        page=chunk.page,
        section=chunk.section,
        clinic_id=_uuid_or_none(chunk.clinic_id),
        audience=chunk.audience,
        model=chunk.model,
        dimension=chunk.dimension,
        chunker_version=chunk.chunker_version,
        content_hash=chunk.content_hash,
        text=chunk.text,
        token_count=chunk.token_count,
    )


def parse_and_chunk(
    document_id: str,
    data: bytes,
    ctx: ChunkContext,
    count_tokens: Callable[[str], int],
) -> list[Chunk]:
    """One pure function for the parse pool: bytes to chunks (D-30). No I/O."""
    return chunk_blocks(parse_pdf(document_id, data), ctx, count_tokens)


def chunk_records(
    records: Sequence[RenderedRecord], model: str, count_tokens: Callable[[str], int]
) -> tuple[list[tuple[RenderedRecord, list[Chunk]]], list[RecordFailure]]:
    """Chunk one slice of rendered records and run the patient-shape detector over every part
    (A16, A23). One part that trips the detector fails the WHOLE entity and drops every part of
    it, so an entity is never half stored. A ChunkOverBudget is not a record outcome: it
    propagates and fails catalog staging. Pure; runs on the parse pool."""
    kept: list[tuple[RenderedRecord, list[Chunk]]] = []
    failed: list[RecordFailure] = []
    for record in records:
        ctx = ChunkContext(
            document_id=record.entity_id,
            doc_type="record",
            audience="public",
            clinic_id=record.clinic_id,
            model=model,
        )
        chunks = record_chunks(record, ctx, count_tokens)
        if any(find_patient_shaped(chunk.text) is not None for chunk in chunks):
            failed.append(RecordFailure(record.entity_type, record.entity_id, PATIENT_SHAPED_TEXT))
            continue
        kept.append((record, chunks))
    return kept, failed


class IngestActivities:
    """The ingestion activities. Dependencies are injected (see the module docstring)."""

    def __init__(
        self,
        session_factory: SessionFactory,
        embedder: EmbedderClient,
        catalog: CatalogSource,
        count_tokens: Callable[[str], int],
        corpus_root: Path,
        parse_pool: ThreadPoolExecutor,
        model: str,
        *,
        catalog_scope: str = "all",
        mongo: Any = None,
        embed_batch_size: int | None = None,
        crash_hook: Callable[[str], None] | None = None,
    ) -> None:
        if model not in SUPPORTED_MODELS:
            raise ValueError("model must be a key of SUPPORTED_MODELS")
        self._sf = session_factory
        self._embedder = embedder
        self._catalog = catalog
        self._count_tokens = count_tokens
        self._root = Path(corpus_root)
        self._pool = parse_pool
        self._model = model
        self._catalog_scope = catalog_scope
        self._mongo = mongo
        # TEST-ONLY seam (05 review WR-01): production wiring (worker.py) never passes a hook.
        self._crash: Callable[[str], None] = crash_hook or _no_crash
        if embed_batch_size is None:
            from services.knowledge.config import settings  # noqa: PLC0415

            embed_batch_size = settings.embed_batch_size
        self._batch_size = embed_batch_size

    def all(self) -> list[Callable[..., Any]]:
        """Every activity, for `Worker(activities=...)`."""
        return [
            self.plan_run,
            self.prepare_document,
            self.stage_document,
            self.stage_catalog,
            self.embed_chunks,
            self.activate_generation,
            self.record_status,
            self.retire_source,
            self.audit_run,
        ]

    # --- helpers -----------------------------------------------------------------------

    def _manifest(self, which: str) -> tuple[Path, CorpusManifest]:
        root = self._root if which == "corpus" else self._root / FIXTURES_DIR
        return root, load_manifest(root)

    def _entry(self, ref: DocumentRef) -> tuple[Path, ManifestDocument]:
        root, manifest = self._manifest(ref.manifest)
        for entry in manifest.documents:
            if entry.document_id == ref.document_id:
                return root, entry
        raise UnknownDocumentError(ref.document_id)

    def _find_entry(self, document_id: str) -> ManifestDocument:
        for which in ("corpus", "fixtures"):
            try:
                return self._entry(DocumentRef(document_id=document_id, manifest=which))[1]
            except UnknownDocumentError:
                continue
        raise UnknownDocumentError(document_id)

    async def _in_pool(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self._pool, fn, *args)

    @staticmethod
    def _observe(stage: str, started: float, outcome: str) -> int:
        elapsed = time.monotonic() - started
        STAGE_SECONDS.labels(stage=stage, outcome=outcome).observe(elapsed)
        return int(elapsed * 1000)

    # --- plan_run ----------------------------------------------------------------------

    @activity.defn(name=ACT_PLAN_RUN)
    async def plan_run(self, inp: IngestCorpusInput) -> RunPlan:
        """Validate the corpus, pick the documents, resolve clinic slugs against the catalog and
        find the sources whose document vanished from the manifest (full runs only)."""
        started = time.monotonic()
        try:
            root, manifest = self._manifest("corpus")
            await self._in_pool(assert_no_unmanifested, root, manifest)
            entries: list[tuple[str, ManifestDocument]] = [("corpus", doc) for doc in manifest.documents]
            if inp.include_image_only:
                _, fixtures = self._manifest("fixtures")
                entries += [
                    ("fixtures", doc) for doc in fixtures.documents if doc.document_id == IMAGE_ONLY_FIXTURE
                ]
            if inp.document_ids is not None:
                known = {doc.document_id for _, doc in entries}
                for document_id in inp.document_ids:
                    if document_id not in known:
                        raise UnknownDocumentError(document_id)
                wanted = set(inp.document_ids)
                entries = [(which, doc) for which, doc in entries if doc.document_id in wanted]

            scoped = inp.include_catalog and self._catalog_scope == "corpus-clinics"
            slugs = {doc.clinic_slug for _, doc in entries if doc.clinic_slug is not None}
            if scoped:
                slugs |= set(manifest.clinics)
            resolved: dict[str, str] = {}
            unresolved_slugs: dict[str, str] = {}
            if slugs:
                rows = await self._catalog.fetch_all("clinics")
                resolution = resolve_clinic_ids(manifest.clinics, rows, slugs=sorted(slugs))
                resolved, unresolved_slugs = resolution.resolved, resolution.unresolved

            documents: list[DocumentRef] = []
            unresolved: dict[str, str] = {}
            for which, doc in entries:
                if doc.clinic_slug is None:
                    documents.append(DocumentRef(doc.document_id, which, None))
                elif doc.clinic_slug in resolved:
                    documents.append(DocumentRef(doc.document_id, which, resolved[doc.clinic_slug]))
                else:
                    unresolved[doc.document_id] = unresolved_slugs[doc.clinic_slug]

            catalog_error: str | None = None
            catalog_clinic_ids: list[str] | None = None
            if scoped:
                catalog_clinic_ids = sorted(resolved[slug] for slug in manifest.clinics if slug in resolved)
                bad = [unresolved_slugs[slug] for slug in sorted(manifest.clinics) if slug in unresolved_slugs]
                catalog_error = bad[0] if bad else None

            vanished: list[str] = []
            if inp.document_ids is None:
                present = {doc.document_id for doc in manifest.documents}
                if inp.include_image_only:
                    present.add(IMAGE_ONLY_FIXTURE)
                vanished = await vanished_sources(self._sf, "document", present)
                if vanished and len(vanished) == len(await active_source_ids(self._sf, "document")):
                    # WR-03: a plan that would retire every active document is a bad manifest or a
                    # truncated corpus copy, not an edit; refuse it instead of emptying retrieval.
                    raise ManifestInvalid("plan would retire every active document")
        except DOMAIN_EXCEPTIONS as exc:
            self._observe("plan", started, "error")
            raise to_application_error(exc) from None
        duration_ms = self._observe("plan", started, "ok")
        log.info(
            "knowledge.ingest.plan_run",
            documents=len(documents),
            unresolved=len(unresolved),
            vanished=len(vanished),
            outcome="ok",
            duration_ms=duration_ms,
        )
        return RunPlan(
            documents=documents,
            unresolved=unresolved,
            vanished=vanished,
            catalog_clinic_error=catalog_error,
            catalog_clinic_ids=catalog_clinic_ids,
        )

    # --- prepare_document --------------------------------------------------------------

    @activity.defn(name=ACT_PREPARE_DOCUMENT)
    async def prepare_document(self, ref: DocumentRef) -> PrepareResult:
        """Verify the pinned bytes and say whether the stored document is already current."""
        started = time.monotonic()
        try:
            root, entry = self._entry(ref)
            await self._in_pool(read_verified_bytes, root, entry)
            document_hash = _document_hash(entry, ref.clinic_id, self._model)
            stored_hash, has_active = await document_state(self._sf, SourceRef("document", ref.document_id))
        except DOMAIN_EXCEPTIONS as exc:
            self._observe("prepare", started, "error")
            raise to_application_error(exc) from None
        status = "unchanged" if has_active and stored_hash == document_hash else "changed"
        duration_ms = self._observe("prepare", started, status)
        log.info("knowledge.ingest.prepare", source_id=ref.document_id, outcome=status, duration_ms=duration_ms)
        return PrepareResult(status=status, document_hash=document_hash)

    # --- stage_document ----------------------------------------------------------------

    @activity.defn(name=ACT_STAGE_DOCUMENT)
    async def stage_document(self, inp: StageDocumentInput) -> StageResult:
        """Parse and chunk on the pool, refuse a patient-shaped chunk (A16), diff against the
        active generation and stage only the new or changed chunks."""
        started = time.monotonic()
        ref = inp.ref
        source = SourceRef("document", ref.document_id)
        try:
            root, entry = self._entry(ref)
            data = await self._in_pool(read_verified_bytes, root, entry)
            ctx = ChunkContext(
                document_id=entry.document_id,
                doc_type=entry.doc_type,
                audience=entry.audience,
                clinic_id=ref.clinic_id,
                model=self._model,
            )
            chunks: list[Chunk] = await self._in_pool(
                parse_and_chunk, entry.document_id, data, ctx, self._count_tokens
            )
            # A16: nothing is staged until every chunk has passed the detector.
            for chunk in chunks:
                kind = find_patient_shaped(chunk.text)
                if kind is not None:
                    raise PatientShapedTextError(entry.document_id, chunk.page, kind)
            staged = [_staged(chunk) for chunk in chunks]
            diff = diff_chunks(await active_chunk_hashes(self._sf, source), staged)
            if diff.is_empty:
                generation_id = None
            else:
                generation_id = str(
                    await stage_generation(
                        self._sf,
                        source,
                        diff.new_or_changed,
                        candidate_keys=[chunk.key for chunk in staged],
                    )
                )
                self._crash("after_stage")
        except DOMAIN_EXCEPTIONS as exc:
            duration_ms = self._observe("stage_document", started, "error")
            log.warning(
                "knowledge.ingest.stage_document",
                source_id=ref.document_id,
                outcome="failed",
                error_type=ERROR_TYPES[type(exc).__name__],
                pattern=exc.kind if isinstance(exc, PatientShapedTextError) else None,
                duration_ms=duration_ms,
            )
            raise to_application_error(exc) from None
        result = StageResult(
            source_kind="document",
            source_id=ref.document_id,
            generation_id=generation_id,
            to_embed=len(diff.new_or_changed),
            unchanged=diff.unchanged_count,
            removed=diff.removed_count,
            total=len(staged),
        )
        duration_ms = self._observe("stage_document", started, "staged" if generation_id else "unchanged")
        log.info(
            "knowledge.ingest.stage_document",
            source_id=ref.document_id,
            generation_id=generation_id,
            to_embed=result.to_embed,
            unchanged=result.unchanged,
            removed=result.removed,
            total=result.total,
            outcome="staged" if generation_id else "unchanged",
            duration_ms=duration_ms,
        )
        return result

    # --- embed_chunks ------------------------------------------------------------------

    async def _remaining(self, generation_id: uuid.UUID) -> int:
        async with self._sf() as session:
            return (
                await session.execute(
                    select(func.count())
                    .select_from(ChunkRow)
                    .where(ChunkRow.generation_id == generation_id, ChunkRow.embedding.is_(None))
                )
            ).scalar_one()

    @activity.defn(name=ACT_EMBED_CHUNKS)
    async def embed_chunks(self, inp: EmbedInput) -> EmbedResult:
        """Embed pending rows in batches through the validating client; resumable (a retry
        continues where the last attempt stopped because only NULL rows are pending)."""
        started = time.monotonic()
        generation_id = uuid.UUID(inp.generation_id)
        batches = embedded = 0
        try:
            while batches < inp.max_batches:
                pending = await pending_embeddings(self._sf, generation_id, self._batch_size)
                if not pending:
                    break
                vectors = await self._embedder.embed_documents([row[1] for row in pending])
                await store_embeddings(
                    self._sf, generation_id, {row[0]: vector for row, vector in zip(pending, vectors, strict=True)}
                )
                batches += 1
                embedded += len(pending)
                CHUNKS_EMBEDDED_TOTAL.inc(len(pending))
                _beat(batches)
                if batches == 1:
                    self._crash("after_embed_batch_1")
            remaining = await self._remaining(generation_id)
        except DOMAIN_EXCEPTIONS as exc:
            self._observe("embed", started, "error")
            raise to_application_error(exc) from None
        duration_ms = self._observe("embed", started, "ok")
        log.info(
            "knowledge.ingest.embed",
            generation_id=inp.generation_id,
            embedded=embedded,
            batches=batches,
            remaining=remaining,
            outcome="ok",
            duration_ms=duration_ms,
        )
        return EmbedResult(embedded=embedded, batches=batches, remaining=remaining)

    # --- activate_generation -----------------------------------------------------------

    async def _active_generation_id(self, source: SourceRef) -> uuid.UUID | None:
        async with self._sf() as session:
            return (
                await session.execute(
                    select(Generation.id).where(
                        Generation.source_kind == source.kind,
                        Generation.source_id == source.source_id,
                        Generation.status == "active",
                    )
                )
            ).scalar_one_or_none()

    async def _last_status(self, source: SourceRef) -> str | None:
        async with self._sf() as session:
            return (
                await session.execute(
                    select(Document.last_status).where(
                        Document.source_kind == source.kind, Document.source_id == source.source_id
                    )
                )
            ).scalar_one_or_none()

    def _document_meta(self, inp: ActivateInput) -> DocumentMeta:
        if inp.source_kind == "document":
            entry = self._find_entry(inp.source_id)
            return DocumentMeta(
                title=entry.title,
                audience=entry.audience,
                clinic_id=_uuid_or_none(inp.clinic_id),
                content_hash=inp.document_hash or None,
            )
        # A catalog source: one documents row per entity type; its chunks are public (D-22).
        return DocumentMeta(
            title=f"Catalog: {inp.source_id}", audience="public", clinic_id=None, content_hash=None
        )

    @activity.defn(name=ACT_ACTIVATE_GENERATION)
    async def activate_generation(self, inp: ActivateInput) -> ActivateResult:
        """Flip the embedded building generation to active in ONE repository transaction; the
        repository recomputes the carried and removed keys itself (A26c)."""
        started = time.monotonic()
        source = SourceRef(inp.source_kind, inp.source_id)
        generation_id = uuid.UUID(inp.generation_id)
        try:
            meta = self._document_meta(inp)
            previous = await self._active_generation_id(source)
            status = "created" if previous is None else "replaced"
            self._crash("before_activate")
            result = await repo_activate_generation(
                self._sf, generation_id, source=source, document=meta, status=status
            )
            if result.already_active:
                # A retry after the commit: report what the first attempt recorded.
                status = (await self._last_status(source)) or status
        except DOMAIN_EXCEPTIONS as exc:
            self._observe("activate", started, "error")
            raise to_application_error(exc) from None
        DOCUMENTS_TOTAL.labels(status=status).inc()
        duration_ms = self._observe("activate", started, status)
        log.info(
            "knowledge.ingest.activate",
            source_id=inp.source_id,
            generation_id=inp.generation_id,
            carried=result.carried,
            removed=result.removed,
            pruned=result.pruned,
            outcome=status,
            duration_ms=duration_ms,
        )
        return ActivateResult(status=status, carried=result.carried, removed=result.removed, pruned=result.pruned)

    # --- record_status -----------------------------------------------------------------

    @activity.defn(name=ACT_RECORD_STATUS)
    async def record_status(self, inp: StatusInput) -> bool:
        """Write `documents.last_status` only when it changed (A7). With a document hash, the
        stored hash follows it, so a changed pin whose chunks did not change is not re-staged
        every run. True when a row was written."""
        source = SourceRef(inp.source_kind, inp.source_id)
        written = await record_document_status(self._sf, source, inp.status)
        if inp.document_hash:
            async with self._sf() as session, session.begin():
                result = await session.execute(
                    update(Document)
                    .where(
                        Document.source_kind == source.kind,
                        Document.source_id == source.source_id,
                        Document.content_hash.is_distinct_from(inp.document_hash),
                    )
                    .values(content_hash=inp.document_hash)
                )
                written = written or (result.rowcount or 0) > 0
        DOCUMENTS_TOTAL.labels(status=inp.status).inc()
        log.info(
            "knowledge.ingest.record_status", source_id=inp.source_id, outcome=inp.status, written=written
        )
        return written

    # --- stage_catalog -----------------------------------------------------------------

    @activity.defn(name=ACT_STAGE_CATALOG)
    async def stage_catalog(self, inp: CatalogStageInput) -> CatalogStageResult:
        """Fetch every export once, render every record once, chunk and check it, and stage one
        building generation per entity type (A21). Heartbeats per page, render, slice and write
        batch carry a phase name and integers only. A record that is unsafe or patient-shaped
        fails alone, as a whole entity (A23); only a broken export contract, a paging error or a
        part-budget breach fails the activity."""
        started = time.monotonic()
        try:
            if inp.clinic_error is not None:
                clinic_errors = {AMBIGUOUS_CLINIC: AmbiguousClinicError, UNKNOWN_CLINIC: UnknownClinicError}
                raise clinic_errors.get(inp.clinic_error, UnknownClinicError)("catalog-scope")

            exports: dict[str, list[dict]] = {}
            for index, export in enumerate(("clinics", "departments", "providers", "availability_templates")):
                exports[export] = await self._catalog.fetch_all(
                    export, on_page=lambda rows, index=index: _beat("fetch", index, rows)
                )

            render_started = time.monotonic()
            spec = SUPPORTED_MODELS[self._model]
            rendered = await self._in_pool(
                partial(
                    render_catalog,
                    exports["clinics"],
                    exports["departments"],
                    exports["providers"],
                    exports["availability_templates"],
                    as_of=date.fromisoformat(inp.as_of),
                    fits=record_fits(spec, self._count_tokens),
                    count_tokens=self._count_tokens,
                    clinic_ids=inp.clinic_ids,
                )
            )
            render_ms = int((time.monotonic() - render_started) * 1000)
            _beat("render", len(rendered.records))

            kept: list[tuple[RenderedRecord, list[Chunk]]] = []
            detector_failures: list[RecordFailure] = []
            for start in range(0, len(rendered.records), RECORD_SLICE):
                done, failed = await self._in_pool(
                    chunk_records, rendered.records[start : start + RECORD_SLICE], self._model, self._count_tokens
                )
                kept.extend(done)
                detector_failures.extend(failed)
                _beat("chunk", min(len(rendered.records), start + RECORD_SLICE))

            results: list[StageResult] = []
            part_counts: dict[str, int] = {}
            for source_id in CATALOG_ENTITY_TYPES:
                entity_type = ENTITY_TYPE_OF_SOURCE[source_id]
                records = [(record, chunks) for record, chunks in kept if record.entity_type == entity_type]
                failures = [f for f in rendered.failures if f.entity_type == entity_type]
                failures += [f for f in detector_failures if f.entity_type == entity_type]
                staged = [_staged(chunk) for _, chunks in records for chunk in chunks]
                part_counts[source_id] = len(staged)
                source = SourceRef("catalog", source_id)
                diff = diff_chunks(await active_chunk_hashes(self._sf, source), staged, by_unit=True)
                generation_id = None
                if not diff.is_empty:
                    generation_id = str(
                        await stage_generation(
                            self._sf,
                            source,
                            diff.new_or_changed,
                            candidate_keys=[chunk.key for chunk in staged],
                            on_batch=lambda written: _beat("write", written),
                        )
                    )
                by_type: dict[str, int] = defaultdict(int)
                for failure in failures:
                    by_type[failure.error_type] += 1
                    RECORDS_FAILED_TOTAL.labels(entity_type=entity_type, error_type=failure.error_type).inc()
                    log.info(
                        "knowledge.ingest.record_failed",
                        entity_type=entity_type,
                        entity_id=failure.entity_id,
                        error_type=failure.error_type,
                    )
                # Active = every entity the render saw (printed or failed); stored = entities that
                # kept at least one part. Their difference is exactly the failed count (A23).
                rendered_of_type = sum(1 for r in rendered.records if r.entity_type == entity_type)
                render_failures = sum(1 for f in rendered.failures if f.entity_type == entity_type)
                results.append(
                    StageResult(
                        source_kind="catalog",
                        source_id=source_id,
                        generation_id=generation_id,
                        to_embed=len(diff.new_or_changed),
                        unchanged=diff.unchanged_count,
                        removed=diff.removed_count,
                        total=len(staged),
                        entities_active=rendered_of_type + render_failures,
                        entities_stored=len(records),
                        failed_count=len(failures),
                        failed_by_type=dict(by_type),
                        failed_sample=[
                            FailedRecordRef(entity_id=f.entity_id, error_type=f.error_type)
                            for f in failures[:RECORD_FAILURE_SAMPLE]
                        ],
                    )
                )
        except DOMAIN_EXCEPTIONS as exc:
            self._observe("stage_catalog", started, "error")
            log.warning(
                "knowledge.ingest.stage_catalog",
                outcome="failed",
                error_type=ERROR_TYPES[type(exc).__name__],
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            raise to_application_error(exc) from None
        duration_ms = self._observe("stage_catalog", started, "ok")
        log.info(
            "knowledge.ingest.stage_catalog",
            outcome="ok",
            duration_ms=duration_ms,
            render_duration_ms=render_ms,
            records=len(rendered.records),
            **{f"{result.source_id}_{key}": value for result in results for key, value in (
                ("entities_active", result.entities_active),
                ("entities_stored", result.entities_stored),
                ("parts", part_counts[result.source_id]),
                ("failed", result.failed_count),
            )},
        )
        return CatalogStageResult(results=results)

    # --- retire_source -----------------------------------------------------------------

    @activity.defn(name=ACT_RETIRE_SOURCE)
    async def retire_source(self, inp: StatusInput) -> bool:
        """Retire a source that vanished from the manifest and mark it deleted."""
        changed = await repo_retire_source(self._sf, SourceRef(inp.source_kind, inp.source_id))
        DOCUMENTS_TOTAL.labels(status="deleted").inc()
        log.info("knowledge.ingest.retire", source_id=inp.source_id, outcome="deleted", changed=changed)
        return changed

    # --- audit_run ---------------------------------------------------------------------

    @activity.defn(name=ACT_AUDIT_RUN)
    async def audit_run(self, inp: AuditInput) -> bool:
        """One audit entry per run (T-05-28): ids and counts only, deduplicated by workflow and
        run id so an activity retry leaves one document. Skipped when no Mongo client is wired.
        The audit `changes.fields` list holds `name=count` pairs: counts, never a value."""
        if self._mongo is None:
            return False
        await write_audit(
            self._mongo,
            actor_id=AUDIT_ACTOR_ID,
            actor_role=AUDIT_ACTOR_ROLE,
            action="knowledge.ingest",
            entity_type="ingestion_run",
            entity_id=inp.run_id,
            clinic_id=None,
            outcome="success" if inp.outcome == "success" else "failure",
            changed_fields=[f"{name}={count}" for name, count in sorted(inp.counts.items())],
            dedupe_key=f"{inp.workflow_id}:{inp.run_id}",
        )
        log.info("knowledge.ingest.audit", workflow_id=inp.workflow_id, outcome=inp.outcome)
        return True


__all__ = [
    "DOMAIN_EXCEPTIONS",
    "AmbiguousClinicError",
    "CatalogClientSource",
    "CatalogSource",
    "IngestActivities",
    "PatientShapedTextError",
    "UnknownClinicError",
    "UnknownDocumentError",
    "build_parse_pool",
    "chunk_records",
    "parse_and_chunk",
    "to_application_error",
]
