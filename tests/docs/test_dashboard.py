"""Static checks on the Architecture & Decision dashboard (plan 02-12, roadmap SC6;
updated by plan 02.1-13 for Phase 2.1 and DASH-04, and by plan 03-19 for Phase 3,
DASH-03 and DASH-04: the five event flows, the nine Phase 3 decision cards, the
Phase 3 evaluation Q&A, the roadmap block and the `v4 · Phase 3` marker; and by plan
09-06 for Part B, KDOC-02: the `v5 · Part B` marker, the Phase 1 to 9 roadmap with one
active phase, the nine Part B decision cards, three Part B flow figures and the Part B
Q&A, with the honesty items stated).

The dashboard must open from disk with networking off (no external script,
stylesheet or font), carry the Phase 2 content the mentor review grades
(implemented flows as inline SVG state diagrams, the Temporal rationale,
layered idempotency, interim mechanisms, the saga-order deviation, Q&A and
the roadmap) and the Phase 2.1 content (the seven-state appointment diagram,
the check-in window, schedule-change and reconciler flows, the new decisions
and the honest "targets, not yet measured" wording), and lose the stale
pre-Phase-2 wording. Visual quality is a manual check (02-VALIDATION
"Manual-Only Verifications"); no test here asserts how the page looks.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

DASHBOARD = Path(__file__).resolve().parents[2] / "docs" / "architecture-dashboard.html"


@pytest.fixture(scope="module")
def html() -> str:
    return DASHBOARD.read_text(encoding="utf-8")


def _section(html: str, section_id: str) -> str:
    match = re.search(rf'<section id="{section_id}">(.*?)</section>', html, re.DOTALL)
    assert match, f"section #{section_id} missing"
    return match.group(1)


def test_self_contained(html: str) -> None:
    assert not re.search(r"<script[^>]+src=\"https?://", html)
    assert not re.search(r"<link[^>]+href=\"https?://", html)
    assert "@import" not in html
    assert not re.search(r"url\(\s*['\"]?https?://", html)


def test_inline_svg_state_diagrams_are_accessible(html: str) -> None:
    svgs = re.findall(r"<svg\b[^>]*>.*?</svg>", html, re.DOTALL)
    assert len(svgs) >= 4
    for svg in svgs:
        opening = svg[: svg.index(">") + 1]
        assert 'role="img"' in opening, opening
        assert "<title" in svg, opening
    flows = _section(html, "flows")
    for states in (
        ("pending", "confirmed", "failed", "cancelled"),
        ("checked_in", "in_progress", "completed"),
        ("waiting", "matched", "booked"),
        ("verified", "voided", "refund_pending", "refunded", "no_refund", "finalized"),
    ):
        assert any(all(state in svg for state in states) for svg in svgs), states
    assert flows.count("<svg") >= 4
    # Phase 2.1 (M1): one diagram carries every new appointment state.
    assert any(all(state in svg for state in ("checked_in", "completed", "no_show")) for svg in svgs)


def test_appointment_svg_draws_all_seven_states(html: str) -> None:
    svgs = re.findall(r"<svg\b[^>]*>.*?</svg>", html, re.DOTALL)
    appointment = [svg for svg in svgs if 'id="sd-appt-t"' in svg]
    assert len(appointment) == 1
    labels = set(re.findall(r'<text class="sd-tx"[^>]*>([^<]+)</text>', appointment[0]))
    assert labels == {
        "pending",
        "confirmed",
        "checked_in",
        "completed",
        "no_show",
        "cancelled",
        "failed",
    }
    assert "<desc" in appointment[0]


def test_version_marker_in_meta_row_and_footer(html: str) -> None:
    # Plan 09-06: the marker moves from v4 · Phase 3 to v5 · Part B (meta row and footer).
    assert html.count("v5 · Part B") >= 2
    assert "v4 · Phase 3" not in html
    assert "v3.1 · Phase 2.1" not in html
    assert "v3 · Phase 2" not in html


def test_phase3_booking_event_flow_present(html: str) -> None:
    flows = _section(html, "flows")
    svgs = re.findall(r"<svg\b[^>]*>.*?</svg>", flows, re.DOTALL)
    booking = [svg for svg in svgs if 'id="sd-ev-booking-t"' in svg]
    assert len(booking) == 1
    opening = booking[0][: booking[0].index(">") + 1]
    assert 'role="img"' in opening
    assert "<title" in booking[0] and "<desc" in booking[0]
    for needle in (
        "outbox",
        "Debezium",
        "smarthealth.appointment.events",
        "notification-trigger",
        "analytics-projection",
        "ReminderWorkflow",
        "Celery",
    ):
        assert needle in booking[0], needle


def test_phase2_content_present(html: str) -> None:
    # Plan 03-19: the Phase 2 callout said "Phase 3 replaces them". Phase 3 has now
    # replaced (or deliberately kept) each interim mechanism, so the needle is the
    # rewritten callout title "Interim mechanisms after Phase 3"; "Phase 3 replaces"
    # itself is asserted GONE in test_stale_text_removed.
    for needle in (
        "Why Temporal, not Celery",
        "outbox",
        "sweeper",
        "Interim mechanisms after Phase 3",
        "billing pre-check before notification",
        "uq_appointments_active_slot",
        "SKIP LOCKED",
    ):
        assert needle in html, needle


def test_phase21_content_present(html: str) -> None:
    flows = _section(html, "flows")
    decisions = _section(html, "decisions")
    for needle in ("check-in window", "schedule change", "reconcil", "no_show", "Phase 2.1"):
        assert needle in html, needle
    # The three new flows live in the flows section, the decisions in decisions.
    for needle in ("Check-in window and appointment states", "Provider schedule change", "Reconcilers"):
        assert needle in flows, needle
    for needle in (
        "Audit after commit",
        "Schedule-change delivery",
        "Which slots are stale",
        "Reconciler mechanism",
        "Single-use refresh tokens",
        "Load test and NFRs",
    ):
        assert needle in decisions, needle
    # Honest about the unmeasured targets and the open risks.
    for needle in ("not yet measured", "billing_pending", "audit.write_failed"):
        assert needle in html, needle


def test_qa_covers_phase21_themes(html: str) -> None:
    qa = _section(html, "qa").lower()
    for needle in (
        "checked in from cancelling",
        "provider changes their schedule",
        "fails after the database commit",
        "stuck states",
        "load and availability targets",
        "not yet verified",
        "not yet measured",
    ):
        assert needle in qa, needle
    # The pre-2.1 claim that no load test exists must be gone.
    assert "no load test" not in html.lower()


def test_qa_covers_phase2_questions(html: str) -> None:
    qa = _section(html, "qa").lower()
    for needle in ("double-book", "idempoten", "worker dies", "not yet verified"):
        assert needle in qa, needle


def _roadmap_blocks(html: str) -> dict[str, tuple[bool, str]]:
    """Roadmap block title (the p-num line) to (is active, block body)."""
    roadmap = _section(html, "roadmap")
    blocks: dict[str, tuple[bool, str]] = {}
    for active, body in re.findall(r'<div class="phase( active)?">(.*?)</div>\s*</div>', roadmap, re.DOTALL):
        p_num = re.search(r'<div class="p-num">(.*?)</div>', body, re.DOTALL)
        assert p_num, "a roadmap block has no p-num line"
        blocks[re.sub(r"\s+", " ", p_num.group(1))] = (bool(active), body)
    return blocks


def _block(blocks: dict[str, tuple[bool, str]], title: str) -> tuple[str, bool, str]:
    matches = [(p_num, active, body) for p_num, (active, body) in blocks.items() if p_num.startswith(title)]
    assert len(matches) == 1, f"expected exactly one roadmap block starting {title!r}, found {len(matches)}"
    return matches[0]


def test_roadmap_marks_part_b_phase_9_active(html: str) -> None:
    """Plan 09-06 replaces test_roadmap_marks_phase_3_active: v1.0 shipped, so Phases 1 to 3 are
    complete; Part B is Phases 4 to 9 with exactly one active block (Phase 9), and no block
    claims more than the verification files do."""
    blocks = _roadmap_blocks(html)
    for title in ("Phase 1 ·", "Phase 1.1 ·", "Phase 2 ·", "Phase 2.1 ·", "Phase 3 ·"):
        p_num, active, _body = _block(blocks, title)
        assert re.search(r"\bcomplete\b", p_num) and not active, (title, p_num)
    assert len({body for _active, body in blocks.values()}) == len(blocks)
    for title in ("Phase 4 ·", "Phase 5 ·", "Phase 6 ·", "Phase 7 ·", "Phase 8 ·", "Phase 9 ·"):
        _block(blocks, title)
    assert sum(active for active, _body in blocks.values()) == 1
    p9_num, p9_active, p9 = _block(blocks, "Phase 9 ·")
    assert p9_active
    assert "pending" in p9_num and "phase gate" in p9_num and "visual check" in p9_num, p9_num
    assert not re.search(r"\bcomplete(d)?\b", p9_num), p9_num
    for title in ("Phase 4 ·", "Phase 5 ·", "Phase 6 ·"):
        p_num, active, _body = _block(blocks, title)
        assert re.search(r"\bcomplete\b", p_num) and not active, (title, p_num)
    # Phase 7 is human_needed: its p-num never says complete.
    p7_num, _active, p7 = _block(blocks, "Phase 7 ·")
    assert not re.search(r"\bcomplete(d)?\b", p7_num), p7_num
    assert "human_needed" in p7_num, p7_num
    # Phase 8 states the two unmet requirements and the drills that were not run.
    _p8_num, _active, p8 = _block(blocks, "Phase 8 ·")
    assert "not met" in p8 and "KNFR-02" in p8 and "KNFR-04" in p8
    # Phase 3 states the v1.0 facts: NFRs not met, 3.1 and 3.2 carried forward and not executed.
    _p3_num, _active, p3 = _block(blocks, "Phase 3 ·")
    assert "EVENT-01..05" in p3 and "DASH-03..04" in p3
    assert "NFR-01..05" in p3 and "not met" in p3
    assert "3.1" in p3 and "3.2" in p3 and "carried forward" in p3 and "not executed" in p3
    for reqs in ("KNW-01..05", "ING-01..06", "RET-01..05", "FRESH-01..02", "KOBS-01..02", "KDOC-01..03"):
        assert any(reqs in body for _active, body in blocks.values()), reqs


def test_stale_text_removed(html: str) -> None:
    assert "Hand a reminder job to Celery" not in html
    assert "implemented in Phase 2" not in html
    booking = _section(html, "flows")
    assert "via the outbox" not in booking
    # Plan 03-19: claims that Phase 3 made false (see docs/architecture.md section 10).
    for stale in (
        "scaffolding only",
        "no producer/consumer code yet",
        "no tasks defined yet",
        "Phase 3 replaces",
        "have no HTTP listener and no metrics yet",
        "Workers expose no metrics",
        "workers expose no metrics",
        "Grafana dashboards are not yet built",
        "A lost start is picked up by the <strong>sweeper</strong>",
        "Phase 3 removes the availability coupling",
        "event infrastructure does not exist yet",
        "a dedicated Audit service is Phase 3",
        "Phase 3 observability measures them",
        "nothing is delegated to it yet",
        "compute a projection",
        # Plan 03-26 (CR-01): an outage is dead-lettered as TransientExhausted once the cap is reached.
        "retried and never dead-lettered",
        "the message is never dead-lettered",
        "an outage delays an event and never drops it",
    ):
        assert stale not in html, stale


# --------------------------------------------------------------------------- Phase 3 (plan 03-19)

PHASE3_FLOWS = {
    "booking": ("outbox", "Debezium", "smarthealth.appointment.events", "notification-trigger", "analytics-projection", "ReminderWorkflow", "Celery"),
    "cancel": ("appointment.cancelled", "rescheduled", "notification-trigger", "signal", "reminder-", "cancelled_at", "emits nothing"),
    "visit": ("visit.completed", "visit-downstream", "VisitCompleted", "followup-", "sweeper is retired", "appointment.completed", "backfill_visit_completed_events"),
    "notify": ("notifications.send", "ReminderWorkflow", "dedupe_key", "notifications.dlq", "smarthealth.dlx", "skipped_closed", "skipped_stale", "idempotency key", "intent records"),
    "analytics": ("analytics-consumer", "processed_events", "/api/analytics", "grafana_ro", "cutover", "rebuild", "EVENT-04", "ONE tx"),
}


def _event_svgs(html: str) -> dict[str, str]:
    flows = _section(html, "flows")
    found: dict[str, str] = {}
    for svg in re.findall(r"<svg\b[^>]*>.*?</svg>", flows, re.DOTALL):
        match = re.search(r'id="sd-ev-([a-z]+)-t"', svg)
        if match:
            found[match.group(1)] = svg
    return found


def test_phase3_flows_present(html: str) -> None:
    svgs = _event_svgs(html)
    assert set(svgs) == set(PHASE3_FLOWS)
    for name, needles in PHASE3_FLOWS.items():
        svg = svgs[name]
        opening = svg[: svg.index(">") + 1]
        assert 'role="img"' in opening and "aria-labelledby" in opening, name
        assert "<title" in svg and "<desc" in svg, name
        for needle in needles:
            assert needle in svg, (name, needle)
    # The marker ids each figure references exist inside it (no cross-figure id reuse).
    for name, svg in svgs.items():
        assert f'id="ah-ev-{name}"' in svg and f"url(#ah-ev-{name})" in svg


def test_phase3_decision_cards_present(html: str) -> None:
    decisions = _section(html, "decisions")
    for heading in (
        "CDC with Debezium",
        "Debezium, off the Confluent line",
        "EVENT-04 deviation",
        "Avro, Schema Registry",
        "Topic per aggregate",
        "three flavours",
        "Temporal timers, not Celery ETA",
        "Celery on RabbitMQ 4.3",
        "sweeper retired",
    ):
        assert heading in decisions, heading
    # The cost accepted for CDC is stated, not only the benefit.
    for needle in ("Kafka Connect", "replication slot", "wal_level=logical"):
        assert needle in decisions, needle


def test_phase3_deviation_cards_present(html: str) -> None:
    decisions = _section(html, "decisions")
    for needle in ("EVENT-04", "quay.io/debezium/connect", "cp-kafka-connect:7.6.13", "same Confluent Platform line"):
        assert needle in decisions, needle
    # Both deviations carry the user's answer from plan 03-01.
    assert decisions.count("Accept all six (Recommended)") >= 2
    assert "REQUIREMENTS.md" in decisions


def test_qa_covers_phase3_themes(html: str) -> None:
    qa = _section(html, "qa").lower()
    for needle in (
        "polling publisher",  # why CDC
        "debezium",
        "celery eta",  # why Temporal reminders
        "at-least-once",
        "effect-level exactly-once",
        "idempotency key",  # the real-provider caveat
        "dedupe key",
        "phi",
        "outage",
        "rebuild",
        "cutover",
        "one connected trace",
        "event-04",
        "d-07",
        "not yet verified",
        "sustained",
        "burst",
        "contention",
    ):
        assert needle in qa, needle
    # The real-provider question is asked by name.
    assert "no idempotency key" in qa


def test_phase3_honesty_items_present(html: str) -> None:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    for needle in (
        "no loss",
        "at-least-once on the wire",
        "effect-level exactly-once",
        "5 duplicates of 11",
        "D-13",
        "go-live",
        "throw-away test events",
        "not yet measured",
        "accept latency crept up",
        "deferred",
        "provider.schedule_changed",
        # Plan 07-04: the old "published but not consumed" claim is retired (STALE_CLAIMS).
        "does not consume",
        "knowledge-index",
        "paused",
        "accepted for now",
        "ten D-07 event types",
        "long-lived",
        "nobody has looked at",
        "local copies were not built",
        "no authentication",
    ):
        assert needle in text, needle
    # The measured smoke numbers are quoted only as smoke; nothing says the NFRs were measured.
    assert "NFR-01..08" in text
    assert not re.search(r"NFR-01\.\.08 (?:are|were) (?:met|measured|verified)", text)
    assert not re.search(r"sustained[^.]{0,40}(?:passed|met)", text, re.IGNORECASE)


_EXACTLY_ONCE = re.compile(r"exactly[- ]once", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:not|never|no|cannot|neither|without)\b", re.IGNORECASE)


def _exactly_once_claims(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)
    sentences = re.split(r"(?<=[.!?:;])\s+", flat)
    return [
        s.strip()
        for s in sentences
        if _EXACTLY_ONCE.search(s) and "effect" not in s.lower() and not _NEGATION.search(s)
    ]


def test_dashboard_never_claims_wire_level_exactly_once(html: str) -> None:
    text = re.sub(r"<[^>]+>", " ", html)
    assert _exactly_once_claims(text) == []
    # The checker itself bites (same wording rules as tests/docs/test_phase3_docs.py).
    assert _exactly_once_claims("Events get exactly-once delivery on the topic.")
    assert not _exactly_once_claims("Delivery is at-least-once; the effect is exactly once through idempotent consumers.")


def test_event_names_the_dashboard_cites_exist_in_the_catalog(html: str) -> None:
    from libs.events.catalog import AGGREGATE_TOPICS, DLQ_TOPICS, EVENT_CATALOG

    text = re.sub(r"<[^>]+>", " ", html)
    topics = set(re.findall(r"smarthealth\.(?:dlq\.[a-z-]+|[a-z]+\.events)", text))
    assert topics, "no topic names found"
    known = set(AGGREGATE_TOPICS.values()) | set(DLQ_TOPICS.values())
    assert topics <= known, topics - known
    types = set(
        re.findall(
            r"\b(?:appointment|visit|patient|provider)\.(?:booked|cancelled|rescheduled|checked_in|completed|no_show|registered|deactivated|schedule_changed)\b",
            text,
        )
    )
    assert types, "no event types found"
    assert types <= set(EVENT_CATALOG), types - set(EVENT_CATALOG)
    # Every event type of the D-07 set is named somewhere on the page.
    assert set(EVENT_CATALOG) <= types, set(EVENT_CATALOG) - types


def test_qa_outage_answer_states_the_cap_and_the_recovery_tools(html: str) -> None:
    """Plan 03-26: the outage answer says what the code does (cap, TransientExhausted, three recovery routes)."""
    qa = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _section(html, "qa")))
    assert "TransientExhausted" in qa
    assert "10 attempts and 15 minutes" in qa
    for tool in ("visit reconciler", "analytics rebuild", "DLQ replay script"):
        assert tool in qa, tool
    assert "outage" in qa.lower()


def test_qa_outage_answer_states_what_was_and_was_not_tested(html: str) -> None:
    """The outage Q&A answer (gap review, D-14: one approved sentence) says what was and was
    not tested: the decode-time classification is unit-tested, no live outage was injected."""
    blocks = re.findall(r'<details class="qa">(.*?)</details>', html, re.DOTALL)
    (block,) = [b for b in blocks if "What happens when Kafka Connect, Schema Registry, RabbitMQ" in b]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", block)).replace("’", "'")
    text = text.replace("&rsquo;", "'")
    for needle in (
        "unit-tested against the real consumer path",
        "408, 429 and 5xx",
        "corrupt Avro",
        "no live registry outage was injected",
        "Kafka broker outage on its own was not exercised",
        "TransientExhausted",
        "not by a live long outage",
        "replication slot exceeds its WAL cap was not exercised",
        "cached write-path dependency",
    ):
        assert needle in text, needle
    assert "has no automated test" not in text


# --------------------------------------------------------------------------- Part B (plan 09-06, KDOC-02)

PB_DECISIONS = {
    "PB-1": "pgvector as the vector store",
    "PB-2": "Local embedding model",
    "PB-3": "Own retrieval code with a LangChain adapter",
    "PB-4": "Temporal over Celery for ingestion and sync",
    "PB-5": "Separate memory-capped embedder",
    "PB-6": "De-identification and the appointment interpretation",
    "PB-7": "Availability as templates",
    "PB-8": "SQL-level authorization",
    "PB-9": "Sync-plus-event freshness",
}

PB_CARDS_EXPECTED = tuple(PB_DECISIONS)


def _pb_card(decisions: str, pb_id: str) -> str:
    cards = [c for c in re.split(r'(?=<div class="card">)', decisions) if f"<h3>{pb_id} " in c or f"<h3>{pb_id}:" in c]
    assert len(cards) == 1, f"expected one card for {pb_id}, found {len(cards)}"
    return cards[0]


def test_part_b_decision_cards_present(html: str) -> None:
    decisions = _section(html, "decisions")
    for pb_id in PB_CARDS_EXPECTED:
        card = _pb_card(decisions, pb_id)
        h3 = re.search(r"<h3>(.*?)</h3>", card, re.DOTALL)
        assert h3 and PB_DECISIONS[pb_id] in h3.group(1), (pb_id, h3 and h3.group(1))
        for label in ("Alternatives", "Why this", "Tradeoff"):
            assert f'<span class="k">{label}</span>' in card, (pb_id, label)
        assert "knowledge-retrieval-decisions.md" in card, pb_id


DOCS = Path(__file__).resolve().parents[2] / "docs"
QA_PART_B_HEADING = "Part B questions (knowledge retrieval)"


def _plain(fragment: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).replace("&amp;", "&").replace("&rsquo;", "'").replace("&mdash;", "-").replace("&middot;", "·")


def _part_b_qa(html: str) -> str:
    qa = _section(html, "qa")
    assert QA_PART_B_HEADING in qa, "the Part B Q&A group heading is missing"
    return qa[qa.index(QA_PART_B_HEADING) :]


def test_part_b_cards_are_in_one_group_and_titles_are_canonical(html: str) -> None:
    decisions = _section(html, "decisions")
    titles = re.findall(r"<h3>(PB-\d)[ :]([^<]*)</h3>", decisions)
    assert [pb_id for pb_id, _ in titles] == list(PB_DECISIONS), titles
    for pb_id, title in titles:
        assert title.strip() == PB_DECISIONS[pb_id], (pb_id, title)
    assert decisions.index("Part B decisions (Week 4)") < decisions.index("<h3>PB-1 ")


def test_qa_covers_part_b_themes(html: str) -> None:
    qa = _section(html, "qa").lower()
    for needle in (
        "pgvector",
        "embedder",
        "clinic",
        "provider.schedule_changed",
        "re-embed",
        "roll back",
        "not met",
        "not shown",
        "unverified",
    ):
        assert needle in qa, needle
    blocks = re.findall(r'<details class="qa"[^>]*>', _part_b_qa(html))
    assert 5 <= len(blocks) <= 7, len(blocks)


def test_part_b_honesty_items_present(html: str) -> None:
    text = _plain(html)
    for needle in (
        "KNFR-02",
        "KNFR-04",
        "not met",
        "drills",
        "not shown",
        "Debezium",
        "unverified",
        "human_needed",
        "no tool re-activates",
        "D-15",
        "not run",
    ):
        assert needle in text, needle
    # Neither unmet requirement is ever called met (a met claim within 40 characters of its name).
    assert not re.search(r"KNFR-0[24][^.]{0,40}\bmet\b", text.replace("not met", "NOT-M"))
    assert not re.search(r"KNFR-0[24][^.]{0,60}met (?:its|the) target", text)
    # The retrieval verdicts that are met are named as such, and the phase gate is not claimed.
    assert re.search(r"KNFR-01 and KNFR-03[^.]{0,20}\bmet\b", text)
    assert not re.search(r"drills? (?:were|was) (?:run|shown)", text)


def test_part_b_links_resolve_and_cover_runbook_and_prd(html: str) -> None:
    hrefs = re.findall(r'href="([^"#]+\.md)(?:#[^"]*)?"', html)
    for target in ("knowledge-retrieval-decisions.md", "knowledge-runbook.md", "part-b-prd.md"):
        assert target in hrefs, target
        assert (DOCS / target).is_file(), target
    for href in set(hrefs):
        assert (DOCS / href).is_file(), href
    assert "knowledge-runbook.md" in _part_b_qa(html) and "part-b-prd.md" in _part_b_qa(html)


def test_part_b_numbers_come_from_the_record(html: str) -> None:
    """Every number on a Part B card and in a Part B Q&A answer occurs in the decision record or
    the NFR page (no figure from memory). Identifiers such as PB-1, OD-7-2, KNFR-02 and D-15 are
    not numbers."""
    source = (DOCS / "knowledge-retrieval-decisions.md").read_text(encoding="utf-8") + "\n" + (DOCS / "knowledge-nfr.md").read_text(encoding="utf-8")
    decisions = _section(html, "decisions")
    cards = [c for c in re.split(r'(?=<div class="card">)', decisions) if re.search(r"<h3>PB-\d ", c)]
    assert len(cards) == len(PB_DECISIONS)
    scope = _plain("\n".join(cards) + "\n" + _part_b_qa(html))
    scope = re.sub(r"\b(?:PB|OD|KNFR|KNW|ING|RET|FRESH|KOBS|KDOC|D|P|OD-\d)-?\d+(?:[-.]\d+)*(?:\.\.\d+)?\b", " ", scope)
    scope = re.sub(r"\b[a-z_]+\d+[a-z_\d]*\b|\bsha\d+\b|\bv\d+(?:\.\d+)?\b", " ", scope, flags=re.IGNORECASE)
    numbers = set(re.findall(r"(?<![\w.-])\d[\d,]*(?:\.\d+)?(?![\w-])", scope))
    missing = sorted(n for n in numbers if n not in source and n.replace(",", "") not in source)
    assert not missing, f"numbers not in the decision record or NFR page: {missing}"


def test_part_b_flows_present(html: str) -> None:
    flows = _section(html, "flows")
    svgs = {
        match.group(1): svg
        for svg in re.findall(r"<svg\b[^>]*>.*?</svg>", flows, re.DOTALL)
        if (match := re.search(r'id="sd-kb-(search|ingest|fresh)-t"', svg))
    }
    assert set(svgs) == {"search", "ingest", "fresh"}
    assert len(re.findall(r'id="sd-kb-[a-z]+-t"', flows)) == 3
    needles = {
        "search": ("gateway", "embedder", "knowledge_db", "same SQL statement", "403", "503", "citations"),
        "ingest": ("Temporal", "generation", "one transaction", "embedder", "content hash"),
        "fresh": ("smarthealth.provider.events", "knowledge-index", "processed_events", "dirty_sources", "drain", "full", "smarthealth.dlq.knowledge-index"),
    }
    for name, svg in svgs.items():
        opening = svg[: svg.index(">") + 1]
        assert 'role="img"' in opening and "aria-labelledby" in opening, name
        assert f"sd-kb-{name}-t" in opening and f"sd-kb-{name}-d" in opening, name
        assert "<title" in svg and "<desc" in svg, name
        assert f'id="ah-kb-{name}"' in svg and f"url(#ah-kb-{name})" in svg, name
        for needle in needles[name]:
            assert needle in svg, (name, needle)
        # Another figure's marker never appears inside this one.
        for other in set(svgs) - {name}:
            assert f"ah-kb-{other}" not in svg, (name, other)


def test_overview_and_architecture_mention_the_knowledge_service_and_embedder(html: str) -> None:
    for section_id in ("overview", "architecture"):
        text = _plain(_section(html, section_id)).lower()
        assert "knowledge service" in text and "embedder" in text, section_id
