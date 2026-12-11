# Phase 4: Knowledge Foundation - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-12-07
**Phase:** 4-Knowledge Foundation
**Areas discussed:** Image-swap safety, Embedder choice rule, Service skeleton scope, Catalog export contract

---

## How the discussion ran

Four gray areas were offered. The first presentation of the area-selection question came back unanswered; on the retry the user replied: "complete whats required, use best practices. make judgment call". No area was individually discussed with the user. Claude therefore decided all four areas as judgment calls, using the milestone research and the existing code, and recorded them in CONTEXT.md as such so they can be reviewed and overridden before planning.

## Image-swap safety

| Option | Description | Selected |
|--------|-------------|----------|
| Backup every database, before/after check, rollback documented | pg_dump -Fc of all databases + globals outside the repo, row-count comparison, replication slots and connectors verified, tag-revert rollback | ✓ |
| Swap and rely on the volume | Faster, no backup | |
| Swap on a copy of the volume first | Safest, costs time and disk | |

**User's choice:** delegated ("use best practices, make judgment call")
**Notes:** Only the `postgres` service changes image; `db-init` keeps the stock image. Bookworm tag explicitly excluded.

## Embedder choice rule

| Option | Description | Selected |
|--------|-------------|----------|
| Thresholds on RSS, throughput, latency, offline start, sanity hit@1; separate container if VM stays under ~85% | bge-small kept if all pass, MiniLM-L6-v2 fallback otherwise | ✓ |
| Pick bge-small outright | Skips measurement | |
| Pick MiniLM outright | Smaller, lower quality, 256-token cap | |

**User's choice:** delegated
**Notes:** Thresholds (600 MiB RSS, 768 MiB limit, 15 chunks/s, 50 ms p95 query) are Claude's judgment and are the first thing to override if the user disagrees.

## Service skeleton scope

| Option | Description | Selected |
|--------|-------------|----------|
| API role only, minimal baseline migration | Health, readiness, one authenticated status endpoint; chunk schema deferred to Phase 5 | ✓ |
| Full api, worker and consumer split now | More up-front, risks fixing the schema early | |

**User's choice:** delegated
**Notes:** Optional dependency extras keep other service images unchanged.

## Catalog export contract

| Option | Description | Selected |
|--------|-------------|----------|
| Allow-listed fields, include inactive, keyset paging, service-token guarded | `{items, next_after}` envelope, `include_inactive=true` for knowledge | ✓ |
| Reuse the public list routes | Leaks account fields and mixes auth models | |
| Push events from Organization and Provider | Larger cross-service change, deferred | |

**User's choice:** delegated
**Notes:** The envelope differs from the public plain-array and `X-Total-Count` convention on purpose.

## Claude's Discretion

Ports, container names, test layout, the benchmark harness and the embedder's web server choice.

## Deferred Ideas

Retrofitted memory limits on existing containers, embedder authentication beyond the private network, a gateway body cap (v1.0 WR-11), and starting ING-01..03 in parallel.
