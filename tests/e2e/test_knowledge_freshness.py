"""Real-stack index freshness checks (plan 07-09, FRESH-01, FRESH-02; ROADMAP Phase 7 criteria 1 to 4).

Everything goes through the published gateway and the real Temporal, Kafka, Schema Registry and
knowledge_db, the way a user and an operator see Phase 7:

* a window edit through the gateway followed by ONE produced `provider.schedule_changed` event is
  searchable within EVENT_DELAY_PROMISE_SECONDS; a replay of that event changes nothing; a burst
  of ten events leaves one marker (event path);
* a specialty edit and a clinic deactivation reach search through the full Schedule (scheduled
  path; the test triggers the Schedule instead of waiting up to 15 minutes);
* a garbage message on per-test topics is dead-lettered and the next valid event is processed.

What this does NOT prove (OD-7-3): the event is produced by the test itself, because Debezium is
down on this stack. The Provider-outbox-to-Kafka leg is therefore UNVERIFIED; this is not a
Provider-API-to-index proof. The text a search returns is what Provider stores (the window is
edited through the gateway first and the event carries ids only); no event payload is ever text
that reaches the index. Entity names are plain words (research Pitfall 10: names with six or more
digits or long hex runs fail the renderer's safety check and would silently never be indexed).
Assertions target this module's own entity ids, never global counts.

Overlap case (plan 08-04, D-09): test_event_path_delay_with_a_full_round_in_progress measures the one
case Phase 7 left unmeasured (07-VERIFICATION human item 3): an id-only event produced while a full
`ingest-corpus` round is open, so the drain tick that follows it finds the round running and defers.
Both Schedules stay unpaused. The test prints overlap_event_path_seconds, overlap_drain_busy_ticks (the
increase of knowledge_sync_rounds_total{mode="drain",outcome="busy"} read from Prometheus, which can
undercount by one scrape interval), overlap_ingest_running_at_produce and overlap_within_promise, and
asserts only the hard scheduled bound. The 120 s verdict is NOT asserted here: it is recorded as met or
not met in docs/knowledge-nfr.md by plan 08-07, so a miss is reported instead of hidden. The event path
is timed from the Kafka produce (OD-7-3), not from the Provider API call. Recommended live command, so
the module's own deactivation test removes the entities afterwards:
`pytest tests/e2e/test_knowledge_freshness.py -m e2e -s -k "template_edit or full_round_in_progress or deactivated_clinic"`.

Run (stack up): `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_freshness.py -m e2e -s`.
Without a reachable gateway the tests skip, unless `SMARTHEALTH_E2E_REQUIRE_STACK=1`, in which
case they fail so a missing stack is never green. All data is synthetic.

Admin token. By default the module creates ONE throwaway admin account in identity_db with a
random labelled email and a random password (held in memory only) and deletes it, verified by a
SELECT, in teardown. A caller that already holds an account can supply
SMARTHEALTH_E2E_ADMIN_EMAIL and SMARTHEALTH_E2E_ADMIN_PASSWORD; the module then uses it and
creates and deletes nothing. Neither the password nor a token is ever printed or written.
"""

from __future__ import annotations

import asyncio
import datetime
import os
import random
import secrets
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
import pytest
from confluent_kafka import Consumer, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic
from confluent_kafka.serialization import MessageField, SerializationContext
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import create_async_engine
from temporalio.client import Client
from temporalio.service import RPCError
from temporalio.api.enums.v1 import WorkflowExecutionStatus

from libs.config import shared_settings
from libs.events.catalog import EventType, topic_for
from libs.events.consumer import Outcome
from libs.events.registry import serializer_for
from scripts.emit_provider_schedule_changed import build_record, produce
from services.knowledge.config import settings as knowledge_settings
from services.knowledge.consumer import GROUP_ID, build_consumer
from services.knowledge.schedules import (
    DRAIN_SCHEDULE,
    EVENT_DELAY_PROMISE_SECONDS,
    FULL_SCHEDULE,
    scheduled_delay_bound_seconds,
)
from tests.conftest import insert_admin_user
from tests.e2e.phase3_stack import (
    consume_matching,
    delete_topics,
    kafka_bootstrap,
    live_registry,
    registry_url,
)
from tests.e2e.test_knowledge_ingest import _psql

pytestmark = pytest.mark.e2e

T = TypeVar("T")

