"""Chunker (Phase 5, ING-03, D-14 to D-17, A19, A23, A26b; Half A: pure code).

One chunk per unit of meaning, sized with the embedder's own tokenizer so nothing is truncated
(the model window is 256 ids including [CLS] and [SEP]; the budget is 200, D-15). The token
counter is INJECTED (`count_tokens`, D-02): unit tests pass a fake, the budget tests pass the
vendored MiniLM counter from `tokens.py`.

Chunk contract
--------------
* Rule for every chunk: `count_tokens(spec.passage_prefix + chunk.text) <= max_chunk_tokens(spec)`
  where `spec = SUPPORTED_MODELS[ctx.model]`; `chunk.token_count` stores that number.
* Text shape: `"{section path joined by ' > '}\\n{body}"`; `chunk.section` stores the same joined
  path, so the budget counts the heading prefix (D-15).
* Key: `(document_id, ordinal)`. Base ordinals are `"{section_slug}/q-{n:03d}"` (FAQ),
  `"{section_slug}/clause-{marker_slug}"` (policy), `"{section_slug}/row-{slug(first cell)}"` (table
  rows) and `"{section_slug}/para-{n:03d}"` (prose). Slugs use only lowercase ASCII letters,
  digits and "-" and `section_slug` is cut at 120 characters.
* Uniqueness by construction (A26b): walking the document in order, the n-th unit (n >= 2) whose
  base ordinal was already used gets `~{n}` appended, and the parts of one split unit append
  `~p{k}` after that. A slug never contains "~", so no suffixed ordinal can equal a base ordinal.
  `chunk_blocks` also asserts uniqueness before returning.
* `content_hash` = SHA-256 over text, chunker_version, model, audience and clinic_id joined with
  "\\x1f" (clinic_id None is the token "\\x00none"), so a scope-only change still replaces a chunk.
* Page rule (A19, owner-confirmed 2026-12-08, widened by owner decision A23): a document chunk has
  an integer page >= 1; a catalog-record chunk (ordinal `record` or `record-N`, N >= 2) has page
  None. `Chunk.__post_init__` refuses every other combination, the same rule the store's
  `ck_chunks_page_a19` check applies. Document ordinals always contain "/" and so never match.

Errors carry ids only, never chunk text (D-34, T-05-11). Half A rule (D-01, A13): the only
third-party import is `semchunk`; nothing here touches the database, Temporal or the embedder
client.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import semchunk

from libs.embedding import SUPPORTED_MODELS, ModelSpec
from services.knowledge.parsing import Block
from services.knowledge.records import RenderedRecord

CHUNKER_VERSION = "2026-12-11.1"  # 12-11: page joined the content hash (05 review WR-02)
BUDGET_CEILING = 200

RECORD_ORDINAL = "record"
RECORD_ORDINAL_PATTERN = r"^record(-[2-9]|-[1-9][0-9]+)?$"
_RECORD_ORDINAL_RE = re.compile(RECORD_ORDINAL_PATTERN)

SECTION_SLUG_MAX = 120
SECTION_SEPARATOR = " > "
_HASH_SEPARATOR = "\x1f"
_NONE_CLINIC = "\x00none"


class ChunkOverBudget(Exception):
    """A unit cannot be made to fit the budget; carries the document id and ordinal only."""

    def __init__(self, document_id: str, ordinal: str) -> None:
        self.document_id = document_id
        self.ordinal = ordinal
        super().__init__(f"chunk over budget: document={document_id} ordinal={ordinal}")


def record_ordinal(k: int) -> str:
    """`record` for the first part of a catalog record, `record-{k}` for part k >= 2 (A23)."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("a record part number starts at 1")
    return RECORD_ORDINAL if k == 1 else f"{RECORD_ORDINAL}-{k}"


def is_record_ordinal(ordinal: str) -> bool:
    """True for exactly `record` and `record-N` with N >= 2 and no leading zero."""
    return _RECORD_ORDINAL_RE.fullmatch(ordinal) is not None


@dataclass(frozen=True)
class Chunk:
    """One stored unit of meaning with its nine provenance fields (D-16)."""

    document_id: str
    ordinal: str
    page: int | None
    section: str | None
    clinic_id: str | None
    audience: str
    model: str
    dimension: int
    chunker_version: str
    content_hash: str
    text: str
    token_count: int

    def __post_init__(self) -> None:
        record = is_record_ordinal(self.ordinal)
        page = self.page
        page_is_int = isinstance(page, int) and not isinstance(page, bool)
        valid = (record and page is None) or (not record and page_is_int and page >= 1)  # type: ignore[operator]
        if not valid:
            raise ValueError(f"chunk page rule violated: document={self.document_id} ordinal={self.ordinal}")


