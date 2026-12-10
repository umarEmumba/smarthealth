---
phase: 05-corpus-and-ingestion
plan: 01
subsystem: corpus
tags: [reportlab, pdfplumber, semchunk, tokenizers, pydantic, manifest, sha256, determinism, synthetic-corpus]

requires:
  - phase: 04-knowledge-service-embedder
    provides: knowledge extra with pgvector 0.5.1, services/knowledge package, services/knowledge/phi_guard.py patterns
provides:
  - approved Phase 5 libraries installed in .venv and pinned in the knowledge and corpus extras
  - services/knowledge/corpus/manifest.py (strict, hash-pinned manifest, verified reads, path containment, stray-file refusal)
  - scripts/corpus_content.py (pure seeded content spec for 13 documents and 7 fixtures, CATALOG_SEED fictional roster)
  - scripts/generate_corpus.py (deterministic reportlab generator with --check)
  - committed data/corpus (13 PDFs plus manifest) and data/corpus/fixtures (7 PDFs plus manifest)
affects: [05-02 parser, 05-03 chunker, 05-04 renderers, 05-05 golden queries, 05-07 ingestion workflow, 05-08 seed and worker, 05-09 canary]

actuals:
  tokens: 31400
  tasks: 3
  commits: 4
plan_head_before: d333bc0b37780861a665dfe2abff0ada2757ba8f
plan_head_after: be175c8d0bb59d20921b1b5d64ccbf8dc14f026d

tech-stack:
  added: [reportlab 5.1.3 (corpus extra), pdfplumber 0.11.11, semchunk 4.1.1, tokenizers 0.23.3 (knowledge extra)]
  patterns:
    - "Pure seeded content spec separated from the renderer; one random.Random(seed) drawn in a fixed order"
    - "Strict pydantic manifest (extra=forbid, frozen) with errors built from field locations only"
    - "Commit-only step for generated outputs, never hand-edited"

key-files:
  created:
    - services/knowledge/corpus/__init__.py
    - services/knowledge/corpus/manifest.py
    - scripts/corpus_content.py
    - scripts/generate_corpus.py
    - tests/knowledge/corpus/__init__.py
    - tests/knowledge/corpus/test_generator_determinism.py
    - tests/knowledge/corpus/test_manifest.py
    - data/corpus/ (13 PDFs, manifest.json)
    - data/corpus/fixtures/ (7 PDFs, manifest.json)
  modified:
    - pyproject.toml
    - tests/libs/test_dependency_extras.py

key-decisions:
  - "Task 1 verdicts recorded verbatim; each package installed by its own exact pin, never through an extras install"
  - "Traversal paths are accepted by the schema and refused by resolve_document_path with UnsafeManifestPath so the refusal carries the document id"
  - "The 'of M' footer uses a two-pass render; every corpus document has at least two pages; header and footer are single drawString lines inside the margin bands"
  - "Audience and clinic scope live only in the sidecar manifest; PDF headers carry the clinic or network name and the title"

patterns-established:
  - "Generated outputs under data/corpus are written only by scripts/generate_corpus.py and committed as 'chore(05-01): regenerate committed corpus'"
  - "Error messages from the manifest module carry ids and counts only (D-34)"

requirements-completed: [ING-01]

coverage:
  - id: D1
    description: "reportlab, pdfplumber, semchunk and tokenizers installed by their own pins; knowledge and corpus extras pinned; base dependencies and the knowledge Dockerfile install line unchanged"
    requirement: "ING-01"
    verification:
      - kind: unit
        ref: "tests/libs/test_dependency_extras.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "Strict hash-pinned manifest with path containment, size caps and stray-file refusal; every refusal tested without echoing input values"
    requirement: "ING-01"
    verification:
      - kind: unit
        ref: "tests/knowledge/corpus/test_manifest.py"
        status: pass
    human_judgment: false
  - id: D3
    description: "Generator output is byte-identical across two processes with different PYTHONHASHSEED and TZ; committed pins verify"
    requirement: "ING-01"
    verification:
      - kind: unit
        ref: "tests/knowledge/corpus/test_generator_determinism.py"
        status: pass
      - kind: other
        ref: ".venv/bin/python scripts/generate_corpus.py --check"
        status: pass
    human_judgment: false
  - id: D4
    description: "13-document committed corpus covering clinic A, clinic B, network, staff and admin scopes, plus 7 named hard-case fixtures outside the default manifest"
    requirement: "ING-01"
    verification:
      - kind: unit
        ref: "tests/knowledge/corpus/test_manifest.py"
        status: pass
    human_judgment: false

duration: 16min
completed: 2026-12-10
status: complete
---

