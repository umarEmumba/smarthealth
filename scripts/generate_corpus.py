"""Deterministic generator for the synthetic clinic corpus (Phase 5, ING-01, D-07, A5).

Turns the pure specification in `scripts/corpus_content.py` into PDF bytes with reportlab and
writes them, together with a strict hash-pinned `manifest.json`, under `data/corpus/` (the
hard-case fixtures go under `data/corpus/fixtures/` with their own manifest). The committed
output is what ingestion reads; ingestion never runs this generator (D-07).

Byte-for-byte reproducibility (run it twice, in any process, on any hash seed or time zone,
and get the same SHA-256 per file):

  * reportlab is pinned (5.1.3) and driven with `invariant=1` (fixed dates and document ids)
    and `pageCompression=0` (no zlib-compressed page streams);
  * only the Standard-14 fonts (Helvetica, Helvetica-Bold) are used, never embedded;
  * every random choice comes from one `random.Random(seed)`; the image-only fixture's pixels
    are seeded raw grey bytes, never Pillow text rendering;
  * nothing reads the clock or the environment.

Usage:
    python scripts/generate_corpus.py [--seed N] [--out DIR] [--check]

    --seed N    seed for the content specification (default: corpus_content.DEFAULT_SEED)
    --out DIR   output directory (default: data/corpus under the repository root)
    --check     regenerate into a temporary directory and compare with --out; write nothing

Exit codes: 0 success (or, under --check, no differences), 1 differences found under --check,
2 invalid arguments.

This is HOST TOOLING: it needs the `corpus` extra (reportlab) and is never installed into a
service image. Half A purity (D-01): no SQLAlchemy, Temporal, asyncpg, pgvector, httpx or
embedder client is imported here.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import random
import re
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

# Repo root on sys.path so `python scripts/generate_corpus.py` can import `scripts.*` and
# `services.*` (the scripts/bootstrap_admin.py precedent).
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from PIL import Image  # noqa: E402
from reportlab.lib.pagesizes import letter  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.utils import ImageReader, simpleSplit  # noqa: E402
from reportlab.platypus import (  # noqa: E402
    BaseDocTemplate,
    Flowable,
    Frame,
    FrameBreak,
    NextPageTemplate,
    PageBreak as RLPageBreak,
    PageTemplate,
    Paragraph,
    Table as RLTable,
    TableStyle,
)

from scripts.corpus_content import (  # noqa: E402
    DEFAULT_SEED,
    DocumentSpec,
    Element,
    Heading,
    HiddenText,
    ImagePage,
    InvisibleText,
    ListItem,
    PageBreak,
    Para,
    Table,
    TwoColumn,
    build_corpus,
)
from services.knowledge.corpus.manifest import (  # noqa: E402
    FIXTURES_DIR,
    MANIFEST_NAME,
    CorpusManifest,
    ManifestDocument,
)

GENERATOR_ID = "reportlab==5.1.3 invariant=1 pageCompression=0"
DEFAULT_OUT = REPO_ROOT / "data" / "corpus"

PAGE_WIDTH, PAGE_HEIGHT = letter
MARGIN = 72.0
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN
CONTENT_HEIGHT = PAGE_HEIGHT - 2 * MARGIN
GUTTER = 20.0
COLUMN_WIDTH = (CONTENT_WIDTH - GUTTER) / 2
TWO_COLUMN_HEAD_HEIGHT = 56.0
HEADER_BASELINE = PAGE_HEIGHT - 40.0  # inside the top margin band
FOOTER_BASELINE = 40.0  # inside the bottom margin band
_ENUMERATED = re.compile(r"^(?:[a-z]\)|\d+\.)\s")
IMAGE_SIZE = (96, 124)  # seeded raw grey pixels, stretched over the page

BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14, spaceAfter=6)
H1 = ParagraphStyle(
    "h1", fontName="Helvetica-Bold", fontSize=18, leading=22, spaceBefore=10, spaceAfter=8, keepWithNext=1
)
H2 = ParagraphStyle(
    "h2", fontName="Helvetica-Bold", fontSize=13, leading=16, spaceBefore=8, spaceAfter=4, keepWithNext=1
)
BULLET = ParagraphStyle(
    "bullet", parent=BODY, leftIndent=16, bulletIndent=4, bulletFontName="Helvetica", bulletFontSize=10
)


# --- custom flowables -------------------------------------------------------------------


class _HiddenFlow(Flowable):
    """One line of text that a reader cannot see: white, near-white, 1 pt or off the page."""

    def __init__(self, kind: str, text: str) -> None:
        super().__init__()
        self.kind = kind
        self.text = text

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        return availWidth, 12.0

    def draw(self) -> None:
        canvas = self.canv
        canvas.saveState()
        size, x = 10, 0.0
        if self.kind == "white":
            canvas.setFillColorRGB(1, 1, 1)
        elif self.kind == "near_white":
            canvas.setFillGray(0.99)
        elif self.kind == "tiny":
            canvas.setFillColorRGB(0, 0, 0)
            size = 1
        elif self.kind == "off_page":
            canvas.setFillColorRGB(0, 0, 0)
            x = -500.0
        else:  # pragma: no cover - the spec vocabulary is closed
            raise ValueError("unknown hidden text kind")
        canvas.setFont("Helvetica", size)
        canvas.drawString(x, 2, self.text)
        canvas.restoreState()


class _InvisibleFlow(Flowable):
    """A paragraph drawn with text render mode 3 (invisible text, OCR-layer style)."""

    LEADING = 14.0

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text
        self._lines: list[str] = []

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self._lines = simpleSplit(self.text, "Helvetica", 10, availWidth)
        return availWidth, self.LEADING * len(self._lines) + 6

    def draw(self) -> None:
        canvas = self.canv
        top = self.LEADING * len(self._lines)
        text = canvas.beginText(0, top - 10)
        text.setTextRenderMode(3)
        text.setFont("Helvetica", 10, self.LEADING)
        for line in self._lines:
            text.textLine(line)
        canvas.drawText(text)


class _ImageFlow(Flowable):
    """A full-frame image of seeded raw grey pixels; draws no text."""

    def __init__(self, seed: int) -> None:
        super().__init__()
        width, height = IMAGE_SIZE
        pixels = random.Random(seed).randbytes(width * height)
        self.image = Image.frombytes("L", IMAGE_SIZE, pixels)

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self._size = (availWidth, availHeight - 2)
        return self._size

    def draw(self) -> None:
        width, height = self._size
        self.canv.drawImage(ImageReader(self.image), 0, 0, width=width, height=height)


# --- element to flowable ----------------------------------------------------------------


def _table(element: Table) -> RLTable:
    columns = len(element.header)
    if columns == 4:
        widths = [190.0, 110.0, 90.0, 78.0]
    else:
        first = CONTENT_WIDTH * 0.4
        widths = [first] + [(CONTENT_WIDTH - first) / (columns - 1)] * (columns - 1)
    data = [list(element.header), *(list(row) for row in element.rows)]
    table = RLTable(data, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0)),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("LEADING", (0, 0), (-1, -1), 11),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("BACKGROUND", (0, 0), (-1, 0), (0.88, 0.88, 0.88)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    return table


def _flowables(element: Element, seed: int, *, is_first: bool, has_more: bool) -> list:
    if isinstance(element, Heading):
        return [Paragraph(escape(element.text), H1 if element.level == 1 else H2)]
    if isinstance(element, Para):
        return [Paragraph(escape(element.text), BODY)]
    if isinstance(element, ListItem):
        if _ENUMERATED.match(element.text):  # "a) ..." already carries its own marker
            return [Paragraph(escape(element.text), BULLET)]
        return [Paragraph(escape(element.text), BULLET, bulletText="-")]
    if isinstance(element, Table):
        return [_table(element)]
    if isinstance(element, HiddenText):
        return [_HiddenFlow(element.kind, element.text)]
    if isinstance(element, InvisibleText):
        return [_InvisibleFlow(element.text)]
    if isinstance(element, ImagePage):
        return [_ImageFlow(seed)]
    if isinstance(element, PageBreak):
        return [RLPageBreak()]
    if isinstance(element, TwoColumn):
        story: list = []
        if not is_first:
            story += [NextPageTemplate("two"), RLPageBreak()]
        story.append(Paragraph(escape(element.title), H2) if element.title else Paragraph("&nbsp;", BODY))
        story.append(FrameBreak())
        for child in element.left:
            story += _flowables(child, seed, is_first=False, has_more=True)
        story.append(FrameBreak())
        for child in element.right:
            story += _flowables(child, seed, is_first=False, has_more=True)
        if has_more:
            story += [NextPageTemplate("single"), RLPageBreak()]
        return story
    raise TypeError("unsupported element")  # pragma: no cover


# --- rendering --------------------------------------------------------------------------


def _build(spec: DocumentSpec, seed: int, total: int | None) -> tuple[bytes, int]:
    buffer = io.BytesIO()
    doc = BaseDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=spec.title,
        author="SmartHealth synthetic corpus",
        subject="Synthetic demo content",
        invariant=1,
        pageCompression=0,
    )

    def on_page(canvas, document) -> None:
        canvas.saveState()
        canvas.setFillColorRGB(0, 0, 0)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(MARGIN, HEADER_BASELINE, spec.header_text)
        shown_total = "?" if total is None else str(total)
        canvas.drawString(MARGIN, FOOTER_BASELINE, f"{spec.footer_label} | Page {document.page} of {shown_total}")
        canvas.restoreState()

    single = PageTemplate(
        id="single",
        frames=[Frame(MARGIN, MARGIN, CONTENT_WIDTH, CONTENT_HEIGHT, 0, 0, 0, 0, id="body")],
        onPage=on_page,
    )
    columns_top = MARGIN + CONTENT_HEIGHT - TWO_COLUMN_HEAD_HEIGHT
    two = PageTemplate(
        id="two",
        frames=[
            Frame(
                MARGIN, columns_top, CONTENT_WIDTH, TWO_COLUMN_HEAD_HEIGHT, 0, 0, 0, 0, id="head"
            ),
            Frame(MARGIN, MARGIN, COLUMN_WIDTH, columns_top - MARGIN, 0, 0, 0, 0, id="left"),
            Frame(
                MARGIN + COLUMN_WIDTH + GUTTER, MARGIN, COLUMN_WIDTH, columns_top - MARGIN, 0, 0, 0, 0, id="right"
            ),
        ],
        onPage=on_page,
    )
    starts_two_column = bool(spec.elements) and isinstance(spec.elements[0], TwoColumn)
    doc.addPageTemplates([two, single] if starts_two_column else [single, two])

    story: list = []
    count = len(spec.elements)
    for index, element in enumerate(spec.elements):
        story += _flowables(element, seed, is_first=index == 0, has_more=index < count - 1)
    doc.build(story)
    return buffer.getvalue(), doc.page


def render_pdf(spec: DocumentSpec, seed: int) -> tuple[bytes, int]:
    """Render one document to PDF bytes; returns (bytes, page count). Two passes for 'of M'."""
    _, pages = _build(spec, seed, None)
    data, pages_again = _build(spec, seed, pages)
    if pages_again != pages:
        raise RuntimeError(f"document {spec.document_id}: page count changed between passes")
    return data, pages


# --- writing and checking ---------------------------------------------------------------


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest_text(manifest: CorpusManifest) -> str:
    return json.dumps(manifest.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"


def _write_set(
    directory: Path, documents: tuple[DocumentSpec, ...], seed: int, clinics: dict[str, str], prefix: str
) -> dict[str, str]:
    directory.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    entries: list[ManifestDocument] = []
    for spec in documents:
        data, pages = render_pdf(spec, seed)
        name = f"{spec.document_id}.pdf"
        (directory / name).write_bytes(data)
        digest = _sha256(data)
        written[f"{prefix}{name}"] = digest
        entries.append(
            ManifestDocument(
                document_id=spec.document_id,
                title=spec.title,
                path=name,
                sha256=digest,
                doc_type=spec.doc_type,
                audience=spec.audience,
                clinic_slug=spec.clinic_slug,
                size_bytes=len(data),
                pages=pages,
            )
        )
    manifest = CorpusManifest(
        version=1, seed=seed, generator=GENERATOR_ID, clinics=dict(clinics), documents=entries
    )
    text = _manifest_text(manifest).encode("utf-8")
    (directory / MANIFEST_NAME).write_bytes(text)
    written[f"{prefix}{MANIFEST_NAME}"] = _sha256(text)
    return written


def write_corpus(out: Path, seed: int) -> dict[str, str]:
    """Write every PDF and manifest under `out`; returns {relative path: sha256}."""
    out = Path(out)
    spec = build_corpus(seed)
    written = _write_set(out, spec.documents, seed, spec.clinics, "")
    if spec.fixtures:
        written.update(_write_set(out / FIXTURES_DIR, spec.fixtures, seed, spec.clinics, f"{FIXTURES_DIR}/"))
    return written


def check_corpus(out: Path, seed: int) -> list[str]:
    """Regenerate into a temporary directory; return relative paths that differ from `out`."""
    out = Path(out)
    with tempfile.TemporaryDirectory() as scratch:
        expected = write_corpus(Path(scratch), seed)
    differing = []
    for relative, digest in expected.items():
        target = out / relative
        if not target.is_file() or _sha256(target.read_bytes()) != digest:
            differing.append(relative)
    for pattern in ("*.pdf", f"{FIXTURES_DIR}/*.pdf"):
        for stray in out.glob(pattern):
            relative = stray.relative_to(out).as_posix()
            if relative not in expected:
                differing.append(relative)
    return sorted(set(differing))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the deterministic synthetic clinic corpus.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true", help="compare with --out instead of writing")
    args = parser.parse_args(argv)  # exits 2 on invalid arguments
    if args.check:
        differing = check_corpus(args.out, args.seed)
        for relative in differing:
            print(f"differs: {relative}")
        print(f"corpus check: {len(differing)} differing file(s)")
        return 1 if differing else 0
    written = write_corpus(args.out, args.seed)
    print(f"wrote {len(written)} files under {os.fspath(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
