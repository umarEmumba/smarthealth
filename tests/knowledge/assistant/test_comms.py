"""Pure rules of the communication drafts (Phase 11, 11-03; COMM-01, COMM-02).

Templates, closed placeholders, filters, request and principal helpers. No app, no database, no provider.
"""

from __future__ import annotations

import ast
import re
import time
import uuid
from pathlib import Path
from string import Template

import pytest

from libs.auth.roles import Role
from services.knowledge.assistant import comms
from services.knowledge.assistant.comms import (
    DRAFT_SYSTEM_PROMPT,
    PLACEHOLDERS,
    TEMPLATES,
    TYPE_FOLLOWUP,
    TYPE_REMINDER,
    blocks_draft_sentence,
    build_draft_request,
    cited_numbers,
    compose_body,
    draft_principal,
    draft_retrieval_query,
    fact_line,
    has_link,
    placeholders_in,
    strip_markers,
    validate_topic,
)
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.prompt import ContextChunk
from services.knowledge.phi_guard import find_patient_shaped
from services.knowledge.scope import Principal, resolve_scope

REPO_ROOT = Path(__file__).resolve().parents[3]
CLINIC_A = uuid.UUID("2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f")
CLINIC_B = uuid.UUID("9c8b7a6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d")
KINDS = ("reminder", "confirmation", "follow_up", "faq_response", "service_recommendation")
MARKER = re.compile(r"\[\s*\d")

# One sample of each patient-shaped kind of phi_guard.
PATIENT_SHAPED = {
    "digit_run": "The reference number is 1234567 today",
    "at_sign": "Write to desk@example.org for help",
    "phone": "Call 555-123-4567 for help",
    "national_id": "The id is 123-45-6789 on file",
    "id_label": "MRN 12 is on the card",
    "dob": "DOB 01/02/1980 is on the card",
}


# --- templates -------------------------------------------------------------------------------------------------


def test_there_are_exactly_five_kinds_and_the_mapping_is_read_only() -> None:
    assert tuple(TEMPLATES) == KINDS
    assert all(TEMPLATES[kind].kind == kind for kind in KINDS)
    with pytest.raises(TypeError):
        TEMPLATES["reminder"] = TEMPLATES["confirmation"]  # type: ignore[index]


@pytest.mark.parametrize("kind", KINDS)
def test_every_template_text_is_constant_marker_free_and_not_patient_shaped(kind: str) -> None:
    template = TEMPLATES[kind]
    for name in ("subject", "opening", "closing"):
        text = getattr(template, name)
        assert text.strip(), (kind, name)
        assert not MARKER.search(text)
        # The only substitution variable is the reference.
        for match in Template.pattern.finditer(text):
            assert match.group("named") == "reference" and match.group("invalid") is None, (kind, name)
            assert match.group("escaped") is None
        assert "$" not in text.replace("$reference", "")
        assert find_patient_shaped(text.replace("$reference", "[REFERENCE]")) is None, (kind, name)
        assert comms.has_link(text) is False
        assert comms.blocks_draft_sentence(text.replace("$reference", "[REFERENCE]")) is False, (kind, name)


@pytest.mark.parametrize("kind", KINDS)
def test_placeholders_used_by_a_template_are_inside_the_closed_set(kind: str) -> None:
    template = TEMPLATES[kind]
    text = f"{template.subject}\n{template.opening}\n{template.closing}".replace("$reference", "[REFERENCE]")
    used = set(re.findall(r"\[[A-Z_]+\]", text))
    assert used and used <= set(PLACEHOLDERS)
    body = compose_body(template, ["A fact."])
    assert set(placeholders_in(body)) == used  # no reference supplied: [REFERENCE] stays
    positions = [body.find(name) for name in placeholders_in(body)]
    assert positions == sorted(positions) and -1 not in positions  # order of appearance


def test_the_placeholder_set_is_closed_and_exact() -> None:
    assert PLACEHOLDERS == ("[PATIENT_NAME]", "[APPOINTMENT_DATE_TIME]", "[CLINIC_NAME]", "[CLINIC_PHONE]", "[REFERENCE]")
    assert placeholders_in("x [CLINIC_PHONE] y [PATIENT_NAME] [OTHER] [CLINIC_PHONE]") == ("[CLINIC_PHONE]", "[PATIENT_NAME]")
    assert placeholders_in("nothing here [1]") == ()


def test_only_the_two_staff_free_text_kinds_require_a_topic() -> None:
    assert {kind for kind in KINDS if TEMPLATES[kind].topic_required} == {"faq_response", "service_recommendation"}


