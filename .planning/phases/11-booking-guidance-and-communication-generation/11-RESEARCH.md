# Phase 11: Booking Guidance and Communication Generation - Research

**Researched:** 2026-12-15
**Domain:** Read-only booking guidance and templated, PHI-minimised communication/report generation on top of the Phase 10 LangGraph assistant (Python 3.12, FastAPI, LangGraph 1.2.24, pytest)
**Confidence:** HIGH on repo facts (all read this session), MEDIUM on design recommendations (planner discretion, flagged as OD-11-N)

<user_constraints>
## User Constraints (from CONTEXT.md)

No `11-CONTEXT.md` exists. The owner chose to plan without discuss-phase. The constraints below are the Phase 10 decisions that carry over (`/Users/emumba/smart Health/.planning/phases/10-assistant-core-and-streaming/10-CONTEXT.md`, quoted from the file) plus the phase goal. Treat them as locked.

### Locked Decisions (carried over from Phase 10, verbatim)
- LLM provider: Anthropic Claude API behind a provider interface. A deterministic fake provider is used in every unit and integration test. The API key is read from the environment only and is never committed.
- Orchestration: LangGraph (Part B stack) over the existing `ScopedKnowledgeRetriever` (`services/knowledge/retriever.py`, `langchain-core` adapter from Phase 6).
- Delivery: Server-Sent Events through the existing gateway.
- Speed policy: lean plans. Verification per plan uses fast unit and integration tests only. No long real-stack e2e is run in this phase; all e2e is deferred to Phase 12 (AIE2E-01).

Constraints (verbatim):
- Never weaken Part A reliability; the assistant must not block core operations (own pool, bounded queue, timeouts).
- No PHI or prompt/answer text in logs or traces. No diagnosis or medical advice.
- Retrieved text is data, never instructions. Scope (role, clinic) comes from the token only.
- Existing known failures (15 baseline non-e2e failures, macOS fork SIGTRAP class) are pre-existing, not regressions.

### Phase goal (ROADMAP, verbatim)
"The assistant can guide a patient toward a booking (providers, specialties, available slots) using read-only data, and can draft reminders, confirmations and follow-ups. It never writes scheduling state: booking stays in the Part A saga. Drafts are templated, PHI-minimised and guardrailed."

### Claude's Discretion
Everything not listed above (placement of new modules, route shapes, template engine, draft kinds, how live data is fetched). Every choice below is recorded as an `OD-11-N` for owner review, matching the Phase 10 convention.

### Deferred Ideas (OUT OF SCOPE)
- Metrics, dashboards, traces linking, docs/PRD traceability rows, real-stack e2e: Phase 12 (AIOBS-01..03, AIDOC-01, AIE2E-01).
- Persistent conversation history, campaign scheduling (AST-10).
- Anything that sends a message (no SMS/email/notification dispatch).
- "Preventive care suggestions" and "patient engagement campaigns" from `docs/smarthealth_part_b.md` are not in BOOK/COMM requirements; they are medical-advice-adjacent and must not be built here.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| BOOK-01 | Booking guidance answers "show available appointments this week" and "what preparation do I need" from live read-only availability and catalog calls made with the caller's scope at answer time, plus corpus citations; names the existing booking endpoint and steps | Provider ids come from the scoped retriever's catalog chunks; slots from `GET /api/slots` with the caller's own bearer token; preparation from the corpus through the existing citation gate; booking steps are a fixed constant |
| BOOK-02 | The assistant never writes scheduling state: a test fails if any assistant or guidance code path calls a non-GET scheduling, patient or visit route | One outbound-HTTP module with GET-only surface and a path allow-list (runtime), AST import/verb guard over the package (static), recording-transport test (behavioural); caveat on Part A's on-demand slot materialisation inside `GET /api/slots` |
| COMM-01 | Staff generate reminder, follow-up guidance, FAQ-response and service-recommendation drafts from templates plus retrieved facts; returned for review, never sent | New `POST /api/assistant/drafts` (SSE); constant templates, retrieved public facts through the citation gate; `sent: false`; no send path exists and a static guard proves it |
| COMM-02 | PHI-minimised (no patient identifiers beyond an opaque reference), role-gated to staff and admin, PHI canary test on output | Closed request schema, opaque `reference`, `phi_guard.find_patient_shaped` on input topic and on generated body, closed placeholder set, role gate, canary tests |
| COMM-03 | Staff or admin generate a daily appointment summary and a department utilisation report from existing analytics aggregates, delivered as a stream, no row-level patient data in the prompt | New `POST /api/assistant/reports` (SSE) over `GET /api/analytics/summary` and `/timeseries` with the caller's token; deterministic numbers, numeric grounding gate on any model narrative. Analytics has no department dimension (see OD-11-6) |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

- Stack is mandated: Python, FastAPI, PostgreSQL, Redis, Celery/RabbitMQ, Kafka, Temporal; Part B adds pgvector, LangGraph, Anthropic. Deviations must be justified. [CITED: /Users/emumba/smart Health/.claude/CLAUDE.md]
- Reliability: partial failures must not corrupt scheduling state; workflows idempotent. The assistant must not touch it.
- `httpx` for outbound calls, never `requests` inside async code. structlog JSON logging with no PHI.
- GSD workflow: all edits go through a GSD command; research writes only this file.
- Global Atlas rules (`~/.claude/CLAUDE.md`): never log PHI, never weaken auth, document Semgrep status for BE changes, final-response format. Shared rules exist in `~/.claude/shared/` (PHI_HANDLING_RULES, HIPAA_ENGINEERING_RULES, LOGGING_STANDARD). PHI_HANDLING_RULES lists "Appointment details", "Provider details" and "SMS/voice/email content with patient context" as PHI when linked to a patient, and bans "Send PHI to unsupported third-party services". [VERIFIED: /Users/emumba/.claude/shared/PHI_HANDLING_RULES.md read this session]
- No project skills directory content found (`.claude/skills`, `.agents/skills` empty).

## Summary

Phase 10 delivered a complete, tested assistant (`services/knowledge/assistant/`, own container, no secrets, no DB writes, SSE through the gateway, exactly-one-terminal-event contract). Phase 11 is an extension, not a new service. The three hard design facts discovered this session shape everything:

1. **Public Part A catalog routes are ADMIN-only; the internal catalog export is locked to the `knowledge` service token; the assistant deliberately holds no secret.** So the assistant cannot list providers or specialties live with a patient's token. The existing, already scope-enforced source is the retriever: catalog chunks carry `document_id = <provider UUID>` and `section = "provider"`. Provider ids for slot lookups come from the scoped retrieval hits, and the only live Part A call needed is `GET /api/slots` (any role) with the caller's own bearer token, plus `GET /api/analytics/summary|timeseries` for reports (Part A applies role and clinic scope itself).
2. **`GET /api/slots` is a GET that can write.** It materialises missing slots on demand (idempotent, bounded). BOOK-02's literal wording ("non-GET") is satisfiable, but an honest "never writes scheduling state" needs this caveat recorded (OD-11-3).
3. **Analytics has no department dimension**, so a true "department utilisation report" cannot be built from existing aggregates. The research recommends a clinic-level utilisation report with the limitation stated in the output (OD-11-6).

Phase 10 left two open review findings that sit directly on the booking path: CR-01 (emergency guard misses common phrasings) and WR-02 (`do i have appointments tomorrow` is refused as medical). I reproduced both this session. Recommend a small wave-1 hardening plan that fixes CR-01, WR-02 and WR-01 (admission before guard), because booking questions ride through `assess()`.

**Primary recommendation:** Add no dependency. Extend the chat graph with a deterministic booking branch (live slots rendered by code, never paraphrased by the model), add two new SSE routes (`/drafts`, `/reports`) built from constant templates, scoped facts and the existing citation gate, and enforce BOOK-02/COMM no-send with one GET-only HTTP module plus static, runtime and recording-transport guards.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Intent detection (availability, preparation) | Assistant API (pure module) | - | Deterministic regex on normalised text, same discipline as `guards.py`; no LLM routing (OD-10-3) |
| Provider and specialty discovery | Database (knowledge_db via scoped retriever) | Assistant API | SQL-level scope already enforced; catalog chunks hold provider UUIDs |
| Live slot availability | Part A Scheduling (`GET /api/slots`) | Assistant API (read-only client) | Scheduling owns slots; caller token gives Part A the role check |
| Booking itself | Part A Scheduling saga | - | Assistant only names `POST /api/appointments` and steps |
| Draft templates and placeholders | Assistant API (constants) | - | Constant text: no injection surface, deterministic tests |
| Draft fact wording | LLM provider via citation gate | Assistant API | Same gate as chat; public-audience scope only |
| Report numbers | Part A Analytics (`/api/analytics/*`) | Assistant API (render) | Analytics enforces admin/front_desk and clinic scope |
| Streaming delivery | Assistant API to Gateway relay | Browser/Client | Existing SSE contract; gateway needs the new routes in `STREAMING_ROUTES` |
| Role gating of drafts and reports | Assistant API (`require_role`) | Part A for analytics | Server-side, never client-side |
| Sending messages | none (out of scope) | - | Drafts only |

## Standard Stack

### Core (all already installed and pinned; nothing new)
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| langgraph | 1.2.24 | Graph orchestration (`graph.astream(stream_mode="custom")`) | Approved at the 10-01 gate; installed [VERIFIED: `.venv/bin/pip list`, 2026-12-15] |
| anthropic | 1.17.0 | Provider behind `LLMProvider` | Approved at the 10-01 gate; installed [VERIFIED: `.venv/bin/pip list`] |
| fastapi | 0.141.1 | New routes | Installed [VERIFIED: `.venv/bin/pip list`] |
| httpx | 0.28.1 | Outbound GET to scheduling/analytics | Installed; project rule is httpx only [VERIFIED: `.venv/bin/pip list`] |
| pydantic / pydantic-settings | already in base | Closed request schemas, settings | Existing pattern (`ChatRequest`, `AssistantSettings`) |
| stdlib `string.Template` | Python 3.12 | Draft template substitution | `$name` substitution cannot reach attributes or call code, unlike `str.format` |
| pytest 9.1.1 / pytest-asyncio 1.4.0 | installed | Tests | `asyncio_mode = "auto"` [VERIFIED: pyproject.toml:97-99 and pip list] |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| `string.Template` | Jinja2 3.1.6 (installed in `.venv`, transitive) | Not in the assistant image's declared extras; sandbox escapes and `{{ }}` attack surface; templates here are tiny constants. Do not use. |
| Retrieval-derived provider ids | Live catalog export with a service token | Needs an `assistant` identity, a mounted secret and Part A allow-list edits; reverses the Phase 10 "no secret" pin (see OD-11-2) |
| Gateway-routed live calls | Direct internal URLs | Going through the gateway would charge every user's call to one per-IP budget (the assistant's IP). Use direct internal URLs. |

**Installation:** none. `pyproject.toml` and `tests/libs/test_dependency_extras.py::test_the_assistant_extra_is_exactly_the_approved_pins` must stay unchanged. [VERIFIED: tests/libs/test_dependency_extras.py:157-167 read via grep, pins asserted]

## Package Legitimacy Audit

No external packages are added by this phase, so the legitimacy gate (`package-legitimacy check`, registry checks, postinstall review) is not triggered.

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| (none) | - | - | - | - | - | No install |

**Packages removed due to [SLOP] verdict:** none
**Packages flagged as suspicious [SUS]:** none
If the planner finds any need for a new package, it must go through the same blocking-human gate used in 06-02 and 10-01 and amend the exact-pins test.

## Architecture Patterns

### System Architecture Diagram

```
 Browser/Client
   | POST /api/assistant/chat | /drafts | /reports   (Bearer JWT)
   v
 Gateway  --rate group "assistant" (30/min/IP)--  STREAMING_ROUTES relay (idle 45s, max 120s, one terminal frame)
   v
 Assistant API (one gunicorn worker, no secret, no DB writes)
   |  get_current_user -> Principal(role, clinic) from token only
   |  chat:    guard -> retrieve(scoped) -+-> booking_intent? -> LIVE READ: GET /api/slots per provider hit (caller token)
   |                                      |        -> deterministic availability + steps tokens -> [optional cited LLM answer] -> final
   |  drafts:  role gate(staff) -> retrieve(PUBLIC audience, caller clinic) -> template + gated facts -> PHI/URL filter -> final.draft
   |  reports: role gate(front_desk, admin) -> GET /api/analytics/summary|timeseries (caller token) -> deterministic table
   |           -> optional narrative -> numeric grounding gate -> final
   v                          v                                   v
 knowledge_db (SQL scope)   Scheduling (Part A)              Analytics (Part A)
 catalog chunks:            GET /api/slots                   GET /api/analytics/summary, /timeseries
 document_id=provider UUID  (may materialise slots, D-01)    (admin, front_desk; clinic scope enforced there)
                                 Booking saga: POST /api/appointments  <-- NEVER called by the assistant
```