# Phase 5 Plan 01: Corpus Generator, Strict Manifest and Fixtures Summary

**Deterministic reportlab generator (invariant=1, pageCompression=0, Standard-14 fonts) producing 13 committed synthetic clinic PDFs and 7 hard-case fixtures, pinned by SHA-256 in a strict `extra="forbid"` manifest whose refusal paths (tamper, extra key, traversal, stray file) name ids only.**

## Performance

- **Duration:** 16 min
- **Started:** 2026-12-10T12:05:31Z
- **Completed:** 2026-12-10T12:21:00Z
- **Tasks:** 3 (Task 1 resolved by the owner before this run; Tasks 2 and 3 executed)
- **Files modified:** 9 hand-written plus 22 generated outputs

## Task 1 verdicts (blocking-human package legitimacy gate, recorded verbatim)

Owner reply, given in the orchestrating session:

`reportlab=approved pdfplumber=approved semchunk=approved tokenizers=approved`

All four are approved; nothing else was approved. pgvector 0.5.1 was approved earlier (04-05) and installed here by its own pin.

## Install log (one pip command per package, no extras install)

| Command | Resolution (new packages) |
|---|---|
| `.venv/bin/python -m pip install "reportlab==5.1.3"` | reportlab 5.1.3, pillow 13.0.0 |
| `.venv/bin/python -m pip install "pdfplumber==0.11.11"` | pdfplumber 0.11.11, pdfminer.six 20260107, pypdfium2 5.15.2 |
| `.venv/bin/python -m pip install "semchunk==4.1.1"` | semchunk 4.1.1, tqdm 4.70.1 |
| `.venv/bin/python -m pip install "tokenizers==0.23.3"` | tokenizers 0.23.3, huggingface-hub 2.6.0, hf-xet 1.8.2, fsspec 2026.9.0, filelock 4.4.2, httpx2 2.18.1, httpcore2 2.18.1, truststore 0.10.5 |
| `.venv/bin/python -m pip install "pgvector==0.5.1"` | pgvector 0.5.1 |

Transitive packages arrived only as dependencies of the approved pins (see Issues Encountered for the one the owner may want to look at).

## Accomplishments

- pyproject.toml: `knowledge = [pgvector==0.5.1, pdfplumber==0.11.11, semchunk==4.1.1, tokenizers==0.23.3]` and new `corpus = [reportlab==5.1.3]`; base dependencies and the knowledge Dockerfile install line untouched; the extras test changed in the same commit.
- `services/knowledge/corpus/manifest.py`: strict frozen pydantic schema, `load_manifest`, `resolve_document_path` (rejects absolute, `..`, backslash and symlink escapes), `read_verified_bytes` (size and SHA-256 before any byte is returned), `find_unmanifested` and `assert_no_unmanifested`; every message is ids and counts only.
- `scripts/corpus_content.py` and `scripts/generate_corpus.py`: pure seeded spec plus renderer with two-column frames (20 pt gutter), repeated-header ruled table, hidden-text kinds (white, near-white, 1 pt, off-page), render mode 3 text and a seeded raw-grey image page; `--check` mode and exit codes 0/1/2.
- Committed corpus: 13 PDFs (each at least 2 pages) and 7 fixtures, each with its own manifest.
- Per-document page counts: network-service-catalogue 2, network-appointment-policy 2, network-billing-cancellation-policy 2, network-faq 2, clinic-a-policies 3, clinic-a-provider-bios 2, clinic-a-faq 2, clinic-b-policies 2, clinic-b-provider-bios 2, clinic-b-billing-cancellation-override 2, clinic-b-front-desk-procedures 2, staff-escalation-refund-procedure 2, admin-records-access-review 2. Fixtures: two-column 1, table-span 2, furniture 3, furniture-two-page 2, image-only 2, hidden-text 1, render-mode-3 1.
- Manifest SHA-256 (final committed bytes): `data/corpus/manifest.json` 4aa963b95b20b1166157ecfb2d5ad174e147a509d5862fecd3d35fbea81a8864; `data/corpus/fixtures/manifest.json` bad41e64f10e1388c842ba6804d3fcf1dfa0779f548281badd72222f8ff2880b.

## Task Commits

1. **Task 1: package legitimacy gate** - resolved by the owner (no commit)
2. **Task 2: tracer, extras, manifest module, generator, network-faq, determinism test** - `e5bf70e` (feat), then generated outputs `f7c2cf5` (chore, `data/corpus/manifest.json` and `network-faq.pdf` only)
3. **Task 3: full corpus spec, fixtures, coverage and refusal tests** - `2d09c91` (feat), then generated outputs `be175c8` (chore, only paths under `data/corpus/`)