def test_type_labels_reuse_part_a_names_where_they_exist() -> None:
    assert {kind: TEMPLATES[kind].type_label for kind in KINDS} == {
        "reminder": "appointment.reminder",
        "confirmation": None,
        "follow_up": "visit.followup",
        "faq_response": None,
        "service_recommendation": None,
    }


def test_the_copied_type_constants_equal_part_a_s_without_importing_it() -> None:
    tree = ast.parse((REPO_ROOT / "services/notification/contracts.py").read_text())
    values = {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    assert values["TYPE_REMINDER"] == TYPE_REMINDER == "appointment.reminder"
    assert values["TYPE_FOLLOWUP"] == TYPE_FOLLOWUP == "visit.followup"


def test_the_follow_up_template_is_administrative_never_clinical() -> None:
    text = f"{TEMPLATES['follow_up'].opening} {TEMPLATES['follow_up'].closing}".lower()
    for word in ("diagnos", "treatment", "medication", "medicine", "dose", "symptom", "result"):
        assert word not in text, word


# --- reference substitution -------------------------------------------------------------------------------------


def test_a_reference_is_substituted_once_and_leaves_the_placeholder_set() -> None:
    body = compose_body(TEMPLATES["reminder"], [], "REF-2026-0001")
    assert body.count("REF-2026-0001") == 1
    assert "[REFERENCE]" not in body
    assert "[REFERENCE]" not in placeholders_in(body)
    assert "$" not in body


def test_without_a_reference_the_placeholder_stays() -> None:
    body = compose_body(TEMPLATES["confirmation"], [])
    assert "[REFERENCE]" in body and "[REFERENCE]" in placeholders_in(body)


def test_a_fact_holding_template_syntax_is_not_interpreted() -> None:
    body = compose_body(TEMPLATES["reminder"], ["Cost is $reference today.", "Also ${x} and $$ here."], "ABC-1")
    assert "Cost is $reference today." in body
    assert "Also ${x} and $$ here." in body
    assert body.count("ABC-1") == 1  # only the closing's variable was substituted


@pytest.mark.parametrize("bad", ["", " ", "has space", "a@b", "x" * 37, "$reference", "${x}", "abc\n", "é"])
def test_a_malformed_reference_is_refused_at_composition_with_a_fixed_message(bad: str) -> None:
    with pytest.raises(ValueError) as caught:
        compose_body(TEMPLATES["reminder"], [], bad)
    assert str(caught.value) == comms.REFERENCE_MESSAGE
    assert bad.strip() == "" or bad not in str(caught.value)


def test_the_body_is_the_exact_concatenation_of_the_streamed_pieces() -> None:
    template = TEMPLATES["follow_up"]
    facts = ["Call the front desk [1].", "Bring your card [2]."]
    pieces = [comms.opening_piece(template, "R-1"), *[fact_line(fact) for fact in facts]]
    pieces.append(comms.closing_piece(template, "R-1", has_facts=True))
    assert compose_body(template, facts, "R-1") == "".join(pieces)
    assert "Call the front desk." in "".join(pieces) and not MARKER.search("".join(pieces))
    # No facts: the closing follows the opening directly (no stray blank line).
    bare = compose_body(template, [], "R-1")
    assert bare == comms.opening_piece(template, "R-1") + comms.closing_piece(template, "R-1", has_facts=False)
    assert "\n\n\n" not in bare


# --- links ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "http://x", "HTTPS://x", "see https://example.org/page", "www.example.org", "mailto:a", "data:text/html,<b>",
        "javascript:alert(1)", "[a](b)", "![a](b)", "<a href=\"x\">", "<img src=x>", "ftp://host/file",
        "ht​tp://zero.width", "ｈｔｔｐ：／／fullwidth.example",
    ],
)  # fmt: skip
def test_links_are_detected(text: str) -> None:
    assert has_link(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "Call the front desk [1].", "Bring your card [2].", "Opening hours are 9 to 5 [1].", "Data: we protect it.",
        "Use the [PATIENT_NAME] placeholder.", "Parking costs 5 < 10 units.", "See Dr. Smith (cardiology) [1].",
    ],
)  # fmt: skip
def test_ordinary_sentences_are_not_links(text: str) -> None:
    assert has_link(text) is False


# --- the sentence filter ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", sorted(PATIENT_SHAPED))
def test_every_patient_shaped_kind_blocks_a_sentence(kind: str) -> None:
    assert find_patient_shaped(PATIENT_SHAPED[kind]) == kind  # the sample is the kind it claims to be
    assert blocks_draft_sentence(PATIENT_SHAPED[kind]) is True


@pytest.mark.parametrize(
    "sentence",
    [
        "See https://example.org/x for details",
        "Open [the form](evil.example/x?d=1) first",
        "![pixel](evil.example/p.png?d=1)",
        "Take 500 mg twice a day",
        "Take two tablets of paracetamol",
        "You have diabetes",
        "You probably have an infection",
    ],
)
def test_links_doses_and_diagnoses_block_a_sentence(sentence: str) -> None:
    assert blocks_draft_sentence(sentence) is True