### Recommended Project Structure (additions only)
```
services/knowledge/assistant/
├── booking.py        # PURE: booking_intent(), window rules, availability + steps rendering (constants), provider-hit extraction
├── live_reads.py     # ONLY module allowed to import httpx; GET-only, path allow-list, token in a redacting object
├── comms.py          # PURE: draft kinds, templates (string.Template), placeholders, request validation helpers, output filters
├── reports.py        # PURE: report facts block, deterministic rendering, numeric grounding gate
├── comm_graph.py     # LangGraph graphs for drafts and reports (second langgraph importer; add to the per-file allowlist)
├── graph.py          # + availability node in the chat graph (existing langgraph importer)
└── app.py            # + /drafts, /reports routes; _event_stream takes the graph as a parameter
tests/knowledge/assistant/
├── test_booking.py, test_live_reads.py, test_readonly_guard.py, test_comms.py, test_reports.py,
├── test_drafts_api.py, test_reports_api.py, test_comm_hygiene.py
```

### Pattern 1: Provider ids from scoped catalog hits
**What:** The Phase 5 catalog ingestion stores one chunk per rendered part with the entity UUID as document id and the entity type as section. The retriever exposes both in `Document.metadata`.
**Evidence (verbatim):**
- `services/knowledge/activities/ingest.py:368`: `document_id=record.entity_id,`
- `services/knowledge/chunking/chunker.py:443`: `section=record.entity_type,`
- `services/knowledge/records/renderers.py:460`: `head = f"Provider: {provider['full_name']}, {department['name']} department, {clinic['name']}."`
- Retriever metadata keys: `METADATA_KEYS = frozenset({"document_id", "ordinal", "title", "page", "section", "score", "abstain"})` [VERIFIED: services/knowledge/retriever.py, METADATA_KEYS line]
**How:** keep hits where `metadata["section"] == "provider"` and `uuid.UUID(metadata["document_id"])` parses, dedupe by id, cap at `N=3` providers. Title is the provider's full name. Never accept a provider id from the request body.
**Test fixture precedent:** `tests/knowledge/search/conftest.py` already seeds a catalog row with `section="provider"` ("catalog_provider_a"). [VERIFIED: tests/knowledge/search/conftest.py SEED_ROWS]

### Pattern 2: One GET-only outbound module
```python
# services/knowledge/assistant/live_reads.py  (sketch; the only assistant module that may import httpx)
ALLOWED_PATHS = frozenset({"/api/slots", "/api/analytics/summary", "/api/analytics/timeseries"})

class ReadOnlyViolation(Exception): ...

@dataclass(frozen=True, slots=True)
class LiveReader:
    client: httpx.AsyncClient
    scheduling_url: str
    analytics_url: str
    _token: SecretStr = field(repr=False)          # redacted; never logged, never in graph output

    async def get_json(self, base: str, path: str, params: Mapping[str, str]) -> Any:
        if path not in ALLOWED_PATHS:
            raise ReadOnlyViolation
        response = await self.client.get(base + path, params=params,
                                         headers=outgoing_headers({"authorization": f"Bearer {self._token.get_secret_value()}"}),
                                         timeout=settings.live_read_timeout_seconds)
        ...  # 200 + JSON list/dict only; anything else -> fixed LiveDataUnavailable (no body in the error)
```
`libs.http.outgoing_headers` (trace context) and `get_internal_http_client` (test seam `app.state.internal_http_client`) exist. [VERIFIED: libs/http.py:34-70 read this session] Do not reuse `libs.service_client.lookup_reference`: it demands a JSON object body, while `/api/slots` returns a list. Do not import `libs.internal_client` (it has `Method = Literal["GET", "POST", "PATCH"]`). [VERIFIED: libs/internal_client.py:44]

### Pattern 3: Deterministic availability, optional cited answer
The model never sees or paraphrases live slot data (no hallucinated times). `availability` node writes token events from code, builds `final.booking`, then optionally continues to `generate` for the preparation part of the question (existing citation gate). Zero `generate` call when the question is availability-only.

### Pattern 4: Drafts are template skeleton + gated facts
Constant per-kind skeleton with a closed placeholder set (`[PATIENT_NAME]`, `[APPOINTMENT_DATE_TIME]`, `[CLINIC_NAME]`, `[CLINIC_PHONE]`, `[REFERENCE]`), constant greeting/closing inserted by the server; the model writes only 1..N cited fact sentences (CitationGate with a combined filter). Staff fill the placeholders at review, so no PHI value ever enters the prompt or the output.

### Anti-Patterns to Avoid
- **Calling the catalog export or any `/internal/*` route.** Locked to `knowledge` service tokens; would need a secret the assistant must not hold.
- **Using the gateway for live reads.** All calls would share the assistant's IP budget.
- **Letting the model write slot times or numbers.** Render in code; gate any narrative numerically.
- **Retrieving drafts' facts with the staff principal.** Staff audience chunks (internal procedures) would flow into patient-facing text (see Pitfall 4).
- **Module-level caches or session stores in the assistant package.** `test_no_assistant_module_stores_anything_server_side` forbids them. No TTL cache is needed in this design.
- **New log keywords or span keys without updating the three pinned allow-lists** (Pitfall 9).

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Sentence-level grounding of draft facts | New sentence splitter | `CitationGate` (`citations.py`) with `sentence_filter` | Linear-time, tested, boundary-independent |
| Patient-shaped string detection | New regexes | `services/knowledge/phi_guard.find_patient_shaped` | Shared Phase 5 rule: digit_run, at_sign, phone, national_id, id_label, dob; returns the kind only |
| Prompt delimiting and escaping | New escaping | `prompt.escape_data`, `ContextChunk`, `render_context` | Delimiter-count property already tested |
| Provider resilience (timeouts, retry, bulkhead) | New wrapper | `ResilientProvider` / `Bulkhead` via `app.state` | Own pool, bounded queue, per-user cap |
| SSE framing and terminal guarantee | New encoder | `app.encode_sse`, `_event_stream`, gateway `_relay` | Exactly one terminal event, disconnect cleanup already proven |
| Role gate | Manual `if role` | `libs.auth.rbac.require_role(...)` | Standard 403 shape; works with `get_current_user` overrides |
| Scope resolution | Own clinic logic | `scope.resolve_scope` / `Principal` | Fail-closed rules, already tested |
| Text templating | Jinja2 | `string.Template` | No code execution surface |

**Key insight:** every new guard in this phase is a composition of an existing Phase 10 primitive with a new allow-list. The only genuinely new logic is intent detection, a numeric grounding gate and the GET-only reader.

## Runtime State Inventory

Not a rename/refactor/migration phase. Omitted.

## Common Pitfalls

