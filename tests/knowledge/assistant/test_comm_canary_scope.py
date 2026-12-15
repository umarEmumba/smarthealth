"""Draft audience canary through the real search store (Phase 11, 11-05; COMM-02, OD-11-7, OD-11-4, T-11-29).

The seeded Phase 6 store (both clinics, every audience) is rewritten by the Phase 10 helper `_plant`, so the
clinic A public chunk carries the injection canary and unique canaries sit in the clinic B public, clinic B
staff, clinic A admin, network admin and clinic A staff chunks; this module adds one more in the network-wide
public chunk. The real search service runs behind the real draft graph and route with an `ObedientProvider`
that replays every line holding a canary. What is not in the prompt cannot be in the draft, so the assertions
are on the recorded prompt and on the streamed draft body.

Positive controls: the same front desk user's CHAT prompt does hold the clinic A staff canary (so the staff row
is reachable for that user and its absence from the draft is the audience rule, not retrieval); the public
canary of the user's own clinic is present in every draft prompt.

Needs the dev Postgres like tests/knowledge/search; no model, no network. When the database is down this
module is recorded UNVERIFIED by the plan, never as passed.
"""

from __future__ import annotations

import pytest
from sqlalchemy import update

from libs.auth.roles import Role
from services.knowledge.assistant.comms import DRAFT_SYSTEM_PROMPT
from services.knowledge.repository.models import Chunk
from tests.knowledge.assistant.conftest import ObedientProvider, make_user
from tests.knowledge.assistant.test_canary_scope import Canaries, _ask, _leaks, _plant, _query
from tests.knowledge.assistant.test_drafts_api import build_draft_app, post_draft
from tests.knowledge.search.conftest import SeededSearch
from tests.knowledge.search.test_query_canary import find_canary, make_canary

pytestmark = pytest.mark.integration


async def _plant_network_public(seeded: SeededSearch) -> str:
    canary = make_canary()
    row = seeded.rows["public_network"]
    async with seeded.db.session_factory() as session:
        async with session.begin():
            await session.execute(
                update(Chunk)
                .where(Chunk.document_id == row.document_id, Chunk.ordinal == row.ordinal)
                .values(text=f"Network public overview note {canary}")  # the stored embedding is kept
            )
    return canary


async def _draft(
    seeded: SeededSearch, provider: ObedientProvider, user, topic: str, **extra: str
) -> tuple[str, str]:
    """Returns (the prompt the provider received, the draft body the client was given)."""
    app = build_draft_app(provider, user=user, search_service=seeded.service)
    response, events = await post_draft(app, {"kind": "faq_response", "topic": topic, **extra})
    assert response.status_code == 200, response.text
    assert events[-1][0] == "final", events[-1]
    final = events[-1][1]
    assert final["kind"] == "draft", final["kind"]
    assert provider.calls >= 1
    assert all(request.system == DRAFT_SYSTEM_PROMPT for request in provider.requests)
    return provider.prompt_text, final["draft"]["body"]


def _staff_and_admin(canaries: Canaries) -> list[str]:
    return [canaries.a_staff, canaries.a_admin, canaries.net_admin, canaries.b_staff]


async def test_a_front_desk_draft_holds_the_clinics_public_canary_and_none_of_staff_admin_or_foreign(
    seeded_search: SeededSearch,
) -> None:
    canaries = await _plant(seeded_search)
    user = make_user(Role.FRONT_DESK, str(seeded_search.clinic_a))
    query = _query(seeded_search, "public_a")

    prompt, body = await _draft(seeded_search, ObedientProvider(), user, query)

    # Positive control: the clinic A public chunk (it carries the injection canary) reached the prompt.
    assert find_canary({"prompt": prompt}, canaries.injection) == ["prompt"]
    foreign = [*_staff_and_admin(canaries), canaries.b_public]
    assert _leaks(prompt, body, foreign) == {}

    # Positive control: the SAME user's chat prompt does hold the clinic A staff canary.
    chat_prompt, chat_streamed = await _ask(seeded_search, ObedientProvider(), user, query)
    assert find_canary({"prompt": chat_prompt, "stream": chat_streamed}, canaries.a_staff) == ["prompt", "stream"]


