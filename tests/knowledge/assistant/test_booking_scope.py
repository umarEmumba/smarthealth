"""Provider discovery through the real, SQL-scoped search store (Phase 11, 11-02; BOOK-01, T-11-06).

The Phase 6 seeded multi-clinic store (`seeded_search`) holds one public catalog provider chunk for
clinic A (`catalog_provider_a`, document id `CATALOG_ENTITY_ID`, section "provider"). The real search
service runs behind the real compiled graph; only Part A's slot route is a recording stand-in. This is
the proof that provider discovery and option attribution work through the real scope predicate and
not only through a stub:

* a patient at clinic A asking "show available appointments this week" reaches the clinic A provider
  (exactly one GET /api/slots for that id) and the option cites that provider chunk;
* a patient at clinic B asking the same never reaches it (no provider, zero requests);
* an admin without a clinic claim reaches it (the whole-matrix positive control).

Needs the dev Postgres like tests/knowledge/search (port 5433); no model, no network. The module
changes no stored row.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr

from libs.auth.roles import Role
from services.knowledge.assistant.booking import BOOKING_STEPS_TEXT
from services.knowledge.assistant.live_reads import LiveReader
from services.knowledge.assistant.providers import FakeProvider
from services.knowledge.scope import Principal
from tests.knowledge.assistant.conftest import RecordingTransport, build_test_graph, make_slot, run_graph, terminal_of, tokens_of
from tests.knowledge.search.conftest import CATALOG_ENTITY_ID, SeededSearch

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 15, 10, 30, tzinfo=UTC)
MESSAGE = "show available appointments this week"


def _reader(transport: RecordingTransport) -> LiveReader:
    return LiveReader(
        client=transport.client(),
        scheduling_url="http://scheduling:8000",
        analytics_url="http://analytics:8000",
        timeout_seconds=4.0,
        max_bytes=262144,
        token=SecretStr("tok-scope"),
    )


async def _ask(seeded: SeededSearch, role: Role, clinic: str | None) -> tuple[list[dict[str, Any]], RecordingTransport, FakeProvider]:
    recording = RecordingTransport(slots={CATALOG_ENTITY_ID: [make_slot(CATALOG_ENTITY_ID, NOW + timedelta(hours=23))]})
    provider = FakeProvider()
    items = await run_graph(
        build_test_graph(provider),
        message=MESSAGE,
        search_service=seeded.service,
        principal=Principal(role=role, clinic_id=clinic),
        reader=_reader(recording),
        now=NOW,
    )
    return items, recording, provider


def _provider_ids(recording: RecordingTransport) -> list[str]:
    return [request.url.params["provider_id"] for request in recording.requests]


async def test_a_patient_at_clinic_a_discovers_the_clinic_a_provider_and_the_option_cites_its_chunk(
    seeded_search: SeededSearch,
) -> None:
    items, recording, provider = await _ask(seeded_search, Role.PATIENT, str(seeded_search.clinic_a))

    terminal = terminal_of(items)
    assert terminal["event"] == "final"
    assert _provider_ids(recording) == [CATALOG_ENTITY_ID]
    assert [request.url.path for request in recording.requests] == ["/api/slots"]
    data = terminal["data"]
    assert data["kind"] == "booking" and data["reason"] is None
    (option,) = data["booking"]["options"]
    assert option["provider_id"] == CATALOG_ENTITY_ID
    (citation,) = [c for c in data["citations"] if c["n"] == option["citation"]]
    assert citation["document_id"] == CATALOG_ENTITY_ID
    assert citation["section"] == "provider"
    assert tokens_of(items)[-1] == BOOKING_STEPS_TEXT
    assert provider.calls == 0


async def test_a_patient_at_clinic_b_never_reaches_the_clinic_a_provider(seeded_search: SeededSearch) -> None:
    items, recording, provider = await _ask(seeded_search, Role.PATIENT, str(seeded_search.clinic_b))

    terminal = terminal_of(items)
    assert terminal["event"] == "final"
    assert terminal["data"]["reason"] == "no_provider"
    assert terminal["data"]["booking"]["options"] == []
    assert terminal["data"]["citations"] == []
    assert CATALOG_ENTITY_ID not in _provider_ids(recording)
    assert recording.requests == []
    assert provider.calls == 0


async def test_an_admin_without_a_clinic_claim_reaches_the_provider(seeded_search: SeededSearch) -> None:
    items, recording, _ = await _ask(seeded_search, Role.ADMIN, None)

    terminal = terminal_of(items)
    assert terminal["event"] == "final"
    assert _provider_ids(recording) == [CATALOG_ENTITY_ID]
    assert [o["provider_id"] for o in terminal["data"]["booking"]["options"]] == [CATALOG_ENTITY_ID]