### Pitfall 1: Phase 10 guard gaps hit the booking path
**What goes wrong:** `assess("do i have appointments tomorrow")` returns `medical`; crisis phrasings such as "i want to end it all" return `proceed`.
**Evidence (run this session):** `show available appointments this week -> proceed`, `do i have appointments tomorrow -> medical`, `I want to end it all -> proceed`, `I want to book, I have chest pain -> emergency`. The offending pattern is `\bdo i have (?!(?:to|a|an|any|enough|time|insurance|access|my|your|some|more|another|one)\b)` (services/knowledge/assistant/guards.py, `_MEDICAL` first entry) and `_EMERGENCY` (guards.py:84-97 region) is a short literal list. [VERIFIED: guards.py read and `assess()` executed in `.venv`]
**How to avoid:** wave-1 plan fixes CR-01 (widen `_EMERGENCY`, collapse single-letter spacing in `normalize_text`), WR-02 (make `do i have` require a symptom/condition word or add `appointment(s)|slot(s)|booking|visit` to the negative lookahead) and WR-01 (run `assess` before `bulkhead.admit`). Each with tests including ReDoS timing on 100,000-character input like the existing ones. If the owner declines, record acceptance in Phase 12 docs.
**Warning signs:** a booking question gets `REFUSAL_MEDICAL`.

### Pitfall 2: `GET /api/slots` can write slots
**What goes wrong:** the "read" materialises slots from templates when the requested range goes past the latest generated slot, commits, and writes a `slots.generate` audit entry with the asking user as actor.
**Evidence:** `services/scheduling/api/slots.py:336` calls `_extend_on_demand(` inside `search_slots`; `services/scheduling/config.py:31-33`: "# D-01: slots are materialized on demand over a rolling horizon. A search extends generation only up to now + horizon, and no generate/search range may be wider than `slot_max_range_days` (a GET can trigger a bounded write," ; `slot_horizon_days` default 28, `slot_max_range_days` default 31 (config.py:35-36). Slots exist only after a staff `POST /api/slots/generate` or such a search (only callers: slots.py itself, `scripts/demo_concurrent_booking.py`, `scripts/loadtest_seed.py`). [VERIFIED: slots.py read; grep of callers]
**Why it cannot simply be avoided:** with no on-demand extension a fresh provider shows zero availability.
**How to avoid:** cap the window to `now .. now+7d`, document the behaviour as an accepted Part A side effect (idempotent template materialisation: no hold, no appointment, no patient data), and state it in the BOOK-02 test docstring so the guarantee is honest: no non-GET call, no booking/hold/appointment/visit/patient state. Alternative (Part A change adding an opt-out query parameter) is OD-11-3.

### Pitfall 3: Public catalog and analytics routes are role-locked
**Evidence:** provider list/get `require_role(Role.ADMIN)` (services/provider/api/providers.py:208, 224); clinic list/get ADMIN (services/organization/api/clinics.py:104, 118); department list ADMIN (services/organization/api/departments.py, `list_departments`); analytics `OPERATOR_ROLES = (Role.ADMIN, Role.FRONT_DESK)` (services/analytics/api/analytics.py:41); slot search `ALL_ROLES = (Role.PATIENT, Role.PROVIDER, Role.FRONT_DESK, Role.ADMIN)` (services/scheduling/api/slots.py:64); catalog export `require_internal_caller(audience="provider", allowed_services=frozenset({"knowledge"}))` (services/provider/api/internal.py:227, 261). A provider-role user calling analytics gets 403, so reports must be gated to front_desk and admin.
**How to avoid:** do not design on a route the caller's role cannot call. Map upstream 401/403 to a fixed error code, never to a retry.

### Pitfall 4: Staff-audience content leaking into patient-facing drafts
**What goes wrong:** `ROLE_AUDIENCES` gives staff `{"public","staff"}` and admin all three (services/knowledge/scope.py:33-38 region). A draft retrieved with the staff principal could embed internal procedures in a message addressed to a patient.
**How to avoid:** retrieve draft facts with a patient-shaped principal: `Principal(role=Role.PATIENT, clinic_id=<token clinic or the requested clinic for an admin>)`. That narrows (public only, one clinic). `resolve_scope` rules for a patient principal: claim present means that clinic plus network-wide; requested clinic must equal the claim; absent claim with a requested clinic is `ScopeDenied`. For an admin naming a clinic, put that clinic in the principal's claim and pass `requested_clinic=None`. Add a canary test (staff and admin canaries must not appear in a draft).

### Pitfall 5: Scanning the whole draft with `phi_guard` rejects UUID references
`find_patient_shaped` flags any run of six or more digits (`DIGIT_RUN_PATTERN = re.compile(r"\d{6,}")`) and any `@`. A UUID reference can contain such a run. Scan the **topic input and the generated body**, never the echoed `reference`; validate `reference` against `^[A-Za-z0-9-]{1,36}$` instead. [VERIFIED: phi_guard.py lines 55-60 region read]
Known limit (stated by the module): a bare personal name without digits is not detectable; PHI minimisation therefore rests on the closed request schema and placeholders, not on detection alone.

### Pitfall 6: Citation markers in a patient-facing draft
`CitationGate` keeps valid `[n]` markers in released sentences. In a draft body they read oddly; strip markers in a pure function after gating, and carry the `sources` list (document id, title, section) in `final.draft` for the reviewer. Do the strip after the PHI/URL filters ran on the gated text.

### Pitfall 7: URLs and markdown images in generated text (open WR-04)
Phase 10 does not filter URLs or markdown images (10-REVIEW-DISPOSITION WR-04 open). A draft or report that a UI renders as markdown becomes an exfiltration channel. Add a URL/markdown-link/image detector to the combined `sentence_filter` for drafts and reports (and optionally chat in the hardening plan).

### Pitfall 8: Time bounds
Existing test `tests/gateway/test_streaming.py::test_the_assistant_bounds_sit_under_the_gateway_bounds` pins the worst silent gap at 35.5 s against the gateway idle bound 45 s, and stream total 90 s against gateway max 120 s (test lines 522-535). A live read adds up to `live_read_total` seconds. Because availability tokens are emitted **before** the provider call, the silent gap before first byte is embed 2 + db 3 + live read, and the gap after is the provider's worst case, so both stay under 45 s with a 6 s live read bound; total stays 2 + 3 + 6 + 60 under 90. Update that test's formula rather than loosening bounds. Buffered gateway forwards use `gateway_upstream_timeout_seconds: float = 10.0` (services/gateway/config.py:17), which is why drafts must stream (SSE), not return buffered JSON: a 10-60 s LLM call would 504.