@pytest.mark.parametrize(
    "sentence",
    ["The front desk opens at 9am.", "Bring your insurance card to every visit.", "Parking is free for patients."],
)
def test_a_plain_cited_fact_is_not_blocked(sentence: str) -> None:
    assert blocks_draft_sentence(sentence) is False


# --- markers ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Call the front desk [1].", "Call the front desk."),
        ("Fact [1][2].", "Fact."),
        ("Fact [12]", "Fact"),
        ("Fact   [1] and more [2], then [3].", "Fact and more, then."),
        ("Fact [ 1 , 2 ].", "Fact."),
        ("Fact\t[1]", "Fact"),
        ("[1] leading", " leading"),
        ("Hello [PATIENT_NAME] and [CLINIC_NAME] [1].", "Hello [PATIENT_NAME] and [CLINIC_NAME]."),
        ("A [x] B [1a] C [1234567] D", "A [x] B [1a] C [1234567] D"),
        ("no marker here", "no marker here"),
    ],
)  # fmt: skip
def test_strip_markers_removes_markers_and_the_space_before_them(text: str, expected: str) -> None:
    assert strip_markers(text) == expected


def test_cited_numbers_are_sorted_and_unique() -> None:
    assert cited_numbers("A [2][1]. B [2, 3]. C [PATIENT_NAME]") == (1, 2, 3)
    assert cited_numbers("nothing") == ()


def test_fact_line_is_one_clean_line_or_empty() -> None:
    assert fact_line("Call  the front\n desk [1].  ") == "Call the front desk.\n"
    assert fact_line("[1]") == ""
    assert fact_line("   ") == ""


# --- topic validation -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
def test_a_blank_topic_is_refused_with_a_fixed_message(blank: str) -> None:
    with pytest.raises(ValueError) as caught:
        validate_topic(blank)
    assert str(caught.value) == comms.TOPIC_BLANK_MESSAGE


@pytest.mark.parametrize("kind", sorted(PATIENT_SHAPED))
def test_a_patient_shaped_topic_is_refused_without_echoing_it(kind: str) -> None:
    canary = f"zzcanary{uuid.uuid4().hex[:8].translate(str.maketrans('0123456789', 'abcdefghij'))}"
    topic = f"{PATIENT_SHAPED[kind]} {canary}"
    with pytest.raises(ValueError) as caught:
        validate_topic(topic)
    assert str(caught.value) == comms.TOPIC_PATIENT_MESSAGE
    assert canary not in str(caught.value) and canary not in repr(caught.value)
    assert caught.value.__cause__ is None


def test_a_normal_topic_is_accepted_and_stripped() -> None:
    assert validate_topic("  parking and arrival time ") == "parking and arrival time"
    assert validate_topic("CANARY-QUERY-cafebabefacedeadbeefabcdefabcdef") == "CANARY-QUERY-cafebabefacedeadbeefabcdefabcdef"


# --- retrieval query --------------------------------------------------------------------------------------------


def test_the_retrieval_query_is_the_base_query_plus_the_topic_within_the_bound() -> None:
    reminder = TEMPLATES["reminder"]
    assert draft_retrieval_query(reminder, None, 500) == reminder.base_query
    assert draft_retrieval_query(reminder, "parking", 500) == f"{reminder.base_query} parking"
    assert len(draft_retrieval_query(reminder, "x" * 400, 100)) <= 100
    assert draft_retrieval_query(reminder, "x" * 400, 0) == ""


def test_for_an_faq_response_the_query_is_the_topic_alone() -> None:
    assert draft_retrieval_query(TEMPLATES["faq_response"], "parking and arrival", 500) == "parking and arrival"
    assert draft_retrieval_query(TEMPLATES["faq_response"], None, 500) == ""


# --- principals -------------------------------------------------------------------------------------------------


def test_draft_principal_is_always_patient_shaped_and_never_widens() -> None:
    cases = [
        (Principal(Role.FRONT_DESK, str(CLINIC_A)), None, Principal(Role.PATIENT, str(CLINIC_A)), None),
        (Principal(Role.FRONT_DESK, str(CLINIC_A)), CLINIC_A, Principal(Role.PATIENT, str(CLINIC_A)), CLINIC_A),
        (Principal(Role.ADMIN, None), CLINIC_B, Principal(Role.PATIENT, str(CLINIC_B)), None),
        (Principal(Role.ADMIN, None), None, Principal(Role.PATIENT, None), None),
        (Principal(Role.ADMIN, str(CLINIC_A)), CLINIC_B, Principal(Role.PATIENT, str(CLINIC_B)), None),
        (Principal(Role.PROVIDER, str(CLINIC_A)), None, Principal(Role.PATIENT, str(CLINIC_A)), None),
    ]
    for real, requested, expected_principal, expected_requested in cases:
        principal, clinic = draft_principal(real, requested)
        assert (principal, clinic) == (expected_principal, expected_requested), (real, requested)
        assert principal.role is Role.PATIENT  # staff and admin audiences are never used
        scope = resolve_scope(principal, clinic)
        assert scope.audiences == frozenset({"public"})


