# Phase 5: Corpus and Ingestion - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-12-08
**Phase:** 5-Corpus and Ingestion
**Mode:** `--auto` (every gray area auto-selected; recommended option chosen without prompting)
**Areas discussed:** Phase shape, Corpus scope, Generator determinism, Parsing, Chunking, Operational records, Chunk store and generation swap, Temporal ingestion, PHI safety, Golden-query set

---

## Phase shape and ordering

[auto] Phase shape — Q: "Split the phase now or keep it whole?" → Selected: "Keep whole, plan in two halves (pure code, then durable)" (recommended default)

| Option | Description | Selected |
|--------|-------------|----------|
| Keep whole, two halves | Split line stays clean; `/gsd-phase` split is a one-step fallback | ✓ |
| Split now | Two phases: corpus/parsing/chunking, then durable ingestion | |

## Corpus scope

[auto] Corpus — Q: "How large, and which audiences?" → Selected: "Two clinics plus network, 10 to 14 PDFs, audiences public/staff/admin" (recommended default)

| Option | Description | Selected |
|--------|-------------|----------|
| Small, RBAC-shaped corpus | Covers clinic A, clinic B, network, staff-only, admin-only | ✓ |
| Large corpus | More chunks, but the golden set cannot be hand-written | |

## Generator determinism

[auto] Generator — Q: "Which PDF library and how is determinism enforced?" → Selected: "reportlab, seeded `random.Random`, `invariant=1`, committed PDFs, SHA-256 equality test" (recommended default)

| Option | Description | Selected |
|--------|-------------|----------|
| reportlab with invariant mode | No timestamps or random ids in output | ✓ |
| fpdf2 | Smaller, but weaker control over metadata | |

## Parsing

[auto] Parsing — Q: "Extractor and furniture rule?" → Selected: "pdfplumber primary, pypdf fallback by spike, repeated-band furniture detection, OCR-candidate pages fail loudly" (recommended default)

## Chunking

[auto] Chunking — Q: "Chunk unit and budget?" → Selected: "Unit of meaning by type, ceiling near 200 tokens for the 256-token MiniLM window, prefix counted, zero truncated" (recommended default)

## Operational records

[auto] Operational records — Q: "How do availability templates reach ingestion?" → Selected: "New Provider availability-templates export route" (recommended default; the existing providers export has no availability data)

| Option | Description | Selected |
|--------|-------------|----------|
| New export route | Keeps the Phase 4 pagination contract intact | ✓ |
| Extend the providers route | Breaks the tested contract and bloats pages | |

## Chunk store and generation swap

[auto] Store — Q: "How do generations work?" → Selected: "generations/documents/chunks tables, status flip in one transaction, unchanged chunks carried forward, vector(384) with HNSW" (recommended default)

## Temporal ingestion

[auto] Ingestion — Q: "Workflow shape?" → Selected: "Parent corpus workflow, child per document, deterministic workflow ids, per-document status, CLI trigger, no upload endpoint" (recommended default)

## PHI safety

[auto] PHI — Q: "How is 'no patient data' proven?" → Selected: "Source allow-list, extended architecture test, canary test over stored columns, logs and payloads" (recommended default)

## Golden-query set

[auto] Golden set — Q: "Format and size?" → Selected: "YAML, about 40 queries across five buckets, hand-reviewed before Phase 6 relies on it" (recommended default)

---

## Claude's Discretion

PDF layout and wording, module layout, batch sizes and retry timings.

## Deferred Ideas

Hybrid search (RET-09), reconciler and Kafka freshness (Phase 7), admin upload endpoint, OCR, effective-date handling, rule-based PHI scrubber.