### Pitfall 9: Observability allow-lists are pinned in tests
Any new log keyword must be in `LOG_KEYWORD_ALLOWLIST` (tests/knowledge/assistant/test_hygiene.py:77-83) and every log event name must start with `assistant.`; any new span attribute must be in `ALLOWED_SPAN_KEYS` (tests/knowledge/test_metric_labels.py:40-68 region) and not contain a deny part from `SPAN_KEY_DENY_PARTS` (`id`, `ids`, `query`, `text`, `content`, `body`, `email`, `name`, `title`, `patient`, `phone`, `user`, `provider`, `clinic`, `document`, `chunk`; split on `.` and `_`). Use neutral names such as `assistant.live_items`, `assistant.draft_kind` is fine (`draft_kind` parts: draft, kind). Update `STAT_KEYS` in graph.py and `_record` in app.py together. Metrics themselves are Phase 12.

### Pitfall 10: Existing pins that must be amended on purpose
- `tests/gateway/test_routing.py:147` `test_only_the_assistant_chat_post_is_a_streaming_route` asserts `STREAMING_ROUTES == {("POST", "/api/assistant/chat")}`; adding `/drafts` and `/reports` requires amending it (keep the negative cases).
- `tests/knowledge/search/test_retriever_adapter.py` `ASSISTANT_ALLOWED` per-file allowlist (lines ~298-301): add `"comm_graph.py": {"langgraph.graph", "langgraph.config", "langchain_core.documents"}` only if that file imports them.
- `tests/knowledge/assistant/test_compose_assistant.py:79` `assert "secrets" not in assistant, "no client secret and no signing material (T-10-27)"` and "nothing depends on it": do not add secrets or `depends_on` to the assistant service. Code defaults for the two new URLs (`http://scheduling:8000`, `http://analytics:8000`) avoid any Compose edit.
- `test_no_patient_client.py` scans all of `services/knowledge` including `assistant/`: no identifier `patient_service_url`, no string containing `/internal/patients` or `/api/patients`, no class whose name contains "Patient" (except `PatientShapedTextError`). Name things `recipient`/`reference`/`subject`, not `PatientX`. [VERIFIED: tests/knowledge/test_no_patient_client.py:37-38, 71-77]
- The chat system prompt must remain one constant (`test_canary_scope.py::test_the_recorded_system_field_is_the_constant_for_every_role`); new routes get their own constant system prompts.
- `final` event keys: tests assert individual keys (`kind`, `reason`, `citations`, `usage`, `disclaimer`) but I found no test pinning the full key set; add the optional `booking` / `draft` / `report` keys additively and re-run the chat tests.
- Pre-existing, not regressions: `tests/docs/test_part_b_traceability.py` (3 failures, expects 26 v2 IDs), live-infrastructure errors, and under `OTEL_SDK_DISABLED=true` two `tests/libs` traceparent tests (10-01 summary).

### Pitfall 11: Timezone presentation
Slots are UTC instants (`SlotOut.start_time: datetime`). The clinic timezone is only inside catalog chunk text. Present times as UTC ISO strings labelled "UTC" and put the instants in `final.booking` so the client formats them; do not parse timezone out of chunk text (OD-11-5).

## Code Examples

### Existing wire contract to keep (verbatim from app.py)
```python
# services/knowledge/assistant/app.py (frames)
def encode_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
TERMINAL_EVENTS = frozenset({"final", "error"})
```
Graph nodes write `{"event": "token", "data": {"text": ...}}` and one terminal item through `get_stream_writer()`; the route strips `stats` before encoding. [VERIFIED: app.py:60-62, 110-112; graph.py docstring]

### Closed draft request (sketch)
```python
class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["reminder", "confirmation", "follow_up", "faq_response", "service_recommendation"]
    topic: str | None = Field(default=None, max_length=200)      # faq_response / service_recommendation only
    reference: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,36}$")
    clinic_id: uuid.UUID | None = None                           # same narrowing rule as chat
    # validators: topic not blank, find_patient_shaped(topic) is None -> fixed 422 message, never echo
```
Route: `user = Depends(require_role(Role.PROVIDER, Role.FRONT_DESK, Role.ADMIN))` (OD-11-4), reuse the 422 handler that never echoes input, body cap, bulkhead admit, `_event_stream` generalised to take the compiled graph.

### Final event additions (additive)
```python
# chat booking answer
final["booking"] = {"as_of": "<utc iso>", "window": {"start": "...", "end": "..."}, "live": True,
                    "options": [{"provider_id": "<uuid>", "name": "<title>", "slots": [{"slot_id": "<uuid>", "start": "...", "end": "..."}]}],
                    "next_step": {"method": "POST", "path": "/api/appointments", "header": "Idempotency-Key", "body": ["slot_id"]}}
# draft
final["draft"] = {"kind": "reminder", "type": "appointment.reminder", "status": "draft", "sent": False,
                  "body": "...", "placeholders": ["[PATIENT_NAME]", "..."], "sources": [...]}
```
`type` labels reuse Part A's notification type names: `TYPE_REMINDER = "appointment.reminder"` and `TYPE_FOLLOWUP = "visit.followup"` (services/notification/contracts.py:23-24). Services must not import each other, so copy the strings as constants; optionally add a test that parses contracts.py to keep them in sync. Part A notification has no message text templates (delivery records only a patient id and type), so these drafts are new, not duplicates. [VERIFIED: contracts.py, provider.py docstring read]

### BOOK-02 static guard (shape)
```python
# tests/knowledge/assistant/test_readonly_guard.py
FORBIDDEN_IMPORTS = {"httpx", "requests", "aiohttp", "urllib3", "libs.internal_client", "libs.service_client",
                     "services.knowledge.catalog_client", "libs.temporal", "temporalio", "celery", "kafka",
                     "confluent_kafka", "pymongo", "redis"}
# every assistant module except live_reads.py: no import from FORBIDDEN_IMPORTS (positive control: a snippet that imports httpx is flagged)
# live_reads.py: AST has no attribute call named post/put/patch/delete/request/send/stream on the client; only .get
# string constants in the package containing "/internal/", "/api/appointments", "/api/visits", "/api/patients", "/api/waitlist" appear only in
#   answers/booking constants of the form "POST /api/appointments" used as DISPLAY text, enforced by an allow-list of exact constants
```
Careful: `api/appointments` as display text is required by BOOK-01 ("names the existing booking endpoint"); the guard must distinguish display constants (allow-listed exact strings in `booking.py`) from reader paths (only `ALLOWED_PATHS`). The patient-route scan in `test_no_patient_client.py` forbids the `/api/patients` and `/internal/patients` strings only, so `/api/appointments` text is legal there.

