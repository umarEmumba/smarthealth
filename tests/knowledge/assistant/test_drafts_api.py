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

from libs.auth.current_user import AuthenticatedUser
from libs.auth.roles import Role
from services.knowledge.assistant.comms import TEMPLATES, draft_retrieval_query
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.providers import FakeProvider
from services.knowledge.scope import Principal
from services.knowledge.search.service import SearchService
from tests.asgi_stream import parse_sse
from tests.knowledge.assistant.conftest import (
    RecordingTransport,
    StubSearchService,
    build_test_app,
    make_hit,
    make_user,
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
    from services.knowledge.assistant.comm_graph import build_draft_graph
    from services.knowledge.assistant.graph import GraphDeps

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
