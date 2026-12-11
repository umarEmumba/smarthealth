"""Structure-aware PDF parser (Phase 5, ING-02, Half A: pure code).

`parse_pdf(doc_id, data)` turns PDF bytes into an ordered list of `Block`s: headings, paragraphs,
tables and list items, each carrying the document id, the page and the section path (D-10). It is a
pure function (D-13): it reads no file, opens no socket and imports no SQLAlchemy, Temporal,
asyncpg, pgvector, httpx or embedder client (D-01).

Filter order on every page (A4), fixed by research:

1. render-mode-3 (invisible text) scan of the raw content stream; a hit fails the document with
   `HiddenTextError`. Form XObjects are not scanned (known limitation: text invisible only
   inside a nested form object would pass this check);
2. visible-object filter: `within_bbox(page.bbox)` drops off-page text, then white, near-white and
   tiny glyphs are dropped (D-12);
3. furniture removal (running headers, footers, page numbers) with statistics over EVERY page,
   including a page that later fails the OCR gate (D-10, A3);
4. ruled tables are located and kept out of the prose flow and out of the character count;
5. the OCR gate: fewer than `MIN_TEXT_CHARS` prose characters left on a page that carries an
   image raises `OcrRequiredError`; nothing is returned for the document (D-12).

Two-column pages (D-11) are flagged by a layout check that ignores table areas and are read as a
full-width crop above the columns, then the left column, then the right column.

Errors carry the class name, document id and page number only, never extracted text (D-34): the
text of an extracted PDF can hold anything, and error strings end up in Temporal history.
"""

from __future__ import annotations

import io
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import pdfplumber
from pdfminer.pdftypes import resolve1

# --- named constants (tuned only on the generated corpus) ---------------------------------

MIN_TEXT_CHARS = 20
FURNITURE_MIN_RATIO = 0.6
FURNITURE_MIN_PAGES = 3
MARGIN_BAND = 0.08
LINE_BUCKET_PT = 6
HEADING_RATIO = 1.15
WHITE_MIN = 0.95
CMYK_WHITE_MAX = 0.05
MIN_GLYPH_SIZE = 2.0
GUTTER_HALF_WIDTH = 6
TWO_COLUMN_MIN_LINES = 5
TWO_COLUMN_MAX_STRADDLE = 0.05
BODY_BAND = (0.08, 0.92)

# A line gap larger than this share of the body font size starts a new paragraph.
PARAGRAPH_GAP_RATIO = 0.6
# Lines closer than this share of a heading's font size belong to the same (wrapped) heading.
HEADING_JOIN_RATIO = 0.5
_X_TOLERANCE = 1.5
_Y_TOLERANCE = 3
_LINE_CLUSTER_PT = 3.0

BlockKind = Literal["heading", "paragraph", "table", "list_item"]

# PDF allows any whitespace run (space, tab, CR, LF, FF, NUL) between an operand and its operator.
_RENDER_MODE_3 = re.compile(rb"(?<![\w.])3[ \t\r\n\f\x00]+Tr(?!\w)")
_DIGITS = re.compile(r"\d+")
_PAGE_NUMBER = re.compile(r"^\s*(page\s*#(\s*of\s*#)?|#)\s*$", re.IGNORECASE)
_CLAUSE_MARKER = re.compile(r"^(?:\d+(?:\.\d+)+|\d+\.|[A-Za-z]\)|\([A-Za-z0-9]{1,3}\))\s+\S")
_BULLET_MARKER = re.compile(r"^[•\-–*]\s+\S")
_SENTENCE_END = (".", ";", ":", "!", "?")


# --- errors (ids only, D-34) --------------------------------------------------------------


class ParseError(Exception):
    """Base class: `str()` is `"{ClassName}: document={doc_id} page={page}"` and nothing else."""

    def __init__(self, doc_id: str, page: int | None = None, cause: str | None = None) -> None:
        self.doc_id = doc_id
        self.page = page
        self.cause = cause  # class name of a wrapped third-party exception, never its message
        super().__init__(f"{type(self).__name__}: document={doc_id} page={page}")

    def __reduce__(self) -> tuple[Any, ...]:
        return (type(self), (self.doc_id, self.page, self.cause))