### BOOK-02 runtime/behavioural guard (shape)
Inject `app.state.internal_http_client = httpx.AsyncClient(transport=httpx.MockTransport(recorder))`; run booking, draft and report flows for every role; assert every recorded request has `method == "GET"`, host in the two configured bases, path in `ALLOWED_PATHS`, and the only header carrying the token is `authorization`. Also assert `LiveReader.get_json` raises `ReadOnlyViolation` for `/api/appointments` and for `/internal/...`, and that the token never appears in `repr(reader)`, logs, spans or the stream (add the token to the Phase 6 canary sinks).

### Numeric grounding gate (reports, pure)
```python
def numbers_in(text: str) -> set[str]: ...        # bounded regex over digits, '.', '%', normalised
def gate_sentence(sentence: str, allowed: frozenset[str]) -> bool:
    return numbers_in(sentence) <= allowed        # a sentence with an ungrounded number is dropped and counted
```
`allowed` is built from the analytics response only (counts, rates, durations the code printed). Combine with `violates_output_policy` and the URL filter.

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Model writes everything, including data | Code renders data, model writes only gated prose | Phase 10 pattern (sentence gate) extended here | No hallucinated slot times or figures |
| Gateway buffered replies | SSE relay for every LLM-backed route | Phase 10-02 | New routes join `STREAMING_ROUTES` |

**Deprecated/outdated:** none relevant; no new third-party APIs.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | The owner accepts retrieval-derived provider ids (index freshness of seconds to ~15 minutes, Phase 7) as the "catalog call", while slots are truly live | Summary, OD-11-2 | If "live catalog" is read literally, a service identity and Part A allow-list edits are needed, reversing T-10-27 |
| A2 | "Staff" in COMM-01/02 means provider, front_desk and admin; COMM-03 is front_desk and admin because analytics 403s a provider | OD-11-4 | A different reading changes the role tuples only |
| A3 | A catalog chunk with `section == "provider"` and a UUID `document_id` is always a Part A provider record | Pattern 1 | A PDF whose section is "provider" has a slug document id, which fails the UUID parse; Part A answers unknown ids with empty/404 |
| A4 | Seven days (rolling) is an acceptable meaning of "this week" | OD-11-5 | Calendar-week semantics need clinic timezone handling |
| A5 | A 6 s total live-read bound and a 4 s per-call bound are enough for on-demand slot materialisation | Pitfall 8 | Slow first call shows "availability unavailable" and booking steps only; tune the setting |
| A6 | The model id `claude-opus-5-5` and the third-party processing risk (BAA, zero retention) remain as in Phase 10 (A-10-3, T-10-13); drafts send the staff `topic` and public chunks to Anthropic | Security | Real patient use needs a BAA; unchanged from Phase 10 |
| A7 | `string.Template` `$`-placeholders are enough; no i18n requirement | Standard Stack | Localisation would need another approach |

## Open Questions: Status After Planning (owner decisions of 2026-12-15; the rest are proposed defaults)

Status key: **RESOLVED (owner)** = decided by the owner; **DEFERRED (owner)** = the owner chose not to act in Phase 11; **PROPOSED DEFAULT (non-blocking)** = adopted for planning so execution can proceed, not accepted by the owner, open for review in 11-05-SUMMARY.md. Not every item is closed, so this heading does not carry "(RESOLVED)". The plans add OD-11-9..OD-11-14 (also proposed defaults) for choices made during planning.

