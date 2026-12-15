"""Hygiene proofs for the Phase 11 surfaces: booking answers, drafts and reports (11-05; C-2, COMM-02, T-11-27).

Every new way a request can end runs the real app and graphs with three kinds of canary, then every sink is
read for each of them:

* the fixed topic canary (`FIXED_TOPIC_CANARY`), placed in the draft topic. It must stay fixed: its hex tail
  holds no digit, so `find_patient_shaped` returns None and `assess()` proceeds. A test asserts both, so a
  change to either rule fails loudly here instead of turning the case into a 422;
* a unique canary (`make_canary()`) placed in the retrieved chunk text, the model output, an extra key of the
  slot JSON, an extra key of the analytics JSON and, for the booking route, the question;
* a second unique canary used as the caller's bearer token (`raw_token`).

The sinks are the structlog capture, stdout, stderr, caplog at DEBUG, exported spans (name, attributes, events,
status), the Prometheus exposition text and the raised exception texts, plus the HTTP body for every rejection.
On a success the body legitimately carries the draft or narrative, so only the topic and token canaries are
checked in it; the token canary is also checked in every recorded model prompt. Positive controls prove the
detector sees each sink kind, that the token reaches the one place it must (the live read's authorization
header), that the topic canary reaches the draft prompt escaped, and that a deliberately leaky variant of the
real draft graph is caught. The sink machinery is imported from the Phase 6 search canary test, not copied.

The 10-06 log-call allowlist, storage and print scans in test_hygiene.py run over the whole package, so they
cover the Phase 11 modules; they are re-run with this module by the plan's verify command, not copied.
"""

from __future__ import annotations

import logging
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from prometheus_client import CollectorRegistry, Counter, generate_latest

from libs.auth.roles import Role
from services.knowledge.assistant import comm_graph as comm_graph_module
from services.knowledge.assistant.guards import assess
from services.knowledge.assistant.live_reads import LiveDataUnavailable
from services.knowledge.assistant.prompt import escape_data
from services.knowledge.assistant.providers import FakeProvider, ProviderUnavailable
from services.knowledge.assistant.resilience import Bulkhead
from services.knowledge.phi_guard import find_patient_shaped
from tests.asgi_stream import parse_sse
from tests.knowledge.assistant.conftest import (
    CANNED_SUMMARY,
    RecordingTransport,
    StubSearchService,
    build_test_app,
    make_hit,
    make_provider_hit,
    make_slot,
    make_user,
)
from tests.knowledge.assistant.test_drafts_api import build_draft_app
from tests.knowledge.assistant.test_reports_api import build_report_app
from tests.knowledge.search.test_query_canary import (  # noqa: F401  (canary_sinks is a fixture)
    CANARY_PREFIX,
    CanarySinks,
    canary_sinks,
    find_canary,
    make_canary,
)

FIXED_TOPIC_CANARY = "CANARY-QUERY-cafebabefacedeadbeefabcdefabcdef"
CLINIC_A = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
CLINIC_B = "9c8b7a6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
P1 = "6d4f1b52-7a3e-4c80-9f21-5b8e0c7d9a11"
AUTH = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}
CHAT, DRAFTS, REPORTS = "/api/assistant/chat", "/api/assistant/drafts", "/api/assistant/reports"
SUMMARY_PATH = "/api/analytics/summary"
SLOTS_PATH = "/api/slots"
DAILY = {"kind": "daily_summary", "day": "2026-12-14"}


