---
phase: 05-corpus-and-ingestion
plan: 02
subsystem: parsing
tags: [pdfplumber, pdf-parser, furniture-removal, two-column, hidden-text, ocr-gate, pure-python]

requires:
  - phase: 05-corpus-and-ingestion
    provides: "05-01 hash-pinned corpus, 7 hard-case fixtures, build_corpus() content spec, verified manifest reads"
provides:
  - "parse_pdf(doc_id, data): pure bytes-to-blocks parser (heading, paragraph, table, list_item) with doc_id, page and section_path on every block"
  - "Block frozen dataclass and ParseError family (OcrRequiredError, HiddenTextError, PdfStructureError) with ids-only messages"
  - "Named parser constants tuned on the generated corpus"
affects: [05-03 chunker, 05-07 ingestion workflow (ERROR_TYPES table maps the three class names)]

actuals:
  tokens: 14600
  tasks: 3
  commits: 3
plan_head_before: a3cbe48855a824e3c75bbb61180d29ff110759a7
plan_head_after: c008798d4afdc6e362a844b6c1867f55c06fdfc6

tech-stack:
  added: []
  patterns:
    - "Fixed per-page filter order (A4): render-mode-3 scan, visible-object filter, furniture statistics over all pages, table exclusion, OCR gate"
    - "Third-party exceptions reduced to a class name (cause attribute), raised from None so no pdfminer text reaches a traceback or Temporal history"
    - "Tests derive every expectation from build_corpus() so the spec is the single source"

key-files:
  created:
    - services/knowledge/parsing/__init__.py
    - services/knowledge/parsing/pdf_parser.py
    - tests/knowledge/parsing/__init__.py
    - tests/knowledge/parsing/test_hard_cases.py
    - tests/knowledge/parsing/test_corpus_parse.py
  modified: []

key-decisions:
  - "D-09 confirmed: pdfplumber 0.11.11 satisfies every hard-case assertion on the real fixtures following Pattern 1; the pypdf fallback was not needed and nothing was installed"
  - "Body font size counts table-cell characters as well as prose: a table-heavy document (fixture-table-span has one 18 pt heading and a ruled table) otherwise takes its heading size as the body and finds no headings"
  - "Tables with fewer than 2 rows or 2 columns are not treated as tables (their text stays prose) to avoid ruled boxes becoming one-cell tables"
  - "A new paragraph starts on a line gap above 0.6 x body size, an upward jump (column change), a page change, or a clause or bullet marker following a line that ends a sentence; a numbered marker needs a dot (1. or 1.2), so a wrapped line starting with a bare number such as '30 percent' never splits a paragraph"
  - "Documents of one page keep their running header: furniture needs two or more pages to be recognised (only page-number lines are removed on one page); every corpus document has at least two pages"

patterns-established:
  - "ParseError str() is exactly '{ClassName}: document={doc_id} page={page}'; renaming a class is a change to the 05-07 ERROR_TYPES table"

requirements-completed: []