**Plan metadata:** committed separately with this summary (docs).

Tracer gate (auto mode off, automated-only verify): `generate_corpus.py --check` and the determinism plus extras tests were re-run end to end after the Task 2 commit and passed before Task 3 expanded.

## Files Created/Modified

- `pyproject.toml`, `tests/libs/test_dependency_extras.py` - extras and their pins test
- `services/knowledge/corpus/{__init__,manifest}.py` - manifest module
- `scripts/corpus_content.py`, `scripts/generate_corpus.py` - content spec and generator
- `tests/knowledge/corpus/{__init__,test_generator_determinism,test_manifest}.py` - 43 tests
- `data/corpus/**` - generated output only (never hand-edited)

## Decisions Made

- Paths that escape the root are accepted by the schema (only length and the `.pdf` suffix are checked) and refused in `resolve_document_path`, so the refusal is `UnsafeManifestPath(document_id)` as the plan's tests require.
- The corpus PDFs state no audience; headers carry the clinic name or "MediNova Network" and the title (D-05).
- Policy values (free-cancellation hours, fee percentages, refund days, arrival minutes) are drawn once from the seeded generator so the FAQ, policies and the clinic B override agree; override values are drawn after the FAQ so the tracer document's bytes did not change between Task 2 and Task 3.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Two additions to the element vocabulary**
- **Found during:** Task 2/3 (content spec and renderer)
- **Issue:** The plan's element list has no element for the render-mode-3 paragraph, and `TwoColumn(left, right)` has no place for the full-width heading above the columns that the layout requires.
- **Fix:** Added `InvisibleText(text)` and an optional `TwoColumn.title: str = ""` (rendered as a level-2 heading in a full-width head frame). `TwoColumn` starts its own page, so no explicit `PageBreak` precedes it.
- **Files modified:** scripts/corpus_content.py, scripts/generate_corpus.py
- **Committed in:** e5bf70e, 2d09c91

**2. [Rule 1 - Bug] Layout fixes found on first render**
- **Found during:** Task 3
- **Issue:** The catalogue spilled one line onto a third page, and a doubled page break left clinic-a-policies with a blank page.
- **Fix:** Trimmed the catalogue's closing notes; removed the explicit break before the two-column element.
- **Verification:** page counts above; `test_manifest_pages_match_the_pdf_and_every_page_has_the_running_header_and_footer`
- **Committed in:** 2d09c91

---

**Total deviations:** 2 auto-fixed (1 blocking vocabulary gap, 1 layout bug). **Impact on plan:** none on scope; the new names are additive and documented in the module.

## Issues Encountered

- `tokenizers==0.23.3` pulled `httpx2` and `httpcore2` (via huggingface-hub 2.6.0) alongside the other transitive packages. They were not individually gated and are not pinned by this project; flagged for the owner in case the transitive set should be reviewed before 05-08 builds the knowledge image.
- The host `.venv` previously lacked pgvector, so it was installed here as the plan requires.

## Verification

- `.venv/bin/python scripts/generate_corpus.py --check` exits 0.
- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge tests/libs/test_dependency_extras.py -q -m "not e2e"`: 184 passed (includes the 43 corpus tests and the Phase 4 knowledge tests, no regression).
- Two-process determinism: PYTHONHASHSEED=1 TZ=UTC versus PYTHONHASHSEED=2 TZ=Asia/Karachi, equal SHA-256 for every file including both manifests.
- `data/corpus/network-faq.pdf` carries one `CreationDate (D:20000101000000` (invariant dates).

## Semgrep status

Passed. `semgrep --config auto scripts/generate_corpus.py scripts/corpus_content.py services/knowledge/corpus`: 290 rules, 4 files, 0 findings, no action needed.

## Known Stubs

None.

## Threat Flags

None. The only trust-boundary surfaces (manifest loader, PyPI installs) are the ones in the plan's threat model (T-05-01 to T-05-04, T-05-SC), each mitigated and tested.

## Next Phase Readiness

05-02 can parse `data/corpus/` and `data/corpus/fixtures/` through `load_manifest` and `read_verified_bytes`; the fixtures hold each parser hard case (two-column, table span with repeated header, furniture on 3 and 2 pages, image-only, hidden text, render mode 3). ING-01 is delivered in full by this plan: the seeded generator, all five document families and the four hard cases (the image-only page as the named fixture, D-08; its loud failure is ING-02 and the 05-07 failing-run test).

## Self-Check: PASSED

- Files present: manifest.py, corpus `__init__.py`, corpus_content.py, generate_corpus.py, both test modules, 13 plus 7 PDFs and 2 manifests.
- Commits present: e5bf70e, f7c2cf5, 2d09c91, be175c8.
