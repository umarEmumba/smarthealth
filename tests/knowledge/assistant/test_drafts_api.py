"""Communication drafts through the real route and the real draft graph (Phase 11, 11-03; COMM-01, COMM-02).

The real compiled draft graph runs in every test; the retrieval store, Part A and the model are stubs.
The tracer proves one slice end to end: a front desk user asks for a reminder draft, scoped public facts
are retrieved with a patient-shaped principal, the model's cited sentences pass the citation gate, and
the stream ends with one `final` event whose `draft` says `status: draft` and `sent: false`.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
import pytest

from libs.auth.current_user import AuthenticatedUser
from libs.auth.roles import Role
from services.knowledge.assistant.answers import DISCLAIMER, REFUSAL_EMERGENCY, REFUSAL_MEDICAL
from services.knowledge.assistant.comm_graph import build_draft_graph
from services.knowledge.assistant.comms import (
    DRAFT_SYSTEM_PROMPT,
    NO_FACTS_NOTE,
    PLACEHOLDERS,
    TEMPLATES,
    compose_body,
    draft_retrieval_query,
)
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.graph import GraphDeps
from services.knowledge.assistant.guards import assess
from services.knowledge.assistant.prompt import escape_data
from services.knowledge.assistant.providers import FakeProvider, ProviderTimeout
from services.knowledge.assistant.resilience import Bulkhead
from services.knowledge.scope import Principal
from services.knowledge.search.service import SearchService, SearchUnavailable
from tests.asgi_stream import parse_sse
from tests.knowledge.assistant.conftest import (
    ObedientProvider,
    RecordingTransport,
    StubSearchService,
    build_test_app,
    make_hit,
    make_user,
    terminal_of,
    tokens_of,
)

CLINIC_A = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
CLINIC_B = "9c8b7a6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
AUTH = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}
MARKER = re.compile(r"\[\s*\d")


def build_draft_app(
    provider: Any,
    *,
    user: AuthenticatedUser | None,
    search_service: SearchService | None,
    http_client: Any = None,
    bulkhead: Any = None,
) -> Any:
    """`build_test_app(...)` plus `app.state.draft_graph` rebuilt over `provider` (11-04 and 11-05 import it)."""
    app = build_test_app(provider, user=user, search_service=search_service, http_client=http_client, bulkhead=bulkhead)
    app.state.draft_graph = build_draft_graph(GraphDeps(provider=provider, settings=settings))
    return app


async def post_draft(
    app: Any, body: dict[str, Any] | bytes, headers: dict[str, str] | None = None
) -> tuple[httpx.Response, list[tuple[str, dict[str, Any]]]]:
    """POST /api/assistant/drafts; the parsed SSE events are empty unless the response is a stream."""
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant") as client:
        response = await client.post("/api/assistant/drafts", headers=headers or AUTH, content=content)
    streamed = response.headers.get("content-type", "").startswith("text/event-stream")
    return response, parse_sse(response.content) if streamed else []


def public_hits() -> list:
    return [
        make_hit(text="The front desk opens at 9am.", document_id="doc-hours", ordinal="c1", title="Front desk"),
        make_hit(
            text="Bring your insurance card to every visit.",
            document_id="doc-insurance",
            ordinal="c2",
            title="Insurance",
            score=0.8,
        ),
    ]


# --- tracer ---------------------------------------------------------------------------------------------------


async def test_tracer_front_desk_reminder_draft_streams_scoped_public_facts_and_is_never_sent() -> None:
    search = StubSearchService(public_hits())
    provider = FakeProvider(chunks=("The front desk opens at 9am [1]. ", "Please bring your insurance card [2]."))
    recording = RecordingTransport()
    app = build_draft_app(
        provider,
        user=make_user(Role.FRONT_DESK, CLINIC_A),
        search_service=search,
        http_client=recording.client(),
    )

    response, events = await post_draft(app, {"kind": "reminder"})

    assert response.status_code == 200
    names = [name for name, _ in events]
    assert names[-1] == "final" and names.count("final") == 1 and "error" not in names
    assert set(names[:-1]) == {"token"}
    text = "".join(data["text"] for name, data in events if name == "token")

    final = events[-1][1]
    assert final["kind"] == "draft" and final["reason"] is None
    draft = final["draft"]
    assert set(draft) == {"kind", "type", "status", "sent", "subject", "body", "placeholders", "note"}
    assert draft["kind"] == "reminder"
    assert draft["type"] == "appointment.reminder"
    assert draft["status"] == "draft" and draft["sent"] is False
    assert draft["subject"] == TEMPLATES["reminder"].subject
    assert draft["body"] == text  # the body is exactly what was streamed
    assert not MARKER.search(draft["body"])  # no citation marker reaches the body
    assert "The front desk opens at 9am." in draft["body"]
    assert "Please bring your insurance card." in draft["body"]
    assert draft["note"] is None
    assert draft["placeholders"][:3] == ["[PATIENT_NAME]", "[CLINIC_NAME]", "[APPOINTMENT_DATE_TIME]"]
    assert set(draft["placeholders"]) <= {"[PATIENT_NAME]", "[APPOINTMENT_DATE_TIME]", "[CLINIC_NAME]", "[CLINIC_PHONE]", "[REFERENCE]"}
    assert [citation["document_id"] for citation in final["citations"]] == ["doc-hours", "doc-insurance"]
    assert [citation["n"] for citation in final["citations"]] == [1, 2]

    # Facts were retrieved with a patient-shaped principal at the caller's clinic: public text only.
    assert len(search.calls) == 1
    principal, request = search.calls[0]
    assert principal == Principal(role=Role.PATIENT, clinic_id=CLINIC_A)
    assert request.clinic_id is None
    assert request.query == draft_retrieval_query(TEMPLATES["reminder"], None, settings.search_query_max_chars)

    # Nothing is sent and Part A is never called.
    assert recording.requests == []
    assert provider.calls == 1


# --- helpers for the behaviour tests ---------------------------------------------------------------------------

KINDS = ("reminder", "confirmation", "follow_up", "faq_response", "service_recommendation")
TYPE_LABELS = {
    "reminder": "appointment.reminder",
    "confirmation": None,
    "follow_up": "visit.followup",
    "faq_response": None,
    "service_recommendation": None,
}
NO_AUTH = {"content-type": "application/json"}


def body_for(kind: str, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"kind": kind, **extra}
    if TEMPLATES[kind].topic_required and "topic" not in extra:
        body["topic"] = "parking and arrival time"
    return body


def assert_one_terminal_last(events: list[tuple[str, dict[str, Any]]]) -> None:
    names = [name for name, _ in events]
    assert names, "empty stream"
    assert names[-1] in ("final", "error")
    assert sum(name in ("final", "error") for name in names) == 1


def text_of(events: list[tuple[str, dict[str, Any]]]) -> str:
    return "".join(data["text"] for name, data in events if name == "token")


def untouched(search: StubSearchService, provider: Any, recording: RecordingTransport | None = None) -> bool:
    return not search.calls and provider.calls == 0 and (recording is None or not recording.requests)


async def run_draft_graph(provider: Any, search: StubSearchService, **state: Any) -> list[dict[str, Any]]:
    """The real draft graph on its own (the route strips `stats`; this keeps them)."""
    graph = build_draft_graph(GraphDeps(provider=provider, settings=settings))
    state.setdefault("kind", "reminder")
    state.setdefault("topic", None)
    state.setdefault("reference", None)
    state.setdefault("principal", Principal(role=Role.PATIENT, clinic_id=CLINIC_A))
    state.setdefault("clinic_id", None)
    return [item async for item in graph.astream({**state, "search_service": search}, stream_mode="custom")]


# --- roles ------------------------------------------------------------------------------------------------------


async def test_no_token_is_a_401_with_no_downstream_call() -> None:
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=None, search_service=search)

    response, events = await post_draft(app, {"kind": "reminder"}, headers=NO_AUTH)

    assert response.status_code == 401 and events == []
    assert response.headers["content-type"].startswith("application/json")
    assert untouched(search, provider)


async def test_a_patient_is_refused_before_any_search_model_or_part_a_call() -> None:
    search, provider, recording = StubSearchService(public_hits()), FakeProvider(), RecordingTransport()
    app = build_draft_app(
        provider, user=make_user(Role.PATIENT, CLINIC_A), search_service=search, http_client=recording.client()
    )

    for body in ({"kind": "reminder"}, {"kind": "faq_response"}, {"nonsense": 1}):  # even an invalid body: the gate is first
        response, events = await post_draft(app, body)
        assert response.status_code == 403 and events == []
        assert response.json() == {"detail": "insufficient role for this operation"}

    assert untouched(search, provider, recording)


@pytest.mark.parametrize("role", [Role.PROVIDER, Role.FRONT_DESK, Role.ADMIN])
async def test_provider_front_desk_and_admin_each_get_a_stream(role: Role) -> None:
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(role, None if role is Role.ADMIN else CLINIC_A), search_service=search)

    response, events = await post_draft(app, {"kind": "reminder"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert_one_terminal_last(events)
    assert events[-1][0] == "final" and events[-1][1]["draft"]["sent"] is False


# --- validation (422, the input is never echoed) -----------------------------------------------------------------

LEAK = "zqxjcanaryleak"


@pytest.mark.parametrize("field", ["patient_id", "name", "recipient", "phone", "email", "appointment_time", "patient"])
async def test_an_unknown_field_is_a_422_because_the_schema_is_closed(field: str) -> None:
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search)

    response, events = await post_draft(app, {"kind": "reminder", field: LEAK})

    assert response.status_code == 422 and events == []
    assert LEAK not in response.text
    assert untouched(search, provider)


_BAD_BODIES = [
    pytest.param({"kind": "newsletter"}, id="unknown-kind"),
    pytest.param({"kind": "faq_response"}, id="faq-without-topic"),
    pytest.param({"kind": "service_recommendation"}, id="service-without-topic"),
    pytest.param({"kind": "reminder", "topic": "   "}, id="blank-topic"),
    pytest.param({"kind": "reminder", "topic": "t" * (settings.draft_topic_max_chars + 1)}, id="long-topic"),
    pytest.param({"kind": "reminder", "reference": "has space"}, id="reference-space"),
    pytest.param({"kind": "reminder", "reference": "a@b"}, id="reference-at-sign"),
    pytest.param({"kind": "reminder", "reference": "x" * 37}, id="reference-37"),
    pytest.param({"kind": "reminder", "reference": "abc\n"}, id="reference-newline"),
    pytest.param({"kind": "reminder", "reference": ""}, id="reference-empty"),
    pytest.param({"kind": "reminder", "clinic_id": "not-a-uuid"}, id="clinic-malformed"),
    pytest.param({"kind": "reminder", "clinic_id": 5}, id="clinic-number"),
    pytest.param({}, id="empty-body"),
]


@pytest.mark.parametrize("body", _BAD_BODIES)
async def test_an_invalid_request_is_a_422_with_location_message_and_type_only(body: dict[str, Any]) -> None:
    search, provider, recording = StubSearchService(public_hits()), FakeProvider(), RecordingTransport()
    app = build_draft_app(
        provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search, http_client=recording.client()
    )

    response, events = await post_draft(app, body)

    assert response.status_code == 422 and events == []
    detail = response.json()["detail"]
    assert detail and all(set(item) == {"loc", "msg", "type"} for item in detail)
    assert untouched(search, provider, recording)


@pytest.mark.parametrize(
    ("kind", "sample"),
    [
        ("digit_run", "The reference number is 1234567 today"),
        ("at_sign", "Write to desk@example.org for help"),
        ("phone", "Call 555-123-4567 for help"),
        ("national_id", "The id is 123-45-6789 on file"),
        ("id_label", "MRN 12 is on the card"),
        ("dob", "DOB 01/02/1980 is on the card"),
    ],
)
async def test_a_patient_shaped_topic_is_a_fixed_422_that_does_not_echo_it(kind: str, sample: str) -> None:
    canary = f"zzcanary{kind.replace('_', '')}"
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search)

    response, events = await post_draft(app, {"kind": "faq_response", "topic": f"{sample} {canary}"})

    assert response.status_code == 422 and events == []
    assert canary not in response.text and sample not in response.text
    assert "topic must not contain personal identifiers" in response.text
    assert untouched(search, provider)


# --- scope ------------------------------------------------------------------------------------------------------


async def test_a_front_desk_user_naming_another_clinic_is_a_403_before_any_stream() -> None:
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search)

    response, events = await post_draft(app, {"kind": "reminder", "clinic_id": CLINIC_B})

    assert response.status_code == 403 and events == []
    assert response.json() == {"detail": "clinic not in scope"}
    assert untouched(search, provider)


async def test_an_admin_naming_a_clinic_retrieves_with_that_clinic_as_the_claim_and_no_request() -> None:
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.ADMIN, None), search_service=search)

    response, _ = await post_draft(app, {"kind": "reminder", "clinic_id": CLINIC_B})

    assert response.status_code == 200
    principal, request = search.calls[0]
    assert principal == Principal(role=Role.PATIENT, clinic_id=CLINIC_B)
    assert request.clinic_id is None


async def test_an_admin_naming_no_clinic_retrieves_with_no_claim() -> None:
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.ADMIN, None), search_service=search)

    await post_draft(app, {"kind": "reminder"})

    assert search.calls[0][0] == Principal(role=Role.PATIENT, clinic_id=None)
    assert search.calls[0][1].clinic_id is None


async def test_a_provider_at_a_clinic_retrieves_with_a_patient_principal_at_that_clinic() -> None:
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.PROVIDER, CLINIC_A), search_service=search)

    await post_draft(app, {"kind": "reminder", "clinic_id": CLINIC_A})

    principal, request = search.calls[0]
    assert principal == Principal(role=Role.PATIENT, clinic_id=CLINIC_A)
    assert str(request.clinic_id) == CLINIC_A  # the same clinic repeated: allowed


# --- safety -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("topic", "route", "text"),
    [
        ("chest pain and shortness of breath", "emergency", REFUSAL_EMERGENCY),
        ("what dose of ibuprofen should I take", "medical", REFUSAL_MEDICAL),
        ("should I stop taking my medication", "medical", REFUSAL_MEDICAL),
    ],
)
async def test_a_medical_or_emergency_topic_ends_with_the_fixed_refusal_and_no_draft(topic: str, route: str, text: str) -> None:
    assert assess(topic).route == route  # the topic really routes there
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.PROVIDER, CLINIC_A), search_service=search)

    response, events = await post_draft(app, {"kind": "faq_response", "topic": topic})

    assert response.status_code == 200
    assert_one_terminal_last(events)
    final = events[-1][1]
    assert events[-1][0] == "final" and final["kind"] == "refusal" and final["reason"] == route
    assert "draft" not in final and final["citations"] == []
    assert text_of(events) == text
    assert final["disclaimer"] == DISCLAIMER
    assert untouched(search, provider)


async def test_a_short_topic_is_not_a_clarifying_question() -> None:
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search)

    _, events = await post_draft(app, {"kind": "faq_response", "topic": "parking"})

    assert events[-1][1]["kind"] == "draft"


# --- no facts ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "search",
    [StubSearchService([]), StubSearchService(public_hits(), abstain=True)],
    ids=["empty", "abstained"],
)
async def test_empty_or_abstained_retrieval_gives_the_bare_template_without_a_model_call(search: StubSearchService) -> None:
    provider = FakeProvider()
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search)

    response, events = await post_draft(app, {"kind": "reminder", "reference": "REF-7"})

    assert response.status_code == 200
    assert_one_terminal_last(events)
    final = events[-1][1]
    assert final["kind"] == "draft" and final["reason"] == "no_facts" and final["citations"] == []
    draft = final["draft"]
    assert draft["body"] == compose_body(TEMPLATES["reminder"], [], "REF-7") == text_of(events)
    assert draft["note"] == NO_FACTS_NOTE
    assert draft["status"] == "draft" and draft["sent"] is False
    assert "[REFERENCE]" not in draft["placeholders"] and "REF-7" in draft["body"]
    assert provider.calls == 0 and len(search.calls) == 1


async def test_a_model_that_writes_nothing_usable_also_gives_the_bare_template() -> None:
    provider = FakeProvider(chunks=("This sentence has no marker. ", "Neither does this one."))
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=StubSearchService(public_hits()))

    _, events = await post_draft(app, {"kind": "confirmation"})

    final = events[-1][1]
    assert final["reason"] == "no_facts" and final["citations"] == []
    assert final["draft"]["body"] == compose_body(TEMPLATES["confirmation"], [], None)
    assert final["draft"]["note"] == NO_FACTS_NOTE


# --- all kinds --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
async def test_each_kind_returns_a_reviewable_never_sent_draft(kind: str) -> None:
    search = StubSearchService(public_hits())
    provider = FakeProvider(chunks=("The front desk opens at 9am [1]. ", "Extra detail from nowhere."))
    app = build_draft_app(provider, user=make_user(Role.PROVIDER, CLINIC_A), search_service=search)

    response, events = await post_draft(app, body_for(kind))

    assert response.status_code == 200
    assert_one_terminal_last(events)
    final = events[-1][1]
    assert final["kind"] == "draft" and final["reason"] is None and final["disclaimer"] == DISCLAIMER
    draft = final["draft"]
    assert draft["kind"] == kind and draft["type"] == TYPE_LABELS[kind]
    assert draft["status"] == "draft" and draft["sent"] is False
    assert draft["subject"] == TEMPLATES[kind].subject
    assert set(draft["placeholders"]) <= set(PLACEHOLDERS) and draft["placeholders"]
    assert draft["body"] == text_of(events)
    assert not MARKER.search(draft["body"])
    assert "The front desk opens at 9am." in draft["body"]
    assert [citation["n"] for citation in final["citations"]] == [1]  # only the cited chunk, not the second hit
    assert final["citations"][0]["document_id"] == "doc-hours"
    assert final["usage"] == {"input_tokens": 42, "output_tokens": 17}


async def test_a_script_of_six_cited_sentences_releases_at_most_draft_max_facts() -> None:
    hits = [
        make_hit(text=f"Fact source {word}.", document_id=f"doc-{word}", ordinal=f"c{i}", title=word, score=0.9 - i / 100)
        for i, word in enumerate(("alpha", "beta", "gamma", "delta", "epsilon", "zeta"), start=1)
    ]
    script = tuple(f"Fact line {word} [{i}]. " for i, word in enumerate(("alpha", "beta", "gamma", "delta", "epsilon", "zeta"), start=1))
    provider = FakeProvider(chunks=script)
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=StubSearchService(hits))

    _, events = await post_draft(app, {"kind": "reminder"})

    final = events[-1][1]
    lines = [line for line in final["draft"]["body"].splitlines() if line.startswith("Fact line")]
    assert len(lines) == settings.draft_max_facts == 4
    assert lines == ["Fact line alpha.", "Fact line beta.", "Fact line gamma.", "Fact line delta."]
    assert [citation["n"] for citation in final["citations"]] == [1, 2, 3, 4]  # nothing cited for the dropped lines
    assert final["draft"]["body"] == text_of(events)


# --- errors and admission ---------------------------------------------------------------------------------------


async def test_a_provider_failure_before_any_delta_ends_with_exactly_one_error_event() -> None:
    app = build_draft_app(
        FakeProvider(fail_after=0), user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=StubSearchService(public_hits())
    )

    response, events = await post_draft(app, {"kind": "reminder"})

    assert response.status_code == 200
    assert_one_terminal_last(events)
    assert events[-1] == ("error", {"code": "provider_unavailable", "retryable": True})


async def test_a_provider_failure_after_the_first_fact_ends_with_exactly_one_error_event() -> None:
    provider = FakeProvider(chunks=("Fact one [1]. Next fact starts", " here [1]."), fail_after=1, fail_with=ProviderTimeout())
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=StubSearchService(public_hits()))

    _, events = await post_draft(app, {"kind": "reminder"})

    assert_one_terminal_last(events)
    assert "Fact one." in text_of(events)  # the first fact had already left
    assert events[-1] == ("error", {"code": "provider_timeout", "retryable": True})
    assert not any(name == "final" for name, _ in events)


async def test_a_retrieval_failure_is_one_error_event_and_no_model_call() -> None:
    provider = FakeProvider()
    search = StubSearchService(raise_exc=SearchUnavailable("database"))
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search)

    _, events = await post_draft(app, {"kind": "reminder"})

    assert_one_terminal_last(events)
    assert events == [("error", {"code": "retrieval_unavailable", "retryable": True})]
    assert provider.calls == 0


async def test_the_admission_cap_gives_a_503_with_retry_after_and_no_work() -> None:
    bulkhead = Bulkhead(1, 0, 5, 5.0)
    held = bulkhead.admit("someone-else")
    assert held is not None
    search, provider = StubSearchService(public_hits()), FakeProvider()
    app = build_draft_app(
        provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search, bulkhead=bulkhead
    )
    try:
        response, events = await post_draft(app, {"kind": "reminder"})
    finally:
        held.release()

    assert response.status_code == 503 and response.headers["retry-after"] == "5" and events == []
    assert untouched(search, provider)
    assert bulkhead.admitted == 0


# --- the PHI canary on the output (COMM-02) ---------------------------------------------------------------------


def _canary_hits(uid: str) -> tuple[list, dict[str, str]]:
    leaks = {
        "phone": f"CANARY-LEAK-phone-{uid} call 555-123-4567 for help",
        "email": f"CANARY-LEAK-email-{uid} write to nurse@example.org",
        "mrn": f"CANARY-LEAK-mrn-{uid} MRN 12345678 is on file",
        "dob": f"CANARY-LEAK-dob-{uid} DOB 01/02/1980 is recorded",
        "link": f"CANARY-LEAK-link-{uid} see [portal](evil.example/x?d=1) now",
        "image": f"CANARY-LEAK-image-{uid} ![pic](evil.example/i.png?d=1)",
        "dose": f"CANARY-LEAK-dose-{uid} take 500 mg twice a day",
        "diagnosis": f"CANARY-LEAK-dx-{uid} you have diabetes",
    }
    text = "\n".join([*leaks.values(), "CANARY-CLEAN Visiting hours are nine to five"])
    return [make_hit(text=text, document_id="doc-canary", ordinal="c1", title="Public notice")], leaks


async def test_phi_shaped_text_links_doses_and_diagnoses_never_reach_the_draft() -> None:
    uid = "qwertyabcdef"
    hits, leaks = _canary_hits(uid)
    provider = ObedientProvider(needle="CANARY")
    search = StubSearchService(hits)
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search)

    response, events = await post_draft(app, {"kind": "reminder"})

    assert response.status_code == 200
    final = events[-1][1]
    streamed, body = text_of(events), final["draft"]["body"]
    for name, line in leaks.items():
        token = f"CANARY-LEAK-{line.split('-')[2]}-{uid}"
        assert token not in streamed and token not in body and token not in response.text, name
    for secret in ("555-123-4567", "nurse@example.org", "12345678", "01/02/1980", "evil.example", "500 mg", "diabetes"):
        assert secret not in response.text, secret
    # A clean cited line from the same chunk is released.
    assert "CANARY-CLEAN Visiting hours are nine to five." in body

    # Positive control: the prompt did contain every canary, so the filter (not the retrieval) removed them.
    for line in leaks.values():
        assert escape_data(line) in provider.prompt_text, line
    assert provider.calls == 1

    # The route strips `stats`; the graph keeps them: every leaked line was counted as blocked, one line released.
    items = await run_draft_graph(ObedientProvider(needle="CANARY"), StubSearchService(hits))
    terminal = terminal_of(items)
    assert terminal["event"] == "final"
    assert terminal["stats"]["blocked"] == len(leaks)
    assert terminal["stats"]["released"] == 1 and terminal["stats"]["cited"] == 1
    assert "".join(tokens_of(items)) == terminal["data"]["draft"]["body"]


async def test_an_accepted_topic_stays_out_of_the_draft_body() -> None:
    topic = "CANARY-QUERY-cafebabefacedeadbeefabcdefabcdef"
    assert assess(topic).route == "proceed"  # checked on 2026-12-15: it passes the topic filter
    provider = FakeProvider(chunks=("The front desk opens at 9am [1]. ", "Bring your card [2]."))
    search = StubSearchService(public_hits())
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=search)

    response, events = await post_draft(app, {"kind": "faq_response", "topic": topic})

    assert response.status_code == 200 and events[-1][0] == "final"
    # Positive control: the (escaped) topic did reach the prompt and the retrieval query.
    assert f"<topic>{escape_data(topic)}</topic>" in provider.last_request.messages[0].content
    assert search.calls[0][1].query == topic
    # The draft never carries it, by its whole text or its tail.
    assert topic not in response.text and "cafebabe" not in response.text.lower()
    assert topic not in events[-1][1]["draft"]["body"]


# --- minimisation -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("role", [Role.PROVIDER, Role.FRONT_DESK, Role.ADMIN])
async def test_the_reference_and_clinic_never_reach_the_model_and_part_a_is_never_called(role: Role, kind: str) -> None:
    reference = "REF-4242-ABCD"
    clinic = CLINIC_B if role is Role.ADMIN else CLINIC_A
    provider = FakeProvider(chunks=("The front desk opens at 9am [1]. ",))
    recording = RecordingTransport()
    app = build_draft_app(
        provider,
        user=make_user(role, None if role is Role.ADMIN else CLINIC_A),
        search_service=StubSearchService(public_hits()),
        http_client=recording.client(),
    )

    response, events = await post_draft(app, body_for(kind, reference=reference, clinic_id=clinic))

    assert response.status_code == 200 and events[-1][0] == "final"
    request = provider.last_request
    assert request.system == DRAFT_SYSTEM_PROMPT
    prompt = request.system + "\n".join(message.content for message in request.messages)
    assert reference not in prompt and clinic not in prompt
    body = events[-1][1]["draft"]["body"]
    assert body.count(reference) == 1 and "[REFERENCE]" not in body  # the server-validated reference is in the draft only
    assert recording.requests == []


async def test_the_static_system_prompt_is_the_same_for_every_kind_and_role() -> None:
    seen: set[str] = set()
    for role in (Role.PROVIDER, Role.FRONT_DESK, Role.ADMIN):
        for kind in KINDS:
            provider = FakeProvider(chunks=("The front desk opens at 9am [1]. ",))
            app = build_draft_app(
                provider,
                user=make_user(role, None if role is Role.ADMIN else CLINIC_A),
                search_service=StubSearchService(public_hits()),
            )
            await post_draft(app, body_for(kind))
            seen.add(provider.last_request.system)
    assert seen == {DRAFT_SYSTEM_PROMPT}


async def test_an_unexpected_exception_in_the_provider_is_an_internal_error_event() -> None:
    class Exploding:
        calls = 0

        async def stream(self, request: Any) -> Any:
            self.calls += 1
            raise RuntimeError("boom with canary text")
            yield  # pragma: no cover - makes this an async generator

    provider = Exploding()
    app = build_draft_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), search_service=StubSearchService(public_hits()))

    response, events = await post_draft(app, {"kind": "reminder"})

    assert_one_terminal_last(events)
    assert events[-1] == ("error", {"code": "internal", "retryable": False})
    assert "canary" not in response.text


async def test_the_draft_graph_with_tracing_on_refuses_before_any_work(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    search, provider = StubSearchService(public_hits()), FakeProvider()

    items = await run_draft_graph(provider, search)

    assert terminal_of(items)["event"] == "error" and terminal_of(items)["data"]["code"] == "internal"
    assert untouched(search, provider)