class OcrRequiredError(ParseError):
    """A page has an image and (after furniture removal) almost no text: it needs OCR."""


class HiddenTextError(ParseError):
    """A page carries invisible (render mode 3) text."""


class PdfStructureError(ParseError):
    """The bytes are not a parseable PDF (the third-party exception is reduced to its class name)."""


# --- block model --------------------------------------------------------------------------


@dataclass(frozen=True)
class Block:
    kind: BlockKind
    text: str
    page: int
    section_path: tuple[str, ...]
    doc_id: str
    level: int | None = None
    header: tuple[str, ...] | None = None
    rows: tuple[tuple[str, ...], ...] | None = None
    row_pages: tuple[int, ...] | None = None


@dataclass
class _Line:
    text: str
    top: float
    bottom: float
    x0: float
    x1: float
    size: float
    page: int
    sizes: list[float] = field(default_factory=list)


@dataclass
class _JoinedTable:
    first_page: int
    header: tuple[str, ...]
    rows: list[tuple[str, ...]]
    row_pages: list[int]


# --- visibility ---------------------------------------------------------------------------


def _is_white(color: Any) -> bool:
    """White or near-white fill, tested per colour-space length (gray, RGB, CMYK)."""
    if color is None:
        return False
    values = (color,) if isinstance(color, (int, float)) else tuple(color)
    if not values or not all(isinstance(v, (int, float)) for v in values):
        return False
    if len(values) == 1:
        return values[0] >= WHITE_MIN
    if len(values) == 3:
        return min(values) >= WHITE_MIN
    if len(values) == 4:
        return max(values) <= CMYK_WHITE_MAX
    return False


def _visible(page: Any) -> Any:
    """The page with off-page, tiny and white glyphs removed (D-12)."""

    def keep(obj: Mapping[str, Any]) -> bool:
        if obj.get("object_type") != "char":
            return True
        return obj["size"] >= MIN_GLYPH_SIZE and not _is_white(obj.get("non_stroking_color"))

    return page.within_bbox(page.bbox).filter(keep)


def _has_render_mode_3(page: Any) -> bool:
    """True when the page content stream sets text render mode 3 (invisible text)."""
    contents = getattr(page.page_obj, "contents", None) or []
    if not isinstance(contents, (list, tuple)):
        contents = [contents]
    chunks: list[bytes] = []
    for item in contents:
        stream = resolve1(item)
        if hasattr(stream, "get_data"):
            chunks.append(stream.get_data())
    return bool(_RENDER_MODE_3.search(b"\n".join(chunks)))


# --- lines --------------------------------------------------------------------------------


def _clean(text: str) -> str:
    return " ".join(text.split())


def _make_lines(raw_lines: Iterable[Mapping[str, Any]], page_number: int) -> list[_Line]:
    lines: list[_Line] = []
    for raw in raw_lines:
        text = _clean(raw["text"])
        if not text:
            continue
        sizes = [round(float(c["size"]), 1) for c in raw.get("chars", ()) if c.get("text", " ").strip()]
        if not sizes:
            continue
        dominant = Counter(sizes).most_common(1)[0][0]
        lines.append(
            _Line(
                text=text,
                top=float(raw["top"]),
                bottom=float(raw["bottom"]),
                x0=float(raw["x0"]),
                x1=float(raw["x1"]),
                size=dominant,
                page=page_number,
                sizes=sizes,
            )
        )
    return lines


def _extract_lines(page: Any, page_number: int) -> list[_Line]:
    return _make_lines(page.extract_text_lines(x_tolerance=_X_TOLERANCE, y_tolerance=_Y_TOLERANCE), page_number)


# --- furniture ----------------------------------------------------------------------------