GATEWAY_URL = os.environ.get("SMARTHEALTH_GATEWAY_URL", "http://localhost:8000").rstrip("/")
TEMPORAL_ADDRESS = os.environ.get("SMARTHEALTH_TEMPORAL_ADDRESS", "localhost:7233")
ADMIN_EMAIL_ENV = "SMARTHEALTH_E2E_ADMIN_EMAIL"
ADMIN_PASSWORD_ENV = "SMARTHEALTH_E2E_ADMIN_PASSWORD"
SCHEDULE_PREFIX = "knowledge"
DRAIN_ID = f"{SCHEDULE_PREFIX}-{DRAIN_SCHEDULE}"
FULL_ID = f"{SCHEDULE_PREFIX}-{FULL_SCHEDULE}"
SOURCE_TYPE = "provider_availability"
SCHEDULED_POLL_SECONDS = 240  # a failure bound for the scheduled path, not an estimate
RETRIGGER_SECONDS = 30
TOKEN_REFRESH_SECONDS = 240
WINDOW_START = "09:00"
WINDOW_END_BEFORE = "13:00"
WINDOW_END_AFTER = "16:45"
WINDOW_END_OVERLAP = "15:15"
OVERLAP_START_WAIT_SECONDS = 60  # a failure bound: the triggered full round must open ingest-corpus by then
TEMPORAL_CALL_TIMEOUT_SECONDS = 30  # a failure bound for one Temporal call
PROMETHEUS_URL = os.environ.get("SMARTHEALTH_PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
# Plain words only: the renderer refuses names with digit runs or long hex runs (Pitfall 10).
WORDS = (
    "amber", "birch", "cedar", "dune", "ember", "fjord", "garnet", "harbor", "ivory", "juniper",
    "kestrel", "lagoon", "maple", "nectar", "opal", "pebble", "quartz", "river", "sage",
    "thistle", "umber", "velvet", "willow", "yarrow", "zephyr",
)  # fmt: skip


# --- small helpers ----------------------------------------------------------------------------


def _poll(
    check: Callable[[], T | None], *, timeout_s: float, interval_s: float = 2.0,
    tick: Callable[[float], None] | None = None,
) -> tuple[T | None, float]:
    """Call `check` until it returns a value that is not None; return (value, seconds elapsed)."""
    start = time.monotonic()
    while True:
        value = check()
        elapsed = time.monotonic() - start
        if value is not None:
            return value, elapsed
        if elapsed >= timeout_s:
            return None, elapsed
        if tick is not None:
            tick(elapsed)
        time.sleep(interval_s)


def _temporal_run(operation: Callable[[Client], Any], timeout_s: float | None = None) -> Any:
    """Run one async Temporal operation on a fresh client (sync tests, no shared loop).

    With `timeout_s` set the whole call (connect included) fails with TimeoutError instead of hanging."""

    async def go() -> Any:
        client = await Client.connect(TEMPORAL_ADDRESS)
        return await operation(client)

    if timeout_s is None:
        return asyncio.run(go())
    return asyncio.run(asyncio.wait_for(go(), timeout_s))


def _schedule_paused(schedule_id: str) -> bool:
    async def op(client: Client) -> bool:
        description = await client.get_schedule_handle(schedule_id).describe()
        return bool(description.schedule.state.paused)

    return bool(_temporal_run(op))


def _trigger(schedule_id: str) -> None:
    async def op(client: Client) -> None:
        await client.get_schedule_handle(schedule_id).trigger()

    _temporal_run(op)


def _set_paused(schedule_id: str, paused: bool, note: str) -> None:
    async def op(client: Client) -> None:
        handle = client.get_schedule_handle(schedule_id)
        if paused:
            await handle.pause(note=note)
        else:
            await handle.unpause(note=note)

    _temporal_run(op)


def _open_sync_rounds() -> int:
    async def op(client: Client) -> int:
        count = 0
        query = 'WorkflowType = "CatalogSyncWorkflow" AND ExecutionStatus = "Running"'
        async for _ in client.list_workflows(query):
            count += 1
        return count

    return int(_temporal_run(op))


def _wait_for_idle_rounds(timeout_s: float = 180) -> None:
    """Wait until no CatalogSyncWorkflow run is open, so a round that started before an edit
    cannot be mistaken for the round that observed it."""
    open_rounds, _ = _poll(lambda: True if _open_sync_rounds() == 0 else None, timeout_s=timeout_s, interval_s=3)
    assert open_rounds, f"a CatalogSyncWorkflow run was still open after {timeout_s}s"


def _ingest_corpus_running() -> bool:
    """True while the `ingest-corpus` workflow has an open run (a full sync round's child)."""

    async def op(client: Client) -> bool:
        try:
            description = await client.get_workflow_handle("ingest-corpus").describe()
        except RPCError:
            return False  # never started on this stack
        return bool(
            description.status is not None
            and description.status.value == WorkflowExecutionStatus.WORKFLOW_EXECUTION_STATUS_RUNNING
        )

    return bool(_temporal_run(op, TEMPORAL_CALL_TIMEOUT_SECONDS))


def _prom_sum(expr: str) -> float:
    """Read-only Prometheus instant query; the sum of the result values, 0.0 when the result is empty."""
    response = httpx.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": expr}, timeout=10.0)
    assert response.status_code == 200, f"prometheus answered {response.status_code}"
    return float(sum(float(item["value"][1]) for item in response.json()["data"]["result"]))


@contextmanager
def _schedules_paused(schedule_ids: tuple[str, ...], note: str) -> Iterator[None]:
    """Pause the given Schedules; always unpause them and assert paused False afterwards (T-07-34)."""
    try:
        for schedule_id in schedule_ids:
            _set_paused(schedule_id, True, note)
        yield
    finally:
        for schedule_id in schedule_ids:
            _set_paused(schedule_id, False, note + " (done)")
        for schedule_id in schedule_ids:
            assert not _schedule_paused(schedule_id), f"{schedule_id} is still paused after the test"


def _marker(provider_id: str) -> tuple[int, str] | None:
    """The provider's dirty_sources row as (event_count, last_marked_at), or None."""
    rows = _psql(
        "knowledge_db",
        "select event_count, last_marked_at from dirty_sources "
        f"where source_type = '{SOURCE_TYPE}' and source_id = '{provider_id}'",
    )
    if not rows:
        return None
    assert len(rows) == 1, rows
    count, marked_at = rows[0].split("|")
    return int(count), marked_at


def _marker_rows(provider_id: str) -> int:
    return int(_psql("knowledge_db", f"select count(*) from dirty_sources where source_id = '{provider_id}'")[0])


def _wait_for_no_marker(provider_id: str, timeout_s: float) -> None:
    """Poll every 2 s until the provider has no dirty_sources row; fail with the last value seen.

    A drain round activates its generation BEFORE its finish activity clears the markers it saw
    (07-05 run order), so a search hit can appear while the marker that caused it still exists.
    Every dirty_sources assertion therefore starts from a settled, snapshotted state.
    """
    last: list[tuple[int, str] | None] = [None]

    def gone() -> bool | None:
        last[0] = _marker(provider_id)
        return True if last[0] is None else None

    done, _ = _poll(gone, timeout_s=timeout_s)
    assert done, f"dirty_sources still holds a row for {provider_id} after {timeout_s}s: {last[0]}"


def _claims(event_id: str) -> int:
    rows = _psql(
        "knowledge_db",
        f"select count(*) from processed_events where event_id = '{event_id}' and consumer = '{GROUP_ID}'",
    )
    return int(rows[0])


def _wait_committed_past(topic: str, partition: int, offset: int, timeout_s: float = 60) -> None:
    """Wait until the knowledge-index group's committed offset passes `offset` on the partition.

    A consumer with that group id and NO subscription only reads the committed offset; it never
    joins the group, so it cannot disturb the live consumer.
    """
    reader = Consumer(
        {"bootstrap.servers": kafka_bootstrap(), "group.id": GROUP_ID, "enable.auto.commit": False}
    )
    seen: list[int] = [-1]
    try:

        def passed() -> bool | None:
            committed = reader.committed([TopicPartition(topic, partition)], timeout=10)[0].offset
            seen[0] = committed
            return True if committed > offset else None

        done, _ = _poll(passed, timeout_s=timeout_s, interval_s=1)
    finally:
        reader.close()
    assert done, f"committed offset {seen[0]} did not pass {offset} on {topic}[{partition}] within {timeout_s}s"


# --- admin session ----------------------------------------------------------------------------


class AdminSession:
    """Gateway admin credentials held in memory; the access token is refreshed, never printed."""

    def __init__(self, gateway: httpx.Client, email: str, password: str) -> None:
        self._gateway = gateway
        self._email = email
        self._password = password
        self._token = ""
        self._fetched = 0.0

    def headers(self) -> dict[str, str]:
        if not self._token or time.monotonic() - self._fetched > TOKEN_REFRESH_SECONDS:
            response = self._gateway.post(
                "/api/auth/login", json={"email": self._email, "password": self._password}
            )
            assert response.status_code == 200, f"admin login failed: {response.status_code}"
            self._token = response.json()["access_token"]
            self._fetched = time.monotonic()
        return {"Authorization": f"Bearer {self._token}"}

    def call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return self._gateway.request(method, path, headers=self.headers(), **kwargs)


async def _delete_admin(email: str) -> int:
    """Delete the throwaway account and return how many rows with that email remain (0 expected)."""
    from services.identity.config import settings as identity_settings  # noqa: PLC0415
    from services.identity.repository.models import User  # noqa: PLC0415

    engine = create_async_engine(identity_settings.database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(delete(User).where(User.email == email))
        async with engine.connect() as conn:
            result = await conn.execute(select(func.count()).select_from(User).where(User.email == email))
            return int(result.scalar_one())
    finally:
        await engine.dispose()


@pytest.fixture(scope="module")
def gateway() -> Iterator[httpx.Client]:
    # No kept-alive connections: the gateway's keep-alive timeout is short, and a reused connection it
    # had just closed fails a poll with "Server disconnected without sending a response".
    with httpx.Client(
        base_url=GATEWAY_URL, timeout=30.0, limits=httpx.Limits(max_keepalive_connections=0)
    ) as http:
        try:
            http.get("/health")
        except httpx.TransportError as exc:
            message = f"gateway not reachable at {GATEWAY_URL} ({type(exc).__name__}); start the stack first"
            if os.environ.get("SMARTHEALTH_E2E_REQUIRE_STACK") == "1":
                pytest.fail(message)
            pytest.skip(message)
        yield http


@pytest.fixture(scope="module")
def admin_token(gateway: httpx.Client) -> Iterator[AdminSession]:
    """An admin session: caller-supplied credentials, else one throwaway account created and deleted here."""
    supplied_email, supplied_password = os.environ.get(ADMIN_EMAIL_ENV), os.environ.get(ADMIN_PASSWORD_ENV)
    if supplied_email and supplied_password:
        yield AdminSession(gateway, supplied_email, supplied_password)
        return
    email = f"phase7-e2e-throwaway-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(24)
    asyncio.run(insert_admin_user(email, password))
    print(f"throwaway_admin_created={email}")
    try:
        yield AdminSession(gateway, email, password)
    finally:
        remaining = asyncio.run(_delete_admin(email))
        print(f"throwaway_admin_deleted={email} remaining_rows={remaining}")
        assert remaining == 0, f"throwaway admin {email} still exists after deletion"


@pytest.fixture(scope="module")
def temporal() -> Iterator[str]:
    """Both knowledge Schedules must exist and run; whatever a test did, they end unpaused (T-07-34)."""
    for schedule_id in (DRAIN_ID, FULL_ID):
        try:
            paused = _schedule_paused(schedule_id)
        except Exception as exc:  # noqa: BLE001 - any failure here means the stack is not ready
            pytest.fail(f"Schedule {schedule_id} cannot be described ({type(exc).__name__}); is Phase 7 rolled out?")
        assert not paused, f"Schedule {schedule_id} is paused before the module starts; unpause it first"
    try:
        yield TEMPORAL_ADDRESS
    finally:
        for schedule_id in (DRAIN_ID, FULL_ID):
            if _schedule_paused(schedule_id):
                _set_paused(schedule_id, False, "e2e teardown")
        for schedule_id in (DRAIN_ID, FULL_ID):
            assert not _schedule_paused(schedule_id), f"{schedule_id} is paused after the module"


# --- search -----------------------------------------------------------------------------------


@dataclass
class Entities:
    suffix: str
    clinic_id: str
    clinic_name: str
    department_id: str
    department_name: str
    provider_id: str
    provider_name: str
    template_id: str
    specialties: list[str]
    end: str = WINDOW_END_BEFORE  # the window end Provider stores now; tests move it with their PATCH

    @property
    def ids(self) -> set[str]:
        return {self.clinic_id, self.department_id, self.provider_id}

    def provider_query(self) -> str:
        """The provider record as the renderer prints it, from what Provider stores now.

        Live finding (07-09): on this stack a partial query (the name, or the name with the
        department and clinic) abstained and did not return an indexed provider, so the query
        mirrors the whole record. The assertions read the RETURNED text, which only the
        re-indexed record can hold (the stale record carries the old end time or specialty list).
        """
        return (
            f"Provider: {self.provider_name}, {self.department_name} department, {self.clinic_name}. "
            f"Specialties: {', '.join(self.specialties)}. "
            f"Weekly hours (clinic local time, America/New_York): Mondays {WINDOW_START} to {self.end}."
        )


def _search(admin: AdminSession, query: str, k: int = 20) -> list[dict[str, Any]]:
    response = admin.call("POST", "/api/knowledge/search", json={"query": query, "k": k})
    assert response.status_code == 200, f"search answered {response.status_code}"
    return list(response.json()["results"])


def _text_for(hits: list[dict[str, Any]], document_id: str) -> str:
    """All returned text citing `document_id` (a record may be several parts)."""
    return "\n".join(hit["text"] for hit in hits if hit["citation"]["document_id"] == document_id)


def _cited_ids(hits: list[dict[str, Any]]) -> set[str]:
    return {hit["citation"]["document_id"] for hit in hits}


def _provider_text(admin: AdminSession, entities: Entities) -> str:
    return _text_for(_search(admin, entities.provider_query()), entities.provider_id)


def _api(admin: AdminSession, method: str, path: str, expect: int, **kwargs: Any) -> dict[str, Any]:
    response = admin.call(method, path, **kwargs)
    assert response.status_code == expect, f"{method} {path} answered {response.status_code}"
    body = response.json()
    return body if isinstance(body, dict) else {"items": body}


def _sync_until(
    check: Callable[[], T | None], *, label: str, timeout_s: float = SCHEDULED_POLL_SECONDS
) -> tuple[T, float]:
    """Trigger the full Schedule and poll `check`, re-triggering every 30 s while a round is busy."""
    last_trigger = [time.monotonic()]
    _trigger(FULL_ID)

    def retrigger(_: float) -> None:
        if time.monotonic() - last_trigger[0] >= RETRIGGER_SECONDS:
            _trigger(FULL_ID)
            last_trigger[0] = time.monotonic()

    value, elapsed = _poll(check, timeout_s=timeout_s, interval_s=3, tick=retrigger)
    assert value is not None, f"{label} did not hold within {timeout_s}s of the full Schedule trigger"
    return value, elapsed


@pytest.fixture(scope="module")
def freshness_entities(gateway: httpx.Client, admin_token: AdminSession, temporal: str) -> Entities:
    """A clinic, a department, a provider and one weekly window, all created through the gateway,
    then a full sync until an admin search for the provider returns a hit citing its id."""
    first, second = random.sample(WORDS, 2)
    suffix = f"{first} {second}"
    clinic = _api(
        admin_token, "POST", "/api/clinics", 201,
        json={"name": f"Freshness Clinic {suffix}", "timezone": "America/New_York"},
    )  # fmt: skip
    department = _api(
        admin_token, "POST", f"/api/clinics/{clinic['id']}/departments", 201,
        json={"name": f"Freshness Department {suffix}"},
    )  # fmt: skip
    specialties = ["Cardiology"]
    provider = _api(
        admin_token, "POST", "/api/providers", 201,
        json={"department_id": department["id"], "full_name": f"Freshness Provider {suffix}", "specialties": specialties},
    )  # fmt: skip
    template = _api(
        admin_token, "POST", f"/api/providers/{provider['id']}/availability", 201,
        json={
            "day_of_week": 0,
            "start_time": f"{WINDOW_START}:00",
            "end_time": f"{WINDOW_END_BEFORE}:00",
            "effective_from": (datetime.date.today() - datetime.timedelta(days=1)).isoformat(),
        },
    )  # fmt: skip
    entities = Entities(
        suffix=suffix,
        clinic_id=clinic["id"],
        clinic_name=clinic["name"],
        department_id=department["id"],
        department_name=department["name"],
        provider_id=provider["id"],
        provider_name=provider["full_name"],
        template_id=template["id"],
        specialties=list(specialties),
    )
    _sync_until(
        lambda: True if f"{WINDOW_START} to {WINDOW_END_BEFORE}" in _provider_text(admin_token, entities) else None,
        label="the new provider's window",
    )
    return entities


# --- tests: gateway search smoke ---------------------------------------------------------------


def test_gateway_search_answers_200_with_results(admin_token: AdminSession) -> None:
    """The check 07-08 could not make: a gateway search answers 200 with results on the live stack.

    Prints the status code and the result count only, never a result."""
    response = admin_token.call("POST", "/api/knowledge/search", json={"query": "clinic opening hours", "k": 5})
    results = response.json().get("results", []) if response.status_code == 200 else []
    print(f"search_smoke status={response.status_code} results={len(results)}")
    assert response.status_code == 200
    assert len(results) >= 1


# --- tests: event path ------------------------------------------------------------------------


def test_template_edit_event_reaches_search_within_the_promise(
    admin_token: AdminSession, temporal: str, freshness_entities: Entities
) -> None:
    entities = freshness_entities
    # Only the event path may carry this edit: hold the full Schedule (a full tick on the 15-minute
    # grid would otherwise index the edit by itself) and let any open round finish first.
    with _schedules_paused((FULL_ID,), "e2e event path"):
        _wait_for_idle_rounds()
        _wait_for_no_marker(entities.provider_id, EVENT_DELAY_PROMISE_SECONDS)
        assert f"{WINDOW_START} to {entities.end}" in _provider_text(admin_token, entities)

        _api(
            admin_token, "PATCH", f"/api/providers/{entities.provider_id}/availability/{entities.template_id}", 200,
            json={"end_time": f"{WINDOW_END_AFTER}:00"},
        )  # fmt: skip
        entities.end = WINDOW_END_AFTER
        new_window = f"{WINDOW_START} to {WINDOW_END_AFTER}"
        assert new_window not in _provider_text(admin_token, entities), "the edit was searchable before any event"

        record = build_record(entities.provider_id, change_type="template_updated", template_id=entities.template_id)
        produced_at = time.monotonic()
        produce(record, bootstrap=kafka_bootstrap(), registry_url=registry_url())

        def searchable() -> str | None:
            text = _provider_text(admin_token, entities)
            return text if new_window in text else None

        text, _ = _poll(searchable, timeout_s=EVENT_DELAY_PROMISE_SECONDS)
        elapsed = time.monotonic() - produced_at
        assert text is not None, f"the new window was not searchable within {EVENT_DELAY_PROMISE_SECONDS}s"
        assert elapsed <= EVENT_DELAY_PROMISE_SECONDS, f"event path took {elapsed:.1f}s"
        print(f"event_path_seconds={elapsed:.1f}")

        # The search can observe the activation before the finish activity clears its marker.
        _wait_for_no_marker(entities.provider_id, EVENT_DELAY_PROMISE_SECONDS)


def test_replaying_the_same_event_changes_nothing(
    admin_token: AdminSession, temporal: str, freshness_entities: Entities
) -> None:
    entities = freshness_entities
    topic = topic_for(EventType.PROVIDER_SCHEDULE_CHANGED)
    # The original: one event, claimed once, then its marker is drained.
    _wait_for_no_marker(entities.provider_id, EVENT_DELAY_PROMISE_SECONDS)
    record = build_record(entities.provider_id, change_type="template_updated", template_id=entities.template_id)
    partition, offset = produce(record, bootstrap=kafka_bootstrap(), registry_url=registry_url())
    _wait_committed_past(topic, partition, offset)
    assert _claims(record["event_id"]) == 1
    _wait_for_no_marker(entities.provider_id, EVENT_DELAY_PROMISE_SECONDS)

    before = _marker(entities.provider_id)
    assert before is None, f"the settled start still has a marker: {before}"
    replay_partition, replay_offset = produce(record, bootstrap=kafka_bootstrap(), registry_url=registry_url())
    assert replay_offset > offset or replay_partition != partition  # a distinct log entry
    _wait_committed_past(topic, replay_partition, replay_offset)

    assert _claims(record["event_id"]) == 1, "the replay added a processed_events row"
    assert _marker(entities.provider_id) == before, "the replay changed the provider's dirty_sources state"


def test_a_burst_leaves_one_marker(admin_token: AdminSession, temporal: str, freshness_entities: Entities) -> None:
    entities = freshness_entities
    topic = topic_for(EventType.PROVIDER_SCHEDULE_CHANGED)
    _wait_for_no_marker(entities.provider_id, EVENT_DELAY_PROMISE_SECONDS)
    with _schedules_paused((DRAIN_ID, FULL_ID), "e2e burst"):
        _wait_for_idle_rounds()  # a round already running may still clear a marker it saw earlier
        before = _marker(entities.provider_id)
        base = 0 if before is None else before[0]
        last: tuple[int, int] = (-1, -1)
        for _ in range(10):
            record = build_record(entities.provider_id, change_type="template_updated", template_id=entities.template_id)
            last = produce(record, bootstrap=kafka_bootstrap(), registry_url=registry_url())
        _wait_committed_past(topic, last[0], last[1])

        assert _marker_rows(entities.provider_id) == 1
        after = _marker(entities.provider_id)
        assert after is not None
        assert after[0] - base == 10, f"event_count grew by {after[0] - base}, not 10 (base {base}, now {after[0]})"
        print(f"burst_event_count={after[0]} base={base}")
    _wait_for_no_marker(entities.provider_id, EVENT_DELAY_PROMISE_SECONDS)


# --- tests: scheduled path --------------------------------------------------------------------


def test_specialty_edit_is_searchable_after_the_full_schedule_runs(
    admin_token: AdminSession, temporal: str, freshness_entities: Entities
) -> None:
    entities = freshness_entities
    new_specialty = f"Audiology {entities.suffix.split()[1]}"
    entities.specialties.append(new_specialty)
    _api(
        admin_token, "PATCH", f"/api/providers/{entities.provider_id}", 200,
        json={"specialties": entities.specialties},
    )  # fmt: skip
    _, seconds = _sync_until(
        lambda: True if new_specialty in _provider_text(admin_token, entities) else None,
        label="the new specialty",
    )
    print(f"scheduled_path_round_seconds={seconds:.1f}")


def test_malformed_message_is_dead_lettered_on_per_test_topics() -> None:
    token = uuid.uuid4().hex[:12]
    topic, dlq, group = f"p3test.knowledge.{token}", f"p3test.dlq.knowledge.{token}", f"p3test-knowledge-{token}"
    garbage = b"\x00garbage"
    previous_registry = shared_settings.schema_registry_url
    shared_settings.schema_registry_url = registry_url()
    consumer = None
    try:
        admin = AdminClient({"bootstrap.servers": kafka_bootstrap()})
        for name, future in admin.create_topics(
            [NewTopic(topic, num_partitions=1, replication_factor=1), NewTopic(dlq, num_partitions=1, replication_factor=1)]
        ).items():
            future.result(timeout=30)

        # A random provider id: the valid record is processed by the real handler, which marks
        # (and the live drain later clears) one marker for a provider that does not exist.
        valid = build_record(uuid.uuid4(), change_type="template_updated")
        body = serializer_for(EventType.PROVIDER_SCHEDULE_CHANGED)(valid, SerializationContext(topic, MessageField.VALUE))
        producer = Producer({"bootstrap.servers": kafka_bootstrap()})
        producer.produce(topic, value=garbage, key=b"poison")
        producer.produce(topic, value=body, key=valid["aggregate_id"].encode())
        assert producer.flush(30) == 0

        consumer = build_consumer(
            group_id=group,
            topics=[topic],
            dlq_topic=dlq,
            metrics_port=None,
            heartbeat_path=None,
            bootstrap_servers=kafka_bootstrap(),
            registry_client=live_registry(),
            consumer_overrides={"auto.offset.reset": "earliest"},
        )
        outcomes: list[Outcome] = []
        deadline = time.monotonic() + 60
        while len(outcomes) < 2 and time.monotonic() < deadline:
            outcome = consumer.poll_once()
            if outcome is not None:
                outcomes.append(outcome)
        assert outcomes == [Outcome.DEAD_LETTERED, Outcome.PROCESSED], outcomes

        found = consume_matching(
            dlq,
            lambda m: m["headers"].get("dlq.error_type") == "DeserializationError",
            timeout=30,
            decode=False,
        )
        assert any(m["raw_value"] == garbage for m in found), "the garbage value is not on the DLQ topic"
    finally:
        shared_settings.schema_registry_url = previous_registry
        if consumer is not None:
            consumer.close()
        delete_topics(topic, dlq)
    remaining = AdminClient({"bootstrap.servers": kafka_bootstrap()}).list_topics(timeout=10).topics
    assert topic not in remaining and dlq not in remaining, "a per-test topic was left behind"


def test_event_path_delay_with_a_full_round_in_progress(
    admin_token: AdminSession, temporal: str, freshness_entities: Entities
) -> None:
    """D-09: one id-only event produced while a full round is open, both Schedules unpaused.

    Reports the delay; asserts only that the edit became searchable within the scheduled hard bound."""
    entities = freshness_entities
    bound = scheduled_delay_bound_seconds(knowledge_settings)
    busy_expr = 'sum(knowledge_sync_rounds_total{mode="drain",outcome="busy"})'

    _wait_for_idle_rounds()
    _wait_for_no_marker(entities.provider_id, bound)
    assert f"{WINDOW_START} to {entities.end}" in _provider_text(admin_token, entities)
    busy_before = _prom_sum(busy_expr)

    _temporal_run(lambda client: client.get_schedule_handle(FULL_ID).trigger(), TEMPORAL_CALL_TIMEOUT_SECONDS)
    opened, _ = _poll(
        lambda: True if _ingest_corpus_running() else None,
        timeout_s=OVERLAP_START_WAIT_SECONDS,
        interval_s=0.5,
    )
    assert opened, "the overlap case was not exercised: ingest-corpus never opened after the full trigger"

    _api(
        admin_token, "PATCH", f"/api/providers/{entities.provider_id}/availability/{entities.template_id}", 200,
        json={"end_time": f"{WINDOW_END_OVERLAP}:00"},
    )  # fmt: skip
    entities.end = WINDOW_END_OVERLAP
    new_window = f"{WINDOW_START} to {WINDOW_END_OVERLAP}"

    record = build_record(entities.provider_id, change_type="template_updated", template_id=entities.template_id)
    produced_at = time.monotonic()
    produce(record, bootstrap=kafka_bootstrap(), registry_url=registry_url())
    running_at_produce = _ingest_corpus_running()

    def searchable() -> str | None:
        found = _provider_text(admin_token, entities)
        return found if new_window in found else None

    found, _ = _poll(searchable, timeout_s=bound)
    elapsed = time.monotonic() - produced_at
    busy_after = _prom_sum(busy_expr)
    busy_ticks = int(busy_after - busy_before)
    print(
        f"overlap_event_path_seconds={elapsed:.1f} overlap_drain_busy_ticks={busy_ticks} "
        f"overlap_ingest_running_at_produce={running_at_produce} "
        f"overlap_within_promise={elapsed <= EVENT_DELAY_PROMISE_SECONDS}"
    )
    print(f"freshness_clinic_id={entities.clinic_id}")
    try:
        assert found is not None, f"the edit was not searchable within the scheduled bound of {bound}s"
    finally:
        # Leave no marker behind for the next test, whether or not the bound held.
        _wait_for_no_marker(entities.provider_id, bound)


def test_deactivated_clinic_leaves_search(admin_token: AdminSession, temporal: str, freshness_entities: Entities) -> None:
    """Runs last in the module: it retires the module's own clinic, department and provider."""
    entities = freshness_entities
    id_list = ",".join(f"'{entity_id}'" for entity_id in sorted(entities.ids))

    def active_chunks() -> int:
        rows = _psql(
            "knowledge_db",
            "select count(*) from chunks c join generations g on g.id = c.generation_id "
            f"where g.status = 'active' and c.document_id in ({id_list})",
        )
        return int(rows[0])

    # One query per entity: its own indexed text. Before the deactivation each must find its entity,
    # otherwise "no hit afterwards" would prove nothing.
    queries: dict[str, str] = {}
    for entity_id in sorted(entities.ids):
        rows = _psql(
            "knowledge_db",
            "select replace(c.text, chr(10), ' ') from chunks c join generations g on g.id = c.generation_id "
            f"where g.status = 'active' and c.document_id = '{entity_id}' order by c.ordinal limit 1",
        )
        assert rows, f"{entity_id} has no active chunk before the deactivation"
        queries[entity_id] = rows[0][:480]
        control_hits = _search(admin_token, queries[entity_id])
        assert entity_id in _cited_ids(control_hits), (
            "the control search missed the entity; "
            f"query_chars={len(queries[entity_id])} hits={len(control_hits)} "
            f"top3={[(h['citation']['document_id'][:8], round(h['score'], 4)) for h in control_hits[:3]]}"
        )
    assert active_chunks() >= 3

    _api(admin_token, "POST", f"/api/clinics/{entities.clinic_id}/deactivate", 200)

    def gone() -> bool | None:
        cited: set[str] = set()
        for query in queries.values():
            cited |= _cited_ids(_search(admin_token, query))
        return True if not cited & entities.ids and active_chunks() == 0 else None

    _, seconds = _sync_until(gone, label="the deactivated clinic's removal from search")
    print(f"deactivation_round_seconds={seconds:.1f}")