coverage:
  - id: D1
    description: "A ruled table spanning two pages is one block with the header once, every data row in order and a page per row"
    requirement: "ING-02"
    verification:
      - kind: unit
        ref: "tests/knowledge/parsing/test_hard_cases.py::test_table_spanning_pages_is_one_block_with_header_once"
        status: pass
      - kind: unit
        ref: "tests/knowledge/parsing/test_corpus_parse.py::test_catalogue_table_spans_pages_as_one_block"
        status: pass
    human_judgment: false
  - id: D2
    description: "Running headers, footers and page numbers never survive in any block, on 3-page, 2-page and all 13 corpus documents"
    requirement: "ING-02"
    verification:
      - kind: unit
        ref: "tests/knowledge/parsing/test_hard_cases.py::test_furniture_removed_on_three_and_two_page_documents"
        status: pass
      - kind: unit
        ref: "tests/knowledge/parsing/test_corpus_parse.py::test_document_parses_without_furniture"
        status: pass
    human_judgment: false
  - id: D3
    description: "Two-column pages read column by column; ruled table pages are never flagged"
    requirement: "ING-02"
    verification:
      - kind: unit
        ref: "tests/knowledge/parsing/test_hard_cases.py::test_two_column_page_reads_in_column_order"
        status: pass
      - kind: unit
        ref: "tests/knowledge/parsing/test_corpus_parse.py::test_two_column_policy_page_reads_in_clause_order"
        status: pass
    human_judgment: false
  - id: D4
    description: "White, near-white, tiny and off-page text dropped (also inside column crops); render-mode-3 fails the document with HiddenTextError"
    requirement: "ING-02"
    verification:
      - kind: unit
        ref: "tests/knowledge/parsing/test_hard_cases.py::test_hidden_text_is_dropped"
        status: pass
      - kind: unit
        ref: "tests/knowledge/parsing/test_hard_cases.py::test_render_mode_three_fails_the_document"
        status: pass
    human_judgment: false
  - id: D5
    description: "Image-only page fails with OcrRequiredError (document id and page 2) after furniture removal although raw characters exceed 20; errors carry ids only; random and truncated bytes wrap to PdfStructureError"
    requirement: "ING-02"
    verification:
      - kind: unit
        ref: "tests/knowledge/parsing/test_hard_cases.py::test_image_only_page_requires_ocr_after_furniture_removal"
        status: pass
      - kind: unit
        ref: "tests/knowledge/parsing/test_hard_cases.py::test_random_bytes_raise_pdf_structure_error_without_third_party_text"
        status: pass
    human_judgment: false

duration: 8min
completed: 2026-12-10
status: complete
---

# Phase 5 Plan 02: Structure-Aware PDF Parser Summary

**pdfplumber-based `parse_pdf` that turns hash-pinned PDF bytes into headed, sectioned blocks with cross-page tables joined, running furniture and hidden text stripped, two-column pages read in column order, and image-only pages failing loudly with ids-only errors.**

## Accomplishments

- `services/knowledge/parsing/pdf_parser.py`: the parser contract exactly as planned (`Block`, `parse_pdf`, `ParseError` family, all thirteen named constants plus `PARAGRAPH_GAP_RATIO = 0.6` and `HEADING_JOIN_RATIO = 0.5`), private helpers named as in the plan (`_visible`, `_is_white`, `_has_render_mode_3`, `_furniture_keys`, `_is_two_column`, `_body_size`, `_heading_levels`, `_join_tables`). Pure: bytes in, blocks out, no file or network I/O, no SQLAlchemy, Temporal or embedder import (D-01, D-13).
- Filter order per A4 on every page: render-mode-3 content-stream scan, `within_bbox` plus white/tiny glyph filter, furniture statistics over every page (the image-only page included), tables excluded from prose and from the OCR character count, then the OCR gate.
- Two-column flagged pages are read as full-width crop above the column zone, then left crop, then right crop; table bboxes are excluded from the detector.
- 58 tests: 16 in `test_hard_cases.py` (named fixtures plus a synthetic two-column page with white text proving the filter survives the crop), 42 in `test_corpus_parse.py` (13 documents x furniture, determinism and whole-text round trip, plus catalogue span and two-column policy page).

## D-09 confirmation result

Confirmed. pdfplumber 0.11.11 with the Pattern 1 settings satisfied every assertion on the real generated fixtures first time (table span: 1 block, 70 rows, `row_pages` `[1, 2]`; furniture removed on the 3-page and 2-page fixtures; two-column clauses 1..24 ascending; hidden marker words gone; render mode 3 and image-only raise on the right page). The pypdf fallback and its legitimacy gate were not needed; nothing was installed.

## Constants changed during Task 3