def _line_key(line: _Line) -> tuple[int, str]:
    return (round(line.top / LINE_BUCKET_PT), _DIGITS.sub("#", line.text))


def _in_margin_band(line: _Line, height: float) -> bool:
    return line.top < height * MARGIN_BAND or line.bottom > height * (1 - MARGIN_BAND)


def _furniture_keys(pages_lines: Sequence[Sequence[_Line]], page_heights: Sequence[float]) -> set[tuple[int, str]]:
    """Keys (vertical bucket, digit-normalised text) of running headers, footers and page numbers."""
    page_count = len(pages_lines)
    keys: set[tuple[int, str]] = set()

    # Rule 1 (D-10): the same line, at the same height, on at least 60 percent of >= 3 pages.
    pages_by_key: dict[tuple[int, str], set[int]] = {}
    for index, lines in enumerate(pages_lines):
        for line in lines:
            pages_by_key.setdefault(_line_key(line), set()).add(index)
    needed = max(FURNITURE_MIN_PAGES, math.ceil(FURNITURE_MIN_RATIO * page_count))
    keys.update(key for key, pages in pages_by_key.items() if len(pages) >= needed)

    # Rule 2 (A3): margin-band lines. A page-number line is furniture on any page count; a
    # digit-normalised margin line on EVERY page is furniture on documents of 2 or more pages.
    band_pages: dict[str, set[int]] = {}
    band_keys: dict[str, set[tuple[int, str]]] = {}
    for index, lines in enumerate(pages_lines):
        for line in lines:
            if not _in_margin_band(line, page_heights[index]):
                continue
            key = _line_key(line)
            if _PAGE_NUMBER.match(key[1]) or _PAGE_NUMBER.match(_DIGITS.sub("#", line.text.split("|")[-1])):
                keys.add(key)
            band_pages.setdefault(key[1], set()).add(index)
            band_keys.setdefault(key[1], set()).add(key)
    if page_count >= 2:
        for text, pages in band_pages.items():
            if len(pages) == page_count:
                keys.update(band_keys[text])
    return keys


# --- tables -------------------------------------------------------------------------------


def _normalise_rows(rows: Sequence[Sequence[Any]]) -> list[tuple[str, ...]]:
    return [tuple(_clean(cell) if isinstance(cell, str) else "" for cell in row) for row in rows]


def _join_tables(tables_by_page: Mapping[int, Sequence[Sequence[tuple[str, ...]]]]) -> tuple[dict[tuple[int, int], _JoinedTable], set[tuple[int, int]]]:
    """Join a table that continues on the next page into one table (D-10).

    A table that opens page N+1 continues the last table of page N when the column count matches
    and its first row equals the previous header; that repeated header row is dropped. Returns the
    joined tables keyed by the (page, index) of their first segment and the set of continuation
    segments, which must emit nothing of their own.
    """
    joined: dict[tuple[int, int], _JoinedTable] = {}
    continuations: set[tuple[int, int]] = set()
    group_of: dict[tuple[int, int], tuple[int, int]] = {}
    for page in sorted(tables_by_page):
        for index, rows in enumerate(tables_by_page[page]):
            segment = (page, index)
            previous_tables = tables_by_page.get(page - 1)
            if index == 0 and previous_tables:
                last = (page - 1, len(previous_tables) - 1)
                group = group_of.get(last)
                if group is not None:
                    table = joined[group]
                    if len(rows[0]) == len(table.header) and rows[0] == table.header:
                        table.rows.extend(rows[1:])
                        table.row_pages.extend([page] * (len(rows) - 1))
                        continuations.add(segment)
                        group_of[segment] = group
                        continue
            joined[segment] = _JoinedTable(page, rows[0], list(rows[1:]), [page] * (len(rows) - 1))
            group_of[segment] = segment
    return joined, continuations


# --- two-column layout --------------------------------------------------------------------


def _inside(box: tuple[float, float, float, float], x: float, y: float) -> bool:
    return box[0] - 1 <= x <= box[2] + 1 and box[1] - 1 <= y <= box[3] + 1