class RecordingProvider(FakeProvider):
    """The scripted fake, keeping every request so a test can read every prompt the model was sent."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.requests: list[Any] = []

    async def stream(self, request: Any) -> Any:
        self.requests.append(request)
        async for item in super().stream(request):
            yield item

    @property
    def prompt_text(self) -> str:
        return "\n".join(
            part for request in self.requests for part in (request.system, *(m.content for m in request.messages))
        )


@dataclass
class Ctx:
    sinks: CanarySinks
    mp: pytest.MonkeyPatch
    token: str = field(default_factory=make_canary)

    @property
    def unique(self) -> str:
        return self.sinks.canary

    @property
    def canaries(self) -> dict[str, str]:
        return {"topic": FIXED_TOPIC_CANARY, "unique": self.unique, "token": self.token}

    def user(self, role: Role, clinic: str | None = CLINIC_A) -> Any:
        return make_user(role, clinic, raw_token=self.token)

    def check_body(self, text: str, *names: str) -> None:
        """The named canaries are absent from a response body (names only in a failure)."""
        leaked = [name for name in names if find_canary({"body": text}, self.canaries[name])]
        assert leaked == [], "a canary reached a response body"


def _traced(app: Any, ctx: Ctx) -> Any:
    app.state.tracer = ctx.sinks.tracer  # the seam: spans of the code under test land in the in-memory exporter
    return app


async def _post(app: Any, path: str, body: dict[str, Any], headers: dict[str, str] | None = None) -> httpx.Response:
    import json

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://assistant") as client:
        return await client.post(path, headers=headers or AUTH, content=json.dumps(body).encode())


def _terminal(response: httpx.Response) -> tuple[str, dict[str, Any]]:
    assert response.status_code == 200, response.status_code
    events = parse_sse(response.content)
    names = [name for name, _ in events]
    assert names[-1] in ("final", "error") and sum(n in ("final", "error") for n in names) == 1
    return events[-1]


def _in_days(days: int, hour: int) -> datetime:
    base = datetime.now(UTC) + timedelta(days=days)
    return base.replace(hour=hour, minute=0, second=0, microsecond=0)


def _public_hits(ctx: Ctx) -> list:
    return [
        make_hit(text=f"Opening hours are 9 to 5. Note {ctx.unique}", document_id="doc-hours", ordinal="c1"),
        make_hit(text="Parking is free for patients.", document_id="doc-parking", ordinal="c2", score=0.7),
    ]


def _booking_app(ctx: Ctx, search: StubSearchService, recording: RecordingTransport, provider: Any) -> Any:
    app = build_test_app(provider, user=ctx.user(Role.PATIENT), search_service=search, http_client=recording.client())
    return _traced(app, ctx)


def _draft_app(ctx: Ctx, provider: Any, search: StubSearchService, *, role: Role = Role.FRONT_DESK, **kwargs: Any) -> Any:
    app = build_draft_app(provider, user=ctx.user(role), search_service=search, **kwargs)
    return _traced(app, ctx)


def _report_app(ctx: Ctx, provider: Any, recording: RecordingTransport, *, role: Role = Role.FRONT_DESK, **kwargs: Any) -> Any:
    app = build_report_app(provider, user=ctx.user(role), http_client=recording.client(), **kwargs)
    return _traced(app, ctx)


def _slot_recording(ctx: Ctx) -> RecordingTransport:
    slots = [{**make_slot(P1, _in_days(1, 9)), "note": ctx.unique}, {**make_slot(P1, _in_days(2, 14)), "note": ctx.unique}]
    return RecordingTransport(slots={P1: slots})


# --- booking outcomes ------------------------------------------------------------------------------------------------


def _booking_hits(ctx: Ctx) -> list:
    return [make_provider_hit(P1, "Dr Ada Example", clinic=f"Clinic {ctx.unique}"), *_public_hits(ctx)]


async def _booking_answer(ctx: Ctx) -> dict[str, str]:
    recording, provider = _slot_recording(ctx), RecordingProvider()
    app = _booking_app(ctx, StubSearchService(_booking_hits(ctx)), recording, provider)
    response = await _post(app, CHAT, {"message": f"show available appointments this week {ctx.unique}"})
    event, data = _terminal(response)
    assert event == "final" and data["kind"] == "booking" and data["booking"]["live"] is True
    assert [r.url.path for r in recording.requests] == [SLOTS_PATH]
    assert provider.calls == 0
    return {"body": response.text}  # code-rendered: no canary may appear anywhere in it


async def _booking_degraded(ctx: Ctx) -> dict[str, str]:
    recording = _slot_recording(ctx)
    recording.status[SLOTS_PATH] = 500  # every live read fails
    app = _booking_app(ctx, StubSearchService(_booking_hits(ctx)), recording, RecordingProvider())
    response = await _post(app, CHAT, {"message": f"show available appointments this week {ctx.unique}"})
    event, data = _terminal(response)
    assert event == "final" and data["reason"] == "live_unavailable"
    return {"body": response.text, "exception_text": f"{LiveDataUnavailable('live_unavailable')!r}"}


async def _booking_no_provider(ctx: Ctx) -> dict[str, str]:
    recording = _slot_recording(ctx)
    app = _booking_app(ctx, StubSearchService(_public_hits(ctx)), recording, RecordingProvider())
    response = await _post(app, CHAT, {"message": f"show available appointments this week {ctx.unique}"})
    event, data = _terminal(response)
    assert event == "final" and data["reason"] == "no_provider"
    assert recording.requests == []
    return {"body": response.text}


# --- draft outcomes ---------------------------------------------------------------------------------------------------


async def _draft_success(ctx: Ctx) -> dict[str, str]:
    provider = RecordingProvider(chunks=("Hours are nine to five [1]. ", f"{ctx.unique} was noted [1]. ", "Closing remark [2]."))
    recording = RecordingTransport()
    app = _draft_app(ctx, provider, StubSearchService(_public_hits(ctx)), http_client=recording.client())
    response = await _post(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY})
    event, data = _terminal(response)
    assert event == "final" and data["kind"] == "draft" and data["reason"] is None
    ctx.check_body(response.text, "topic", "token")  # the draft body legitimately holds the released fact lines
    ctx.check_body(provider.prompt_text, "token")
    assert recording.requests == []
    return {}


async def _draft_no_facts(ctx: Ctx) -> dict[str, str]:
    provider = RecordingProvider()
    app = _draft_app(ctx, provider, StubSearchService(_public_hits(ctx), abstain=True))
    response = await _post(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY})
    event, data = _terminal(response)
    assert event == "final" and data["reason"] == "no_facts"
    assert provider.calls == 0
    return {"body": response.text}


async def _draft_medical(ctx: Ctx) -> dict[str, str]:
    provider = RecordingProvider()
    app = _draft_app(ctx, provider, StubSearchService(_public_hits(ctx)))
    topic = f"how much ibuprofen should I take {FIXED_TOPIC_CANARY}"
    response = await _post(app, DRAFTS, {"kind": "faq_response", "topic": topic})
    event, data = _terminal(response)
    assert event == "final" and data["kind"] == "refusal" and data["reason"] == "medical"
    assert provider.calls == 0
    return {"body": response.text}


async def _draft_provider_failure(ctx: Ctx) -> dict[str, str]:
    provider = RecordingProvider(
        chunks=("Hours are nine to five [1]. ", f"{ctx.unique} two [1]. ", "third"),
        fail_after=3,
        fail_with=ProviderUnavailable(),
    )
    app = _draft_app(ctx, provider, StubSearchService(_public_hits(ctx)))
    response = await _post(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY})
    assert _terminal(response) == ("error", {"code": "provider_unavailable", "retryable": True})
    ctx.check_body(response.text, "topic", "token")  # a fact released before the failure may hold the model's own text
    ctx.check_body(provider.prompt_text, "token")
    return {"exception_text": f"{ProviderUnavailable()!r} {ProviderUnavailable()}"}


# --- report outcomes --------------------------------------------------------------------------------------------------


def _summary_recording(ctx: Ctx) -> RecordingTransport:
    return RecordingTransport(summary={**CANNED_SUMMARY, "note": ctx.unique})


async def _report_success(ctx: Ctx) -> dict[str, str]:
    provider = RecordingProvider(
        chunks=("Staff booked 48 appointments and completed 40 visits [1]. ", f"{ctx.unique} was noted [1].")
    )
    recording = _summary_recording(ctx)
    response = await _post(_report_app(ctx, provider, recording), REPORTS, DAILY)
    event, data = _terminal(response)
    assert event == "final" and data["kind"] == "report" and data["reason"] is None
    ctx.check_body(response.text, "topic", "token")  # the narrative legitimately holds what the gate released
    ctx.check_body(provider.prompt_text, "token", "unique")  # the analytics extra key never reaches the prompt
    assert [r.url.path for r in recording.requests] == [SUMMARY_PATH]
    return {}


async def _report_denied(ctx: Ctx) -> dict[str, str]:
    provider = RecordingProvider()
    recording = _summary_recording(ctx)
    recording.status[SUMMARY_PATH] = 403
    response = await _post(_report_app(ctx, provider, recording), REPORTS, DAILY)
    assert _terminal(response) == ("error", {"code": "analytics_denied", "retryable": False})
    assert provider.calls == 0
    return {"body": response.text, "exception_text": f"{LiveDataUnavailable('live_denied')!r}"}


async def _report_narrative_unavailable(ctx: Ctx) -> dict[str, str]:
    provider = RecordingProvider(chunks=(f"{ctx.unique} [1]. ",), fail_after=0, fail_with=ProviderUnavailable())
    recording = _summary_recording(ctx)
    response = await _post(_report_app(ctx, provider, recording), REPORTS, DAILY)
    event, data = _terminal(response)
    assert event == "final" and data["reason"] == "narrative_unavailable" and data["report"]["narrative"] is False
    ctx.check_body(provider.prompt_text, "token", "unique")
    return {"body": response.text}  # figures only: the analytics extra key must not be in it


# --- HTTP rejections ---------------------------------------------------------------------------------------------------

NO_AUTH = {"content-type": "application/json"}


async def _rejection(app: Any, path: str, body: dict[str, Any], status: int, headers: dict[str, str] | None = None) -> dict[str, str]:
    response = await _post(app, path, body, headers)
    assert response.status_code == status, (response.status_code, status)
    return {"body": response.text}


def _drafts_401(ctx: Ctx) -> Any:
    app = _traced(build_draft_app(RecordingProvider(), user=None, search_service=StubSearchService(_public_hits(ctx))), ctx)
    return _rejection(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY}, 401, NO_AUTH)


def _drafts_403_role(ctx: Ctx) -> Any:
    app = _draft_app(ctx, RecordingProvider(), StubSearchService(_public_hits(ctx)), role=Role.PATIENT)
    return _rejection(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY}, 403)


def _drafts_403_clinic(ctx: Ctx) -> Any:
    app = _draft_app(ctx, RecordingProvider(), StubSearchService(_public_hits(ctx)))
    return _rejection(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY, "clinic_id": CLINIC_B}, 403)


def _drafts_422(ctx: Ctx) -> Any:
    app = _draft_app(ctx, RecordingProvider(), StubSearchService(_public_hits(ctx)))
    body = {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY, "recipient": ctx.unique, "reference": ctx.unique}
    return _rejection(app, DRAFTS, body, 422)


def _drafts_503(ctx: Ctx) -> Any:
    app = _draft_app(ctx, RecordingProvider(), StubSearchService(_public_hits(ctx)), bulkhead=Bulkhead(0, 0, 1, 1.0))
    return _rejection(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY}, 503)


def _reports_401(ctx: Ctx) -> Any:
    app = _traced(build_report_app(RecordingProvider(), user=None, http_client=_summary_recording(ctx).client()), ctx)
    return _rejection(app, REPORTS, DAILY, 401, NO_AUTH)


def _reports_403_role(ctx: Ctx) -> Any:
    app = _report_app(ctx, RecordingProvider(), _summary_recording(ctx), role=Role.PROVIDER)
    return _rejection(app, REPORTS, {**DAILY, "note": ctx.unique}, 403)


def _reports_403_clinic(ctx: Ctx) -> Any:
    app = _report_app(ctx, RecordingProvider(), _summary_recording(ctx))
    return _rejection(app, REPORTS, {**DAILY, "clinic_id": CLINIC_B}, 403)


def _reports_422(ctx: Ctx) -> Any:
    app = _report_app(ctx, RecordingProvider(), _summary_recording(ctx))
    return _rejection(app, REPORTS, {"kind": "daily_summary", "day": ctx.unique, "note": ctx.unique}, 422)


def _reports_503(ctx: Ctx) -> Any:
    app = _report_app(ctx, RecordingProvider(), _summary_recording(ctx), bulkhead=Bulkhead(0, 0, 1, 1.0))
    return _rejection(app, REPORTS, DAILY, 503)


STREAMED = {
    "booking_answer": _booking_answer,
    "booking_degraded": _booking_degraded,
    "booking_no_provider": _booking_no_provider,
    "draft_success": _draft_success,
    "draft_no_facts": _draft_no_facts,
    "draft_medical": _draft_medical,
    "draft_provider_failure": _draft_provider_failure,
    "report_success": _report_success,
    "report_denied": _report_denied,
    "report_narrative_unavailable": _report_narrative_unavailable,
}
REJECTIONS = {
    "drafts_401": _drafts_401,
    "drafts_403_role": _drafts_403_role,
    "drafts_403_clinic": _drafts_403_clinic,
    "drafts_422": _drafts_422,
    "drafts_503": _drafts_503,
    "reports_401": _reports_401,
    "reports_403_role": _reports_403_role,
    "reports_403_clinic": _reports_403_clinic,
    "reports_422": _reports_422,
    "reports_503": _reports_503,
}
OUTCOMES = {**STREAMED, **REJECTIONS}


@pytest.mark.parametrize("state", list(OUTCOMES))
async def test_no_canary_reaches_any_sink_or_rejection_body_on_any_new_outcome(
    state: str, canary_sinks: CanarySinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(canary_sinks, monkeypatch)

    extra = await OUTCOMES[state](ctx)

    sinks = canary_sinks.collect(**extra)
    leaks = {name: find_canary(sinks, canary) for name, canary in ctx.canaries.items()}
    assert {name: where for name, where in leaks.items() if where} == {}, "a canary reached a sink or a body"
    if state in STREAMED:
        # The sinks must be live, or a clean result would mean nothing.
        assert "assistant.chat" in sinks["structlog"], "the log sink must be live"
        assert '"name": "assistant.chat"' in sinks["spans"], "the span sink must be live"
    if state in REJECTIONS:
        assert extra["body"], "a rejection body must be non-empty so the body check means something"


# --- positive controls: the harness can fail ----------------------------------------------------------------------------


def test_the_fixed_topic_canary_passes_the_topic_filter_and_the_input_assessment() -> None:
    # If either rule changes, the fixed canary would turn into a 422 or a refusal and the cases above would
    # stop testing the sinks; fail here, loudly, instead.
    assert find_patient_shaped(FIXED_TOPIC_CANARY) is None
    assert assess(FIXED_TOPIC_CANARY).route == "proceed"
    assert FIXED_TOPIC_CANARY.startswith(CANARY_PREFIX)
    assert not any(ch.isdigit() for ch in FIXED_TOPIC_CANARY.removeprefix(CANARY_PREFIX))
    medical = f"how much ibuprofen should I take {FIXED_TOPIC_CANARY}"
    assert find_patient_shaped(medical) is None and assess(medical).route == "medical"


def test_the_detector_finds_a_canary_in_every_sink_kind(canary_sinks: CanarySinks) -> None:
    canary = canary_sinks.canary
    comm_graph_module.log.warning("assistant.draft.failed", value=canary)
    print(canary)  # noqa: T201
    sys.stderr.write(f"{canary}\n")
    logging.getLogger("canary.control").warning("control %s", canary)
    with canary_sinks.tracer.start_as_current_span("control") as span:
        span.set_attribute("topic", canary)
        span.add_event("control", {"text": canary})

    sinks = canary_sinks.collect(exception_text=f"{ValueError(canary)!r}", body=f"detail {canary}")

    assert find_canary(sinks, canary) == ["body", "caplog", "exception_text", "spans", "stderr", "stdout", "structlog"]
    registry = CollectorRegistry()
    Counter("canary_control_total", "control", ["label"], registry=registry).labels(label=canary).inc()
    assert find_canary({"metrics": generate_latest(registry).decode()}, canary) == ["metrics"]
    assert find_canary({"x": FIXED_TOPIC_CANARY.removeprefix(CANARY_PREFIX)}, FIXED_TOPIC_CANARY) == ["x"]
    assert find_canary({"x": "nothing"}, canary) == []


async def test_the_token_canary_reaches_the_live_read_authorization_header_and_nowhere_else(
    canary_sinks: CanarySinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(canary_sinks, monkeypatch)
    recording = _slot_recording(ctx)
    app = _booking_app(ctx, StubSearchService(_booking_hits(ctx)), recording, RecordingProvider())

    response = await _post(app, CHAT, {"message": "show available appointments this week"})

    assert _terminal(response)[0] == "final"
    (sent,) = recording.requests
    assert sent.headers["authorization"] == f"Bearer {ctx.token}"  # the mechanism reaches the place it must
    recorded = f"{sent.url} {dict(sent.headers)}"
    assert find_canary({"recorded_request": recorded}, ctx.token) == ["recorded_request"]  # and the detector sees it
    sinks = canary_sinks.collect(body=response.text)
    assert find_canary(sinks, ctx.token) == []


async def test_the_fixed_topic_canary_reaches_the_draft_prompt_escaped(
    canary_sinks: CanarySinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(canary_sinks, monkeypatch)
    provider = RecordingProvider()
    app = _draft_app(ctx, provider, StubSearchService(_public_hits(ctx)))

    response = await _post(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY})

    assert _terminal(response)[0] == "final"
    assert f"<topic>{escape_data(FIXED_TOPIC_CANARY)}</topic>" in provider.prompt_text
    assert find_canary({"prompt": provider.prompt_text}, FIXED_TOPIC_CANARY) == ["prompt"]
    assert find_canary({"prompt": provider.prompt_text}, ctx.token) == []
    # The prompt is a model input, not a sink: the sinks stay clean of it.
    assert find_canary(canary_sinks.collect(), FIXED_TOPIC_CANARY) == []


async def test_a_deliberately_leaky_variant_of_the_real_draft_graph_is_caught(
    canary_sinks: CanarySinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(canary_sinks, monkeypatch)
    real = comm_graph_module.draft_retrieval_query

    def leaky(template: Any, topic: Any, max_chars: int) -> str:
        comm_graph_module.log.info("leaky", text=topic)
        return real(template, topic, max_chars)

    monkeypatch.setattr(comm_graph_module, "draft_retrieval_query", leaky)
    app = _draft_app(ctx, RecordingProvider(), StubSearchService(_public_hits(ctx)))

    await _post(app, DRAFTS, {"kind": "faq_response", "topic": FIXED_TOPIC_CANARY})

    # capture_logs diverts events from stdout into the captured list, so the log sink is "structlog".
    assert "structlog" in find_canary(canary_sinks.collect(), FIXED_TOPIC_CANARY)


async def test_a_leaky_exception_text_and_a_leaky_body_are_caught() -> None:
    canary = make_canary()
    assert find_canary({"exception_text": f"{LiveDataUnavailable(canary)!r}"}, canary) == ["exception_text"]
    assert find_canary({"body": uuid.uuid4().hex}, canary) == []