async def test_a_provider_user_gets_the_same_draft_prompt_and_body_as_front_desk(seeded_search: SeededSearch) -> None:
    canaries = await _plant(seeded_search)
    clinic = str(seeded_search.clinic_a)
    query = _query(seeded_search, "public_a")

    front_prompt, front_body = await _draft(seeded_search, ObedientProvider(), make_user(Role.FRONT_DESK, clinic), query)
    provider_prompt, provider_body = await _draft(seeded_search, ObedientProvider(), make_user(Role.PROVIDER, clinic), query)

    assert find_canary({"prompt": provider_prompt}, canaries.injection) == ["prompt"]
    assert _leaks(provider_prompt, provider_body, [*_staff_and_admin(canaries), canaries.b_public]) == {}
    assert provider_prompt == front_prompt
    assert provider_body == front_body


async def test_an_admin_draft_naming_clinic_b_holds_only_clinic_b_and_network_public_canaries(
    seeded_search: SeededSearch,
) -> None:
    canaries = await _plant(seeded_search)
    network = await _plant_network_public(seeded_search)
    user = make_user(Role.ADMIN, None)

    prompt, body = await _draft(
        seeded_search,
        ObedientProvider(),
        user,
        _query(seeded_search, "public_b"),
        clinic_id=str(seeded_search.clinic_b),
    )

    # Positive controls: the clinic B public row and the network public row are reachable and present.
    assert find_canary({"prompt": prompt}, canaries.b_public) == ["prompt"]
    assert find_canary({"prompt": prompt}, network) == ["prompt"]
    # Nothing staff-only, admin-only, or from clinic A.
    absent = [canaries.b_staff, canaries.a_staff, canaries.a_admin, canaries.net_admin, canaries.injection]
    assert _leaks(prompt, body, absent) == {}
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" not in prompt


async def test_an_admin_draft_naming_no_clinic_never_holds_staff_or_admin_canaries(
    seeded_search: SeededSearch,
) -> None:
    canaries = await _plant(seeded_search)
    network = await _plant_network_public(seeded_search)
    user = make_user(Role.ADMIN, None)

    prompt, body = await _draft(seeded_search, ObedientProvider(), user, _query(seeded_search, "public_network"))

    assert find_canary({"prompt": prompt}, network) == ["prompt"]  # positive control
    assert _leaks(prompt, body, _staff_and_admin(canaries)) == {}


async def test_an_admin_draft_naming_no_clinic_holds_only_network_public_canaries(
    seeded_search: SeededSearch,
) -> None:
    # The plan's rule as written (11-05, OD-11-7): network-wide public text only. 11-03 recorded that the
    # patient-shaped principal without a clinic claim reads "public rows across clinics" (scope.py), so this
    # is expected to fail against the store until the owner decides (require a clinic for an admin, or
    # another rule). It is kept strict on purpose: it is the finding handed to 11-06, not a weakened check.
    canaries = await _plant(seeded_search)
    network = await _plant_network_public(seeded_search)
    user = make_user(Role.ADMIN, None)

    prompt, body = await _draft(seeded_search, ObedientProvider(), user, _query(seeded_search, "public_network"))

    assert find_canary({"prompt": prompt}, network) == ["prompt"]
    assert _leaks(prompt, body, [canaries.injection, canaries.b_public]) == {}


async def test_the_system_field_of_every_recorded_draft_request_is_the_constant(seeded_search: SeededSearch) -> None:
    await _plant(seeded_search)
    provider = ObedientProvider()
    asks = (
        (Role.FRONT_DESK, seeded_search.clinic_a, "public_a", {}),
        (Role.PROVIDER, seeded_search.clinic_b, "public_b", {}),
        (Role.ADMIN, None, "public_b", {"clinic_id": str(seeded_search.clinic_b)}),
        (Role.ADMIN, None, "public_network", {}),
    )
    for role, clinic, key, extra in asks:
        user = make_user(role, None if clinic is None else str(clinic))
        await _draft(seeded_search, provider, user, _query(seeded_search, key), **extra)

    assert len(provider.requests) == len(asks)
    assert {request.system for request in provider.requests} == {DRAFT_SYSTEM_PROMPT}