def _line_clusters(words: Sequence[Mapping[str, Any]]) -> list[list[Mapping[str, Any]]]:
    clusters: list[list[Mapping[str, Any]]] = []
    anchor = None
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if anchor is None or word["top"] - anchor > _LINE_CLUSTER_PT:
            clusters.append([])
            anchor = word["top"]
        clusters[-1].append(word)
    return clusters


def _column_stats(
    words: Sequence[Mapping[str, Any]],
    mid: float,
    table_bboxes: Sequence[tuple[float, float, float, float]],
    height: float,
) -> tuple[int, int, float | None]:
    """(two-sided lines, straddling words, top of the first two-sided line) in the body band."""
    low, high = height * BODY_BAND[0], height * BODY_BAND[1]
    body = [
        w
        for w in words
        if low <= w["top"] and w["bottom"] <= high
        and not any(_inside(box, (w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2) for box in table_bboxes)
    ]
    left_edge, right_edge = mid - GUTTER_HALF_WIDTH, mid + GUTTER_HALF_WIDTH
    two_sided = 0
    straddlers = 0
    first_top: float | None = None
    for cluster in _line_clusters(body):
        has_left = any(w["x1"] <= left_edge for w in cluster)
        has_right = any(w["x0"] >= right_edge for w in cluster)
        if has_left and has_right:
            two_sided += 1
            if first_top is None:
                first_top = min(w["top"] for w in cluster)
        straddlers += sum(1 for w in cluster if w["x0"] < right_edge and w["x1"] > left_edge)
    return two_sided, straddlers, first_top


def _is_two_column(
    words: Sequence[Mapping[str, Any]],
    mid: float,
    table_bboxes: Sequence[tuple[float, float, float, float]],
    height: float,
) -> bool:
    """True for a page whose body is two columns split by an empty gutter (D-11).

    Table areas are excluded first: a ruled table has no straddling words either and would be
    split at the page midline otherwise.
    """
    two_sided, straddlers, _ = _column_stats(words, mid, table_bboxes, height)
    return two_sided >= TWO_COLUMN_MIN_LINES and straddlers / two_sided <= TWO_COLUMN_MAX_STRADDLE


# --- headings -----------------------------------------------------------------------------


def _body_size(chars: Iterable[Mapping[str, Any]]) -> float:
    """The most common character size (rounded to 0.1 pt): the document's body font."""
    counts = Counter(round(float(c["size"]), 1) for c in chars)
    return counts.most_common(1)[0][0] if counts else 0.0


def _heading_levels(sizes: Iterable[float], body: float) -> dict[float, int]:
    """Distinct sizes of at least HEADING_RATIO x body, ranked descending, become levels 1, 2, ..."""
    larger = sorted({round(s, 1) for s in sizes if body > 0 and s >= HEADING_RATIO * body}, reverse=True)
    return {size: level for level, size in enumerate(larger, start=1)}


# --- per page work ------------------------------------------------------------------------


@dataclass
class _PageData:
    number: int
    height: float
    width: float
    visible: Any
    lines: list[_Line]
    tables: list[tuple[tuple[float, float, float, float], list[tuple[str, ...]]]]
    has_images: bool


def _prose_lines(page: _PageData, furniture: set[tuple[int, str]]) -> tuple[list[_Line], list[_Line], list[_Line]]:
    """(kept prose lines, furniture lines, table lines) of one page."""
    boxes = [bbox for bbox, _ in page.tables]
    kept: list[_Line] = []
    dropped: list[_Line] = []
    in_tables: list[_Line] = []
    for line in page.lines:
        center = ((line.x0 + line.x1) / 2, (line.top + line.bottom) / 2)
        if any(_inside(box, *center) for box in boxes):
            in_tables.append(line)
        else:
            (dropped if _line_key(line) in furniture else kept).append(line)
    return kept, dropped, in_tables


def _read_two_column(page: _PageData, kept: list[_Line], dropped: list[_Line], furniture: set[tuple[int, str]]) -> list[_Line] | None:
    """Reorder a flagged two-column page: full-width part, then the left, then the right column."""
    mid = page.width / 2
    boxes = [bbox for bbox, _ in page.tables]
    furniture_boxes = [(ln.x0, ln.top, ln.x1, ln.bottom) for ln in dropped]
    words = [
        w
        for w in page.visible.extract_words(x_tolerance=_X_TOLERANCE, y_tolerance=_Y_TOLERANCE)
        if not any(_inside(box, (w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2) for box in furniture_boxes)
    ]
    if not _is_two_column(words, mid, boxes, page.height):
        return None
    _, _, first_top = _column_stats(words, mid, boxes, page.height)
    if first_top is None:
        return None
    zone_top = max(0.0, first_top - 1.0)
    bottom = page.height * BODY_BAND[1]
    ordered = [ln for ln in kept if ln.bottom <= zone_top + 0.5]
    for box in ((0.0, zone_top, mid, bottom), (mid, zone_top, page.width, bottom)):
        crop = page.visible.crop(box)
        column = [ln for ln in _extract_lines(crop, page.number) if _line_key(ln) not in furniture]
        column = [ln for ln in column if not any(_inside(b, (ln.x0 + ln.x1) / 2, (ln.top + ln.bottom) / 2) for b in boxes)]
        ordered.extend(sorted(column, key=lambda ln: (ln.top, ln.x0)))
    return ordered


# --- block assembly -----------------------------------------------------------------------


class _Assembler:
    def __init__(self, doc_id: str, body: float, levels: Mapping[float, int]) -> None:
        self.doc_id = doc_id
        self.body = body
        self.levels = levels
        self.blocks: list[Block] = []
        self._stack: list[tuple[int, str]] = []
        self._kind: BlockKind | None = None
        self._lines: list[_Line] = []

    def _path(self) -> tuple[str, ...]:
        return tuple(title for _, title in self._stack)

    def flush(self) -> None:
        if not self._lines or self._kind is None:
            return
        text = " ".join(line.text for line in self._lines)
        page = self._lines[0].page
        if self._kind == "heading":
            level = self.levels[self._lines[0].size]
            while self._stack and self._stack[-1][0] >= level:
                self._stack.pop()
            self._stack.append((level, text))
            self.blocks.append(Block("heading", text, page, self._path(), self.doc_id, level=level))
        else:
            self.blocks.append(Block(self._kind, text, page, self._path(), self.doc_id))
        self._kind = None
        self._lines = []

    def line(self, line: _Line) -> None:
        previous = self._lines[-1] if self._lines else None
        gap = line.top - previous.bottom if previous else 0.0
        if line.size in self.levels:
            joins = (
                self._kind == "heading"
                and previous is not None
                and previous.size == line.size
                and previous.page == line.page
                and 0 <= gap <= HEADING_JOIN_RATIO * line.size
            )
            if not joins:
                self.flush()
                self._kind = "heading"
            self._lines.append(line)
            return
        starts_marker = bool(_CLAUSE_MARKER.match(line.text) or _BULLET_MARKER.match(line.text))
        new_block = (
            previous is None
            or self._kind == "heading"
            or previous.page != line.page
            or gap > PARAGRAPH_GAP_RATIO * self.body
            or gap < 0
            or (starts_marker and previous.text.endswith(_SENTENCE_END))
        )
        if new_block:
            self.flush()
            self._kind = "list_item" if _BULLET_MARKER.match(line.text) else "paragraph"
        self._lines.append(line)

    def table(self, joined: _JoinedTable) -> None:
        self.flush()
        rows = tuple(joined.rows)
        text = "\n".join(" | ".join(row) for row in (joined.header, *rows))
        self.blocks.append(
            Block(
                "table",
                text,
                joined.first_page,
                self._path(),
                self.doc_id,
                header=joined.header,
                rows=rows,
                row_pages=tuple(joined.row_pages),
            )
        )


# --- entry point --------------------------------------------------------------------------


def parse_pdf(doc_id: str, data: bytes) -> list[Block]:
    """Parse PDF bytes into ordered blocks. Raises only `ParseError` subclasses (ids, never text)."""
    state = {"page": None}
    try:
        return _parse(doc_id, data, state)
    except ParseError:
        raise
    except Exception as exc:  # noqa: BLE001 - third-party parser errors are reduced to a class name
        raise PdfStructureError(doc_id, state["page"], cause=type(exc).__name__) from None


def _parse(doc_id: str, data: bytes, state: dict[str, int | None]) -> list[Block]:
    if not isinstance(data, (bytes, bytearray)):
        raise PdfStructureError(doc_id, None, cause=type(data).__name__)
    with pdfplumber.open(io.BytesIO(bytes(data))) as pdf:
        raw_pages = list(pdf.pages)
        if not raw_pages:
            raise PdfStructureError(doc_id, None)

        # 1. invisible (render mode 3) text fails the document before anything else (A4).
        for number, raw in enumerate(raw_pages, start=1):
            state["page"] = number
            if _has_render_mode_3(raw):
                raise HiddenTextError(doc_id, number)

        # 2. visible objects, lines and tables of every page.
        pages: list[_PageData] = []
        for number, raw in enumerate(raw_pages, start=1):
            state["page"] = number
            visible = _visible(raw)
            tables = []
            for table in visible.find_tables():
                rows = _normalise_rows(table.extract())
                if len(rows) >= 2 and len(rows[0]) >= 2:
                    tables.append((tuple(float(v) for v in table.bbox), rows))
            pages.append(
                _PageData(
                    number=number,
                    height=float(raw.height),
                    width=float(raw.width),
                    visible=visible,
                    lines=_extract_lines(visible, number),
                    tables=tables,
                    has_images=bool(raw.images),
                )
            )

        # 3. furniture statistics over every page (including a later OCR failure, A4).
        furniture = _furniture_keys([p.lines for p in pages], [p.height for p in pages])

        # 4 and 5. tables out of the prose, OCR gate, two-column order.
        prose_by_page: dict[int, list[_Line]] = {}
        table_lines: list[_Line] = []
        for page in pages:
            state["page"] = page.number
            kept, dropped, in_tables = _prose_lines(page, furniture)
            table_lines.extend(in_tables)
            if sum(len(ln.text.replace(" ", "")) for ln in kept) < MIN_TEXT_CHARS and page.has_images:
                raise OcrRequiredError(doc_id, page.number)
            ordered = _read_two_column(page, kept, dropped, furniture)
            prose_by_page[page.number] = ordered if ordered is not None else sorted(kept, key=lambda ln: (ln.top, ln.x0))

        state["page"] = None
        # Body font: every non-furniture character, table cells included (a table-heavy document
        # has little prose, and its headings must not be mistaken for the body size).
        body_lines = [*(ln for lines in prose_by_page.values() for ln in lines), *table_lines]
        body = _body_size({"size": s} for ln in body_lines for s in ln.sizes)
        levels = _heading_levels((ln.size for lines in prose_by_page.values() for ln in lines), body)
        joined, continuations = _join_tables({p.number: [rows for _, rows in p.tables] for p in pages if p.tables})

        assembler = _Assembler(doc_id, body, levels)
        for page in pages:
            state["page"] = page.number
            pending = [
                (bbox[1], index, rows) for index, (bbox, rows) in enumerate(page.tables) if (page.number, index) not in continuations
            ]
            for line in prose_by_page[page.number]:
                while pending and pending[0][0] <= line.top:
                    _, index, _ = pending.pop(0)
                    assembler.table(joined[(page.number, index)])
                assembler.line(line)
            for _, index, _ in pending:
                assembler.table(joined[(page.number, index)])
        assembler.flush()
        return assembler.blocks