@dataclass(frozen=True)
class ChunkContext:
    """What a document or entity is, outside its text (manifest sidecar or catalog row)."""

    document_id: str
    doc_type: str  # "catalogue", "policy", "faq", "bios", "record"
    audience: str
    clinic_id: str | None
    model: str  # a key of SUPPORTED_MODELS


def max_chunk_tokens(spec: ModelSpec) -> int:
    """The per-chunk ceiling: the budget, never above the model window (D-15)."""
    return min(BUDGET_CEILING, spec.max_tokens)


def content_hash(
    text: str,
    chunker_version: str,
    model: str,
    audience: str,
    clinic_id: str | None,
    page: int | None = None,
) -> str:
    """SHA-256 hex over the six fields with explicit separators (D-17). `page` is part of the hash
    so a paragraph that moves to another page is not "unchanged": `diff_chunks` then restages the
    row and the stored provenance page is repaired (05 review WR-02). Record chunks have no page
    (`None`, hashed as an empty field)."""
    fields = (
        text,
        chunker_version,
        model,
        audience,
        _NONE_CLINIC if clinic_id is None else clinic_id,
        "" if page is None else str(page),
    )
    return hashlib.sha256(_HASH_SEPARATOR.join(fields).encode("utf-8")).hexdigest()


def slug(text: str) -> str:
    """Lowercase ASCII letters, digits and single "-" only; may be empty."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")


def section_slug(path: Sequence[str]) -> str:
    """The slug of a whole section path, at most SECTION_SLUG_MAX characters, never empty."""
    cut = slug(" ".join(path))[:SECTION_SLUG_MAX].strip("-")
    return cut or "doc"


@dataclass(frozen=True)
class _Unit:
    """One unit of meaning before budgeting: its base ordinal, page, heading path and body."""

    base: str
    page: int
    path: tuple[str, ...]
    body: str
    lead: str = ""  # repeated at the start of every split part after the first (clause marker)


class _Builder:
    """Turns units into chunks for one document; owns the counters that make ordinals unique."""

    def __init__(self, ctx: ChunkContext, count_tokens: Callable[[str], int]) -> None:
        self.ctx = ctx
        self.spec = SUPPORTED_MODELS[ctx.model]
        self.count = count_tokens
        self.budget = max_chunk_tokens(self.spec)
        self._section_counters: dict[str, int] = {}
        self._occurrences: dict[str, int] = {}

    # --- counters ------------------------------------------------------------------------

    def next_number(self, kind: str, section: str) -> int:
        """1-based position of the next `kind` unit within `section` (q and para ordinals)."""
        key = f"{kind}\x00{section}"
        self._section_counters[key] = self._section_counters.get(key, 0) + 1
        return self._section_counters[key]

    # --- measuring -----------------------------------------------------------------------

    def tokens(self, text: str) -> int:
        return self.count(self.spec.passage_prefix + text)

    @staticmethod
    def text_of(path: Sequence[str], body: str) -> str:
        prefix = SECTION_SEPARATOR.join(path)
        return f"{prefix}\n{body}" if prefix else body

    def split_pieces(self, path: Sequence[str], body: str, lead: str, ordinal: str) -> list[str]:
        """Sentence-boundary pieces of `body` so that every part fits with its prefix (D-15).

        semchunk gets the injected counter itself (it includes [CLS] and [SEP]), and a chunk size
        derived from the cost of the heading prefix. The result is verified with the same counter
        and the size is lowered until every part, as stored, is within the budget.
        """
        prefix = SECTION_SEPARATOR.join(path)
        overhead = self.tokens(f"{prefix}\n") if prefix else self.tokens("")
        reserve = max(self.count(lead) - 2 + 1, 0) if lead else 0
        size = self.budget - overhead + 2 - reserve
        while size >= 3:
            pieces = [piece for piece in semchunk.chunk(body, chunk_size=size, token_counter=self.count) if piece.strip()]
            texts = [self._part_text(path, piece, lead, index) for index, piece in enumerate(pieces)]
            if pieces and all(self.tokens(text) <= self.budget for text in texts):
                return pieces
            size -= 1
        raise ChunkOverBudget(self.ctx.document_id, ordinal)

    def _part_text(self, path: Sequence[str], piece: str, lead: str, index: int) -> str:
        body = piece if index == 0 or not lead else f"{lead} {piece}"
        return self.text_of(path, body)

    # --- emitting ------------------------------------------------------------------------

    def ordinal_for(self, base: str) -> str:
        """The A26b occurrence suffix: `~n` on the n-th (n >= 2) use of a base ordinal."""
        count = self._occurrences.get(base, 0) + 1
        self._occurrences[base] = count
        return base if count == 1 else f"{base}~{count}"

    def make_chunk(self, ordinal: str, page: int, path: Sequence[str], text: str) -> Chunk:
        ctx = self.ctx
        return Chunk(
            document_id=ctx.document_id,
            ordinal=ordinal,
            page=page,
            section=SECTION_SEPARATOR.join(path) or None,
            clinic_id=ctx.clinic_id,
            audience=ctx.audience,
            model=ctx.model,
            dimension=self.spec.dim,
            chunker_version=CHUNKER_VERSION,
            content_hash=content_hash(text, CHUNKER_VERSION, ctx.model, ctx.audience, ctx.clinic_id, page),
            text=text,
            token_count=self.tokens(text),
        )

    def emit(self, unit: _Unit) -> list[Chunk]:
        ordinal = self.ordinal_for(unit.base)
        text = self.text_of(unit.path, unit.body)
        if self.tokens(text) <= self.budget:
            return [self.make_chunk(ordinal, unit.page, unit.path, text)]
        pieces = self.split_pieces(unit.path, unit.body, unit.lead, ordinal)
        chunks = []
        for index, piece in enumerate(pieces):
            part_text = self._part_text(unit.path, piece, unit.lead, index)
            chunks.append(self.make_chunk(f"{ordinal}~p{index + 1}", unit.page, unit.path, part_text))
        return chunks

    def prose_units(self, path: Sequence[str], page: int, body: str) -> list[_Unit]:
        """Unstructured text: one `para-{n}` unit per semchunk piece, sentence boundaries only."""
        section = section_slug(path)
        text = self.text_of(path, body)
        if self.tokens(text) <= self.budget:
            pieces = [body]
        else:
            pieces = self.split_pieces(path, body, "", f"{section}/para")
        return [
            _Unit(f"{section}/para-{self.next_number('para', section):03d}", page, tuple(path), piece)
            for piece in pieces
        ]


# --- document types -------------------------------------------------------------------------

_BODY_KINDS = ("paragraph", "list_item")

# A numbered clause marker opens a clause: "1.1 text" (a dotted number) or "1." / "1)". A bare
# number ("30 percent of the fee") is not a marker. A lettered marker ("a)", "(a)", "a.") is a list
# item of the clause it follows, and opens a clause of its own only when no clause is open.
_NUMBERED_MARKER = re.compile(r"^(\d+(?:\.\d+)+|\d+[.)])(?=\s)")
_LETTERED_MARKER = re.compile(r"^(\([a-z]\)|[a-z][.)])(?=\s)")

ROW_SLUG_MAX = 80


def _marker_slug(marker: str) -> str:
    return slug(marker.strip(".)(").replace(".", "-")) or "x"


@dataclass
class _Run:
    """Consecutive body blocks that belong together: one heading, one clause or one prose run."""

    path: tuple[str, ...]
    page: int
    paragraphs: list[str]
    marker: str = ""
    heading: Block | None = None


def _row_units(block: Block, builder: _Builder) -> list[_Unit]:
    """One unit per data row: a sentence restating the section and every column heading (D-14)."""
    path = block.section_path
    label = path[-1] if path else "Table"
    header = block.header or ()
    rows = block.rows or ()
    pages = block.row_pages or ()
    section = section_slug(path)
    units: list[_Unit] = []
    for index, row in enumerate(rows):
        cells = [
            f"{header[i] if i < len(header) else f'Column {i + 1}'} is {cell.strip() or 'not given'}"
            for i, cell in enumerate(row)
        ]
        first = slug(row[0])[:ROW_SLUG_MAX].strip("-") if row else ""
        page = pages[index] if index < len(pages) else block.page
        units.append(_Unit(f"{section}/row-{first or 'blank'}", page, path, f"{label}: {'; '.join(cells)}."))
    return units


def _walk(blocks: Sequence[Block], builder: _Builder, mode: str) -> list[_Unit]:
    """Group blocks into units of meaning for one document type.

    mode "faq": each heading plus the paragraphs up to the next heading is one unit; a question
    (a heading ending in "?") is a `q-{n}` unit, any other heading with body text is prose.
    mode "policy": a numbered marker opens a clause that takes its continuation paragraphs and
    lettered items; text before any clause is prose; a heading ends the open clause.
    mode "prose": body text of one section is one run, split at sentence boundaries.
    Table blocks always flush the open run and become one unit per row.
    """
    units: list[_Unit] = []
    run: _Run | None = None

    def flush() -> None:
        nonlocal run
        if run is not None and run.paragraphs:
            body = "\n".join(run.paragraphs)
            if mode == "faq" and run.heading is not None and run.heading.text.rstrip().endswith("?"):
                section = section_slug(run.path[:-1])
                number = builder.next_number("q", section)
                units.append(_Unit(f"{section}/q-{number:03d}", run.page, run.path, body))
            elif run.marker:
                base = f"{section_slug(run.path)}/clause-{_marker_slug(run.marker)}"
                units.append(_Unit(base, run.page, run.path, body, lead=run.marker))
            else:
                units.extend(builder.prose_units(run.path, run.page, body))
        run = None

    for block in blocks:
        if block.kind == "heading":
            flush()
            run = _Run(block.section_path, block.page, [], heading=block)
            continue
        if block.kind == "table":
            flush()
            units.extend(_row_units(block, builder))
            continue
        if block.kind not in _BODY_KINDS:
            continue
        text = block.text
        if run is not None and run.path != block.section_path and mode != "prose":
            flush()
        if mode == "policy":
            numbered = _NUMBERED_MARKER.match(text)
            lettered = _LETTERED_MARKER.match(text)
            if numbered or (lettered and not (run is not None and run.marker)):
                heading = run.heading if run is not None else None
                flush()
                marker = (numbered or lettered).group(1)  # type: ignore[union-attr]
                run = _Run(block.section_path, block.page, [text], marker=marker, heading=heading)
                continue
        if run is None:
            run = _Run(block.section_path, block.page, [])
        if mode == "prose" and run.path != block.section_path:
            flush()
            run = _Run(block.section_path, block.page, [])
        if not run.paragraphs:
            run.path, run.page = block.section_path, block.page
        run.paragraphs.append(text)
    flush()
    return units


_MODES = {"faq": "faq", "policy": "policy", "catalogue": "prose", "bios": "prose"}


def chunk_blocks(blocks: Sequence[Block], ctx: ChunkContext, count_tokens: Callable[[str], int]) -> list[Chunk]:
    """Chunks for one parsed document, in document order, with unique ordinals (A26b)."""
    if ctx.model not in SUPPORTED_MODELS:
        raise ValueError(f"unsupported model for document {ctx.document_id}")
    mode = _MODES.get(ctx.doc_type)
    if mode is None:
        raise ValueError(f"no chunking rule for doc_type {ctx.doc_type!r} (document {ctx.document_id})")
    builder = _Builder(ctx, count_tokens)
    chunks: list[Chunk] = []
    for unit in _walk(blocks, builder, mode):
        chunks.extend(builder.emit(unit))
    seen: set[str] = set()
    for chunk in chunks:
        if chunk.ordinal in seen:
            # Unreachable by construction (A26b); an assertion, not a data error. Ids only.
            raise RuntimeError(f"duplicate ordinal: document={ctx.document_id} ordinal={chunk.ordinal}")
        seen.add(chunk.ordinal)
    return chunks


# --- operational records (ING-04, A23) ------------------------------------------------------


def record_text(entity_type: str, part: str) -> str:
    """The stored text of one record part: the entity type is its section prefix."""
    return f"{entity_type}\n{part}"


def record_fits(spec: ModelSpec, count_tokens: Callable[[str], int]) -> Callable[[str, str], bool]:
    """The part-level predicate `render_catalog` splits with, measured exactly as it is stored."""
    budget = max_chunk_tokens(spec)

    def fits(entity_type: str, part: str) -> bool:
        return count_tokens(spec.passage_prefix + record_text(entity_type, part)) <= budget

    return fits


def record_chunks(record: RenderedRecord, ctx: ChunkContext, count_tokens: Callable[[str], int]) -> list[Chunk]:
    """One chunk per part of the record, ordinals `record`, `record-2`, ... and page None (A19, A23)."""
    if ctx.model not in SUPPORTED_MODELS:
        raise ValueError(f"unsupported model for record {record.entity_id}")
    spec = SUPPORTED_MODELS[ctx.model]
    budget = max_chunk_tokens(spec)
    chunks: list[Chunk] = []
    for k, part in enumerate(record.parts, start=1):
        ordinal = record_ordinal(k)
        text = record_text(record.entity_type, part)
        tokens = count_tokens(spec.passage_prefix + text)
        if tokens > budget:
            raise ChunkOverBudget(record.entity_id, ordinal)
        chunks.append(
            Chunk(
                document_id=record.entity_id,
                ordinal=ordinal,
                page=None,
                section=record.entity_type,
                clinic_id=record.clinic_id,
                audience=ctx.audience,
                model=ctx.model,
                dimension=spec.dim,
                chunker_version=CHUNKER_VERSION,
                content_hash=content_hash(text, CHUNKER_VERSION, ctx.model, ctx.audience, record.clinic_id),
                text=text,
                token_count=tokens,
            )
        )
    return chunks


__all__ = [
    "BUDGET_CEILING",
    "CHUNKER_VERSION",
    "RECORD_ORDINAL",
    "RECORD_ORDINAL_PATTERN",
    "Chunk",
    "ChunkContext",
    "ChunkOverBudget",
    "chunk_blocks",
    "content_hash",
    "is_record_ordinal",
    "max_chunk_tokens",
    "record_chunks",
    "record_fits",
    "record_ordinal",
    "record_text",
    "section_slug",
    "slug",
]