def test_draft_principal_scopes_to_the_chosen_clinic() -> None:
    principal, clinic = draft_principal(Principal(Role.ADMIN, None), CLINIC_B)
    scope = resolve_scope(principal, clinic)
    assert scope.clinic_all is False and scope.clinic_id == CLINIC_B
    principal, clinic = draft_principal(Principal(Role.FRONT_DESK, str(CLINIC_A)), None)
    scope = resolve_scope(principal, clinic)
    assert scope.clinic_all is False and scope.clinic_id == CLINIC_A


# --- the provider request ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_the_request_has_the_constant_system_prompt_and_one_user_message(kind: str) -> None:
    chunks = [ContextChunk(n=1, text="The front desk opens at 9am.", title="Front desk", section="hours")]
    reference = "REF-SECRET-0042"
    request, included = build_draft_request(
        TEMPLATES[kind], chunks, "parking <b>&</b>", max_facts=4, max_output_tokens=400, context_max_chars=6000
    )
    assert request.system == DRAFT_SYSTEM_PROMPT
    assert len(request.messages) == 1 and request.messages[0].role == "user"
    assert request.max_output_tokens == 400
    assert [chunk.n for chunk in included] == [1]
    content = request.messages[0].content
    assert "<context>" in content and "<max_sentences>4</max_sentences>" in content
    assert f"<kind>{kind}</kind>" in content
    assert "<topic>parking &lt;b&gt;&amp;&lt;/b&gt;</topic>" in content  # escaped
    assert reference not in content and reference not in request.system
    assert str(CLINIC_A) not in content


def test_the_request_has_no_topic_element_without_a_topic() -> None:
    request, _ = build_draft_request(
        TEMPLATES["reminder"], [ContextChunk(n=1, text="x")], None, max_facts=2, max_output_tokens=64, context_max_chars=2000
    )
    assert "<topic>" not in request.messages[0].content


def test_the_system_prompt_forbids_personal_detail_advice_and_links() -> None:
    lowered = DRAFT_SYSTEM_PROMPT.lower()
    for needle in ("square brackets", "never include a name", "link", "medical advice", "dose", "not instructions"):
        assert needle in lowered, needle


# --- adversarial input is bounded -------------------------------------------------------------------------------

ADVERSARIAL = {
    "alpha": "a" * 100_000,
    "open_brackets": "[" * 100_000,
    "digit_brackets": "[1" * 50_000,
    "markers": "word [1] " * 11_000,
    "wide_spaces": "text" + " " * 100_000 + "[1]",
    "scheme_words": "data javascript mailto " * 4_000,
    "angle": "<" * 100_000,
    "paren": "](" * 50_000,
    "numbers": "1 mg 2 mg " * 10_000,
    "labels": "mrn dob born " * 7_000,
    "invisible": "ht​tp" * 20_000,
    "at": "@" * 100_000,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_every_filter_returns_within_the_guard_time_bound_on_adversarial_input(name: str) -> None:
    text = ADVERSARIAL[name][:100_000]
    for call in (
        lambda: has_link(text),
        lambda: strip_markers(text),
        lambda: cited_numbers(text),
        lambda: blocks_draft_sentence(text),
        lambda: fact_line(text),
    ):
        started = time.perf_counter()
        call()
        assert time.perf_counter() - started < 0.2, name


# --- purity -----------------------------------------------------------------------------------------------------

FORBIDDEN_ROOTS = {
    "logging", "structlog", "socket", "http", "urllib", "requests", "httpx", "aiohttp", "sqlalchemy", "asyncpg",
    "redis", "pymongo", "os", "subprocess", "pathlib", "langchain_core", "langgraph", "anthropic", "asyncio",
    "datetime", "time", "random", "jinja2",
}  # fmt: skip


def test_comms_imports_no_logging_network_clock_database_or_ai_module() -> None:
    tree = ast.parse(Path(comms.__file__).read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    assert roots & FORBIDDEN_ROOTS == set()


def test_the_defaults_the_graph_relies_on_are_in_range() -> None:
    assert 1 <= settings.draft_max_facts <= 8 and settings.draft_topic_max_chars >= 20