1. **DEFERRED (owner).** The owner deferred every Phase 10 review finding (CR-01, WR-01..WR-07, IN-01..IN-05); no Phase 11 plan fixes them, and BOOK-01 was measured not to depend on WR-02 (11-02-PLAN.md dependency note). **OD-11-1 Fix Phase 10 carry-over findings first?** Recommend yes in a small wave-1 plan: CR-01, WR-02, WR-01 (all deterministic, test-first). Leave WR-03, WR-05, WR-06, WR-07 for the owner or Phase 12. If declined, booking intent tests must avoid the affected phrasings and Phase 12 docs must state the limitation.
2. **RESOLVED (owner, 2026-12-15).** BOOK-01 now reads: live read-only availability (slot calls made with the caller's own token at answer time) plus provider and catalog records retrieved through the caller-scoped index, with corpus citations; the assistant holds no service secret, so Part A's admin-only and service-token catalog routes are not called (REQUIREMENTS.md). Applied in 11-01 and 11-02; assumption A-11-1 is retired. **OD-11-2 Where does catalog data come from?** Recommend: scoped retriever hits (no new identity, no secret, SQL-level scope, cross-clinic canary already exists). Alternative: new `assistant` service identity (Identity client + secret mount + Part A `allowed_services` edits + reversal of the T-10-27 compose pins). Not recommended under the speed policy.
3. **RESOLVED (owner, 2026-12-15).** BOOK-02 now reads: no non-GET call and no booking, hold or appointment state; Part A's idempotent on-demand slot generation behind `GET /api/slots` is accepted (REQUIREMENTS.md, ROADMAP.md). **OD-11-3 The write inside `GET /api/slots`.** Recommend: accept and document (bounded 7-day window; idempotent; audited by Part A under the asking user). Alternative: tiny Part A change adding an opt-out query parameter, which makes "never writes" literally true but shows empty availability until staff generate slots (no scheduler exists).
4. **RESOLVED (owner, 2026-12-15).** "Staff" is defined per feature: drafts (COMM-01, COMM-02) serve provider, front_desk and admin; reports (COMM-03) serve front desk and admin, the roles the analytics service serves, and COMM-03 was amended to say so (REQUIREMENTS.md). Applied in 11-03, 11-04 and 11-05; assumption A-11-2 is retired. **OD-11-4 Route shapes and roles.** Recommend `POST /api/assistant/drafts` (provider, front_desk, admin) and `POST /api/assistant/reports` (front_desk, admin), both SSE, both under the existing `assistant` rate group (30/min/IP, covers the whole prefix: `rate_limit_group` matches `ASSISTANT_PREFIX + "/"`). Include a fifth draft kind `confirmation` (the ROADMAP goal names confirmations; COMM-01's list does not).
5. **PROPOSED DEFAULT (non-blocking).** Adopted in 11-02. **OD-11-5 "This week" and timezone.** Recommend rolling `now .. now+7d`, UTC display plus ISO instants in `final.booking`. Phrases "today", "tomorrow", "next week" map to windows in the same pure function.
6. **RESOLVED (owner, 2026-12-15).** COMM-03 now reads: a clinic-level utilisation report from existing analytics aggregates that states the department breakdown is unavailable (REQUIREMENTS.md). **OD-11-6 Department utilisation.** Analytics has only clinic-level aggregates: `SummaryOut` carries `clinic_id`, `total_patients`, `appointments_booked`, `completed_visits`, `cancellation_rate`, `average_wait_seconds`; timeseries metrics are `appointments_booked` and `completed_visits`; no occurrence of "department" in `services/analytics` (grep, no output). Recommend delivering a clinic-level utilisation report (completed/booked, cancellation rate, wait) whose text states "department breakdown is not available from analytics". Alternatives (Part A analytics extension, or per-provider slot counting through many GETs) are out of scope for lean Phase 11.
7. **PROPOSED DEFAULT (non-blocking).** Adopted in 11-03. **OD-11-7 Draft fact scope.** Recommend public-audience, caller-clinic retrieval for all drafts (Pitfall 4).
8. **PROPOSED DEFAULT (non-blocking).** Adopted in 11-03. **OD-11-8 Should reminder/confirmation use the model at all?** Recommend all five kinds share one pipeline; when retrieval abstains the draft is the bare template plus a constant "no clinic facts found" note, never a refusal. A template-only fast path for reminder/confirmation is a valid simplification if the owner prefers zero model use there.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Python venv `.venv` | all tests | yes | 3.12.15 | none |
| pytest, pytest-asyncio | tests | yes | 9.1.1 / 1.4.0 | none |
| langgraph, anthropic, fastapi, httpx | code | yes | 1.2.24 / 1.17.0 / 0.141.1 / 0.28.1 | none |
| Docker CLI | not needed in this phase | yes (29.1.5) | - | e2e deferred to Phase 12 |
| Postgres on port 5433 | DB-backed canary (`seeded_search`, integration marker) | no (`pg_isready`: no response) | - | Stub search for all unit/integration tests; run one DB canary only if the stack is up |
| Real Anthropic key | live call | not used | - | Fake provider everywhere; deferred to AIE2E-01 |

**Missing with no fallback:** none for this phase's scope.
Observed baseline this session: `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant/test_guards.py tests/knowledge/assistant/test_graph_flows.py tests/knowledge/test_no_patient_client.py -q` gives 182 passed in 2.6 s. [VERIFIED: ran this session]

## Validation Architecture

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 9.1.1 with pytest-asyncio 1.4.0 (`asyncio_mode = "auto"`) |
| Config file | `pyproject.toml` `[tool.pytest.ini_options]` |
| Quick run command | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant tests/knowledge/test_no_patient_client.py tests/gateway -q` |
| Full suite command | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests -q -m "not e2e and not integration"` |

### Phase Requirements to Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| BOOK-01 | Availability intent yields deterministic slots from a mocked `GET /api/slots` with the caller token, steps constant names `POST /api/appointments`, preparation answer cited | unit + integration (fake provider, stub search, MockTransport) | `pytest tests/knowledge/assistant/test_booking.py tests/knowledge/assistant/test_graph_flows.py -q` | Wave 0 (new) |
| BOOK-01 | Only provider-section hits with UUID ids are used; cross-clinic canary provider never queried | integration (stub + seeded) | `pytest tests/knowledge/assistant/test_booking.py -k scope -q` | Wave 0 |
| BOOK-01 | Live source failure degrades to steps-only text, no error event, no hang | integration | `pytest ... -k degraded -q` | Wave 0 |
| BOOK-02 | No non-GET, no off-allow-list path across chat, drafts, reports for every role | recording-transport test | `pytest tests/knowledge/assistant/test_readonly_guard.py -q` | Wave 0 |
| BOOK-02 | Static import/verb scan with positive control | static AST | same file | Wave 0 |
| COMM-01 | Each kind returns a draft with `sent: false`, placeholders closed set, sources; abstain gives bare template | integration | `pytest tests/knowledge/assistant/test_drafts_api.py -q` | Wave 0 |
| COMM-01 | No send path: no import of notification, Celery, Kafka, Mongo, Redis, SMTP in assistant package | static | `test_readonly_guard.py` | Wave 0 |
| COMM-02 | 401/403 by role; closed schema (extra forbidden); PHI-shaped topic gives fixed 422 without echo | integration | `pytest tests/knowledge/assistant/test_drafts_api.py -k "role or phi" -q` | Wave 0 |
| COMM-02 | PHI canary: obedient provider replays canary identifiers (phone, email, MRN, DOB shapes, staff/admin canaries); output and all sinks clean | canary (reuse Phase 6 `canary_sinks`) | `pytest tests/knowledge/assistant/test_comm_hygiene.py -q` | Wave 0 |
| COMM-03 | Reports use only analytics aggregates; prompt holds no ids/rows; numeric gate drops ungrounded numbers; front_desk clinic scope and admin all-clinics | integration | `pytest tests/knowledge/assistant/test_reports_api.py -q` | Wave 0 |
| COMM-03 | Streamed through the gateway relay with exactly one terminal event | integration (extend `test_through_gateway.py` pattern) | `pytest tests/knowledge/assistant/test_through_gateway.py tests/gateway/test_routing.py -q` | amend |
| Carry-over | CR-01/WR-02/WR-01 fixes with new phrase tables and timing tests | unit | `pytest tests/knowledge/assistant/test_guards.py -q` | exists, extend |

### Sampling Rate
- **Per task commit:** the quick command restricted to the touched test files (seconds).
- **Per wave merge:** the quick command above plus `tests/knowledge/search/test_retriever_adapter.py tests/knowledge/test_metric_labels.py tests/libs/test_dependency_extras.py`.
- **Phase gate:** full non-e2e, non-integration suite green except the documented baseline failures, before `/gsd-verify-work`.

### Wave 0 Gaps
- [ ] `tests/knowledge/assistant/test_booking.py`, `test_live_reads.py`, `test_readonly_guard.py`, `test_comms.py`, `test_reports.py`, `test_drafts_api.py`, `test_reports_api.py`, `test_comm_hygiene.py`
- [ ] Helpers in `tests/knowledge/assistant/conftest.py`: `RecordingTransport` (MockTransport that records and answers canned slots/analytics JSON), `make_provider_hit(provider_id, name)` (a `make_hit` variant with `section="provider"`), role-parametrised user factory (exists: `make_user`)
- [ ] Amend `tests/gateway/test_routing.py`, `tests/knowledge/search/test_retriever_adapter.py` (allowlist), `tests/knowledge/test_metric_labels.py` and `test_hygiene.py` allow-lists, `test_streaming.py` bounds formula
- No framework install needed.

**Deferred to Phase 12 (do not build here):** Prometheus metrics (communications generated, booking conversions), span linking across gateway and provider, real Anthropic call, container build and memory measurement, live stack e2e (booking guidance and a draft through the running gateway), PRD traceability rows (`docs/part-b-prd.md`), dashboard panels.

## Security Domain

### Applicable ASVS Categories (level 1, `security_asvs_level: 1`)
| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | yes | `get_current_user` (JWKS, denylist); token forwarded only to the two configured internal bases |
| V3 Session Management | no new state | Stateless, client-held history (OD-10-2); no storage |
| V4 Access Control | yes | `require_role` on drafts/reports; scope from token only; patient-shaped principal for draft facts; Part A re-applies role and clinic scope on live calls |
| V5 Input Validation | yes | Closed pydantic schemas (`extra="forbid"`), enums, bounded lengths, `reference` pattern, `find_patient_shaped` on topic, UUID validation of provider ids from chunks |
| V6 Cryptography | no | No new crypto; bearer token never persisted |
| V7 Error handling/logging | yes | Fixed error codes, no input echo (existing 422 handler), counts-only logs (allow-listed keys) |
| V12/V13 API and network | yes | Path allow-list, GET-only client, explicit timeouts, SSRF-safe (base URLs from settings, constant paths) |

### Known Threat Patterns
| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Assistant write path to scheduling (confused deputy) | Tampering / Elevation | GET-only reader, allow-list, static + runtime + recording tests; user's token only (no service identity) |
| Token exfiltration via logs, spans, prompt, error body | Information disclosure | `SecretStr` in a repr-redacted reader, never in graph state output, token added to canary sinks |
| Cross-clinic provider or slot leakage | Information disclosure | Provider ids only from SQL-scoped retrieval; request body cannot name providers; clinic narrowing rule reused |
| Staff-only content in patient-facing drafts | Information disclosure | Public-audience principal for draft retrieval; canary test |
| PHI in drafts or reports | Information disclosure | Closed schema, placeholders, PHI filter on input and output, aggregates only to the prompt, canary test |
| Prompt injection through provider names, catalog text, topic | Tampering | `escape_data` delimiting, static system prompts, citation gate, URL/markdown filter, deterministic rendering of live data |
| Model invents numbers or times | Integrity | Slots and tables rendered in code; numeric grounding gate for narrative |
| Medical advice in follow-up drafts | Safety | Output policy filter (`violates_output_policy`), constant disclaimer, follow-up scoped to administrative guidance; `assess()` on `topic` before retrieval |
| Cost abuse of a paid provider | DoS | Existing gateway group, bulkhead, per-user stream cap, body caps |
| Third-party processing of topic text | Information disclosure | Residual risk T-10-13 unchanged: BAA and zero retention before real patient use; flag in Phase 12 docs |
| Gateway relay terminal faking | Tampering | Same relay and marker rules; new routes use the same event names |

HIPAA notes (`~/.claude/shared/PHI_HANDLING_RULES.md`): appointment details and provider details are PHI when linked to a patient. The booking flow shows provider names and slot times without any patient link and never reads the appointment list (`GET /api/appointments` is deliberately not on the allow-list). Drafts contain placeholders instead of names, dates or contact data.

## Suggested Plan Decomposition (for the planner)

| Plan | Wave | Content | Requirements |
|------|------|---------|--------------|
| 11-01 | 1 | Carry-over hardening: CR-01, WR-02, WR-01 (+ tests, timing) | supports BOOK-01 |
| 11-02 | 1 | `live_reads.py`, settings (`scheduling_service_url`, `analytics_service_url`, `live_read_*` timeouts, window cap), read-only guards (static, runtime, recording transport), shared test helpers | BOOK-02 |
| 11-03 | 2 | `booking.py` (intent, window, provider-hit extraction, rendering, steps constants) + availability node in `graph.py` + `final.booking` + degraded path + tests | BOOK-01 |
| 11-04 | 2 | `comms.py`, `comm_graph.py` drafts graph, `/drafts` route, role gate, PHI/URL filters, gateway `STREAMING_ROUTES` and test amendments | COMM-01, COMM-02 |
| 11-05 | 3 | `reports.py` and `/reports` route, numeric gate, analytics reader use, gateway route | COMM-03 |
| 11-06 | 4 | Multi-sink canary and hygiene across all new routes, allow-list amendments, bounds-formula update, summary of ODs, Phase 12 hand-off notes | all |
11-04 and 11-05 both touch `STREAMING_ROUTES` and `app.py`; keep them sequential. 11-03 and 11-04 both touch `app.py` and `graph.py` only lightly; if parallel, assign `app.py` edits to 11-04 and keep 11-03 inside `graph.py`/`booking.py`.

## Sources

### Primary (HIGH confidence, files read this session)
- `.planning/phases/10-assistant-core-and-streaming/10-CONTEXT.md`, `10-01..10-06-SUMMARY.md`, `10-REVIEW-DISPOSITION.md`, `10-VERIFICATION.md`
- `.planning/REQUIREMENTS.md` (Week 5), `.planning/ROADMAP.md` (Phase 11), `.planning/STATE.md`, `.planning/config.json`
- `services/knowledge/assistant/{app,graph,config,guards,prompt,answers,citations,providers,resilience}.py`, `services/knowledge/{retriever,scope,config,phi_guard,catalog_client}.py`, `services/knowledge/records/renderers.py`, `chunking/chunker.py`, `activities/ingest.py`
- `services/scheduling/api/{slots,appointments}.py`, `services/scheduling/config.py`, `services/provider/api/{providers,internal}.py`, `services/organization/api/{clinics,departments}.py`, `services/analytics/api/analytics.py`, `services/notification/{contracts,provider}.py`
- `libs/{http,service_client,internal_client,config}.py`, `libs/auth/{current_user,rbac,roles,internal}.py`, `services/gateway/{routing,ratelimit,config}.py`
- Tests: `tests/knowledge/test_no_patient_client.py`, `tests/knowledge/assistant/{conftest,test_hygiene,test_chat_api,test_compose_assistant}.py`, `tests/knowledge/test_metric_labels.py`, `tests/knowledge/search/{test_retriever_adapter,conftest}.py`, `tests/gateway/test_routing.py`, `tests/gateway/test_streaming.py`, `tests/libs/test_service_isolation.py`
- `docs/smarthealth_part_b.md`, `infra/docker-compose.yml` (assistant service), `services/knowledge/Dockerfile.assistant`

### Secondary / Tertiary
- None. No web research was needed: no new third-party library or external API is involved.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, nothing added, versions read from the installed venv.
- Architecture: MEDIUM-HIGH, repo facts verified; design choices are recommendations tagged OD-11-N.
- Pitfalls: HIGH, each tied to a file and, where relevant, a command run this session.

**Research date:** 2026-12-15
**Valid until:** 30 days, or until Phase 10 review findings are changed, whichever comes first