None. Every constant is at its plan value. Task 3 needed no threshold change: all 13 corpus documents parsed, no furniture string survived, and every authored paragraph, list item and heading comes back as exactly one block (`test_every_authored_paragraph_and_heading_comes_back_whole`).

## Performance

Whole corpus (13 documents) parses in 0.61 s; `tests/knowledge/parsing` (58 tests) runs in about 2 s, well under the 30 s bound.

## Task Commits

1. Task 1 (tracer): `1a8ca09` feat(05-02): pdfplumber structure-aware parser tracer. Tracer gate: automated `<verify>` re-run end to end (6 passed), then expanded.
2. Task 2: `b3dada7` test(05-02): two-column order, hidden text, render mode 3 and OCR gate hard cases.
3. Task 3: `c008798` test(05-02): corpus-wide parse, furniture absence, catalogue table span and determinism.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/parsing -q`: 58 passed.
- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/parsing tests/knowledge/corpus tests/knowledge/test_no_patient_client.py -q`: 106 passed.
- Acceptance one-liners print `1 70 [1, 2]` and `OcrRequiredError: document=fixture-image-only page=2`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Body font size ignored table characters**
- **Found during:** Task 1 (table-span fixture)
- **Issue:** with tables excluded from the prose, the only prose on fixture-table-span is its 18 pt heading, so the body size became 18 and the heading was parsed as a paragraph.
- **Fix:** body size counts every non-furniture character, table cells included.
- **Files modified:** services/knowledge/parsing/pdf_parser.py
- **Commit:** 1a8ca09

**Order note:** the Task 1 tracer commit already contained the full parser (the Task 2 two-column, hidden-text and OCR paths were written in the same pass because they share the page pipeline); the Task 2 tests were committed afterwards with the implementation unchanged, rather than strictly before it. The trap assertion that a table page is flagged two-column without table exclusion was dropped from the tests because on the fixture the detector does not flag it even then (the exclusion is still applied and asserted from the flagged-false side).

## Known Stubs

None.

## Corpus observations (not defects)

- clinic-a-policies page 2 renders "Part B: House rules" at 13 pt (the two-column title style), so it parses as a level-2 heading under "Part A" while "Part A" and "Part C" are level 1. That is a layout choice of the 05-01 generator; section paths remain consistent per page and the clause text is intact. Changing it means changing the generator, not the parser.
- One-page documents keep their running header (nothing to compare against); only the two-column and hidden-text fixtures are one page.

## Threat Surface

No new endpoint, auth path or schema. T-05-05 (hidden-text injection) mitigated: char filter and `within_bbox`, render-mode-3 scan, covered on fixtures and on a synthetic two-column page. T-05-06 (text leaking through exceptions) mitigated: ids-only `ParseError`, third-party errors reduced to a class name and raised `from None`, tested. T-05-08 (silent empty text) mitigated by `OcrRequiredError`. Known limitation recorded in the module docstring: Form XObject content streams are not scanned for render mode 3.

## Semgrep

Passed: `semgrep --config p/python --metrics=off services/knowledge/parsing` ran 151 rules on 2 files, 0 findings, no action needed. The plan's `--config auto` command is rejected together with `--metrics=off`, and metrics were not enabled without owner consent; the Python ruleset was used instead.

## Risks and Notes

- ING-02 is NOT marked complete: this plan delivers the parser half, while the run-level failure of a document that needs OCR is wired in 05-07, which also declares ING-02. The requirement completes when 05-07 finishes.
- 05-07's `ERROR_TYPES` table maps the class names `OcrRequiredError`, `HiddenTextError`, `PdfStructureError` to `OcrRequired`, `HiddenText`, `PdfStructure`; the new `ParseError.cause` attribute (class name of a wrapped third-party exception) is available to it.
- `ruff` is not installed in `.venv`, so no lint run was possible.

## Self-Check: PASSED

All five created files exist; commits `1a8ca09`, `b3dada7` and `c008798` exist on the branch; the 106-test run is green.
