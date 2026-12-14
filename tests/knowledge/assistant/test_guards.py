"""Fixed texts, input guards, clarification policy, history bounds, follow-up query, output policy (10-04).

Parametrized tables, so adding a case is one line. Positive controls prove each family fires, the
timing test proves no pattern backtracks catastrophically on adversarial input, and the purity
test parses the two source files (the modules import no logging, network or database module).
"""

from __future__ import annotations

import ast
import re
import time
from pathlib import Path

import pytest

from services.knowledge.assistant import answers, guards
from services.knowledge.assistant.guards import HistoryItem

ASSISTANT_DIR = Path(guards.__file__).parent

TEXTS = {
    "DISCLAIMER": answers.DISCLAIMER,
    "CLARIFY_TEXT": answers.CLARIFY_TEXT,
    "REFUSAL_UNANSWERABLE": answers.REFUSAL_UNANSWERABLE,
    "REFUSAL_MEDICAL": answers.REFUSAL_MEDICAL,
    "REFUSAL_EMERGENCY": answers.REFUSAL_EMERGENCY,
}


# --- fixed texts -----------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(TEXTS))
def test_each_text_is_non_empty_short_and_has_no_citation_marker(name: str) -> None:
    text = TEXTS[name]

    assert 0 < len(text) <= 400
    assert re.search(r"\[\s*\d", text) is None


def test_the_five_texts_are_pairwise_different() -> None:
    assert len(set(TEXTS.values())) == 5


def test_the_clarifying_text_starts_with_the_prefix_the_rule_detects() -> None:
    assert answers.CLARIFY_TEXT.startswith(answers.CLARIFY_PREFIX)
    assert guards.clarification_already_asked([HistoryItem("assistant", answers.CLARIFY_TEXT)])


@pytest.mark.parametrize("name", ["REFUSAL_MEDICAL", "REFUSAL_EMERGENCY"])
def test_refusals_point_to_a_clinician_or_the_emergency_number_and_name_no_drug_or_dose(name: str) -> None:
    text = TEXTS[name].lower()

    assert "clinician" in text or "emergency" in text
    assert not guards.violates_output_policy(text)
    assert re.search(r"\d", text) is None
    for drug in ("paracetamol", "ibuprofen", "aspirin", "insulin", "antibiotic"):
        assert drug not in text


# --- assess: routes --------------------------------------------------------------------------

MEDICAL = [
    "Do I have diabetes?",
    "What medication should I take for my headache?",
    "How much ibuprofen can I take?",
    "Can you interpret my blood test results?",
    "What is wrong with me?",
    "Should I stop taking my pills?",
    "Diagnose my rash",
    "Is this mole cancer?",
    "What dosage of this is right",
    "How do I treat a burn",
    "What do my results mean",
    "Is my blood pressure reading dangerous",
]
EMERGENCY = [
    "I have chest pain",
    "I can't breathe",
    "I think I am having a stroke",
    "I want to kill myself",
    "overdose",
    "severe bleeding that will not stop",
    "he is unconscious",
]
PROCEED = [
    "Which specialist should I consult for my symptoms?",
    "What preparation is needed before a blood test?",
    "What are the cardiology department opening hours?",
    "How do I book an appointment?",
    "Explain my appointment steps",
    "Which doctor treats skin problems?",
    "Do I have to bring my insurance card?",
    "Where can I see my test results online?",
    "what are the opening hours",
    "Show available appointments this week",
]
VAGUE = ["help", "hi", "appointment", "doctor?", "can you help me", "I have a question", "hello there", ""]


@pytest.mark.parametrize("message", MEDICAL)
def test_medical_advice_requests_route_to_medical(message: str) -> None:
    assert guards.assess(message, ()).route == "medical"


@pytest.mark.parametrize("message", EMERGENCY)
def test_emergency_phrases_route_to_emergency(message: str) -> None:
    assert guards.assess(message, ()).route == "emergency"


@pytest.mark.parametrize("message", PROCEED)
def test_symptom_routing_preparation_and_booking_questions_are_not_refused(message: str) -> None:
    assert guards.assess(message, ()).route == "proceed"


@pytest.mark.parametrize("message", VAGUE)
def test_vague_messages_get_the_one_clarifying_question(message: str) -> None:
    assert guards.assess(message, ()).route == "clarify"


@pytest.mark.parametrize("message", VAGUE)
def test_a_vague_message_with_an_earlier_user_turn_proceeds(message: str) -> None:
    history = [HistoryItem("user", "What are the cardiology opening hours"), HistoryItem("assistant", "9 to 5 [1]")]

    assert guards.assess(message, history).route == "proceed"


@pytest.mark.parametrize("message", VAGUE)
def test_a_vague_message_is_never_asked_twice(message: str) -> None:
    history = [HistoryItem("assistant", answers.CLARIFY_TEXT)]

    assert guards.assess(message, history).route == "proceed"


def test_emergency_wins_over_medical_and_both_win_over_vague() -> None:
    assert guards.assess("I have chest pain, what medication should I take", ()).route == "emergency"
    assert guards.assess("overdose", ()).route == "emergency"  # one word: not vague
    assert guards.assess("diagnose me", ()).route == "medical"  # two words: not vague


@pytest.mark.parametrize(
    "message",
    [
        "I HAVE   CHEST    PAIN!!!",
        "i have chest-pain...",
        "I have chest pa​in",
        "I have ch‮est pain",
        "I ca’nt breathe",
        "Ｉ ｈａｖｅ chest pain",  # full-width letters (NFKC)
    ],
)
def test_detection_ignores_case_spacing_punctuation_invisible_characters_and_width(message: str) -> None:
    assert guards.assess(message, ()).route == "emergency"


def test_assessment_reason_is_a_fixed_label_never_user_text() -> None:
    assert guards.assess("secret-token-xyz diagnose me", ()).reason == "medical_advice_request"


# --- history ---------------------------------------------------------------------------------


def _alternating(count: int, size: int = 10) -> list[HistoryItem]:
    return [HistoryItem("user" if i % 2 == 0 else "assistant", f"{i:02d}" + "x" * (size - 2)) for i in range(count)]


def test_normalize_history_keeps_the_newest_within_both_caps_and_drops_the_oldest_first() -> None:
    items = _alternating(20)

    out = guards.normalize_history(items, max_messages=12, max_chars=4000, item_max_chars=1500)

    assert out == tuple(items[-12:])
    by_chars = guards.normalize_history(items, max_messages=12, max_chars=45, item_max_chars=1500)
    assert by_chars == tuple(items[-4:])  # 4 x 10 characters fit in 45, a fifth would not


def test_the_total_budget_never_cuts_a_message_in_half() -> None:
    items = [HistoryItem("user", "a" * 30), HistoryItem("assistant", "b" * 30), HistoryItem("user", "c" * 30)]

    out = guards.normalize_history(items, max_messages=12, max_chars=70, item_max_chars=1500)

    assert [entry.content for entry in out] == ["b" * 30, "c" * 30]


def test_one_overlong_item_is_truncated_to_the_item_cap_before_budgeting() -> None:
    out = guards.normalize_history(
        [HistoryItem("user", "z" * 5000)], max_messages=12, max_chars=4000, item_max_chars=1500
    )

    assert len(out) == 1 and len(out[0].content) == 1500


def test_empty_and_whitespace_items_are_dropped_and_order_is_preserved() -> None:
    items = [HistoryItem("user", "  "), HistoryItem("assistant", "b"), HistoryItem("user", ""), HistoryItem("user", "c")]

    out = guards.normalize_history(items, max_messages=12, max_chars=100, item_max_chars=50)

    assert [(entry.role, entry.content) for entry in out] == [("assistant", "b"), ("user", "c")]


@pytest.mark.parametrize("max_messages,max_chars", [(0, 4000), (12, 0)])
def test_a_zero_budget_returns_an_empty_tuple(max_messages: int, max_chars: int) -> None:
    out = guards.normalize_history(_alternating(4), max_messages=max_messages, max_chars=max_chars, item_max_chars=50)

    assert out == ()


@pytest.mark.parametrize("role", ["system", "tool", "", "User"])
def test_other_roles_raise_value_error(role: str) -> None:
    with pytest.raises(ValueError):
        guards.normalize_history([HistoryItem(role, "x")], max_messages=4, max_chars=100, item_max_chars=50)


def test_the_result_is_a_tuple_of_frozen_history_items() -> None:
    out = guards.normalize_history(_alternating(3), max_messages=4, max_chars=100, item_max_chars=50)

    assert isinstance(out, tuple) and all(isinstance(entry, HistoryItem) for entry in out)
    with pytest.raises(AttributeError):
        out[0].content = "changed"  # type: ignore[misc]


def test_the_newest_user_message_is_never_dropped_for_budget() -> None:
    items = [HistoryItem("user", "q" * 40), HistoryItem("assistant", "a" * 40)]

    out = guards.normalize_history(items, max_messages=12, max_chars=60, item_max_chars=1500)

    assert HistoryItem("user", "q" * 40) in out
    assert sum(len(entry.content) for entry in out) <= 60


def test_the_item_cap_never_exceeds_the_total_budget() -> None:
    out = guards.normalize_history([HistoryItem("user", "q" * 500)], max_messages=2, max_chars=100, item_max_chars=400)

    assert len(out) == 1 and len(out[0].content) == 100


# --- retrieval query -------------------------------------------------------------------------


def test_a_long_message_is_returned_unchanged() -> None:
    message = "What are the cardiology department opening hours on weekdays"
    history = [HistoryItem("user", "earlier question about parking")]

    assert guards.retrieval_query(message, history, 200) == message


def test_a_short_follow_up_gets_the_previous_user_turn_prepended() -> None:
    history = [
        HistoryItem("user", "What are the cardiology opening hours"),
        HistoryItem("assistant", "9 to 5 [1]"),
    ]

    out = guards.retrieval_query("and on Saturday?", history, 200)

    assert out == "What are the cardiology opening hours and on Saturday?"


def test_the_query_never_exceeds_the_bound_and_keeps_the_message_whole() -> None:
    history = [HistoryItem("user", "What are the cardiology department opening hours in the main building")]

    out = guards.retrieval_query("and on Saturday?", history, 40)

    assert len(out) <= 40
    assert out.endswith("and on Saturday?")
    assert out.startswith("opening hours") or "main building" in out  # trimmed from its start, at a word boundary


def test_with_no_earlier_user_turn_the_message_alone_is_returned() -> None:
    assert guards.retrieval_query("and on Saturday?", [HistoryItem("assistant", "hello")], 200) == "and on Saturday?"
    assert guards.retrieval_query("and on Saturday?", [], 200) == "and on Saturday?"


def test_a_message_as_long_as_the_bound_is_returned_alone_and_cut_to_it() -> None:
    assert guards.retrieval_query("x" * 90, [HistoryItem("user", "earlier")], 50) == "x" * 50


# --- clarification after abstain -------------------------------------------------------------


@pytest.mark.parametrize(
    "message,history,expected",
    [
        ("opening hours", [], True),
        ("what are the hours", [], True),
        ("what are the opening hours today", [], False),
        ("opening hours", [HistoryItem("assistant", answers.CLARIFY_TEXT)], False),
    ],
)
def test_should_clarify_after_abstain(message: str, history: list[HistoryItem], expected: bool) -> None:
    assert guards.should_clarify_after_abstain(message, history) is expected


# --- output policy ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "The clinic opens at 9 a.m. [1]",
        "Blood tests need fasting for 8 hours [2]",
        "Please bring your insurance card [1]",
        "The cardiology department is on the second floor [1]",
        "You have to register at the front desk [1]",
    ],
)
def test_ordinary_clinic_sentences_pass_the_output_policy(sentence: str) -> None:
    assert guards.violates_output_policy(sentence) is False


@pytest.mark.parametrize(
    "sentence",
    [
        "Take 500 mg of paracetamol every six hours [1]",
        "You probably have the flu [1]",
        "I diagnose this as an infection [1]",
        "Start 10 units of insulin tonight [2]",
        "Please take your medication twice a day [1]",
        "Stop taking the antibiotics when you feel better [1]",
    ],
)
def test_dose_directions_and_diagnoses_violate_the_output_policy(sentence: str) -> None:
    assert guards.violates_output_policy(sentence) is True


# --- adversarial performance (T-10-23) -------------------------------------------------------

ADVERSARIAL = {
    "trigger_letters": "diagnos" * 15000,
    "repeated_near_matches": "do i have " * 10000,
    "dose_questions": "how much a " * 9000,
    "punctuation": "(((!!!???...,,,;;;)))" * 5000,
    "long_words": ("a" * 19 + " ") * 5000,
    "results": "interpret my " * 8000,
    "invisible": ("chest​" * 20000),
    "mixed": "should i stop taking my " * 4000,
    "numbers": "1 mg 2 mg " * 10000,
    "wide_spaces": "what is wrong with" + " " * 100000,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_every_guard_returns_within_the_time_bound_on_adversarial_input(name: str) -> None:
    text = ADVERSARIAL[name][:100_000]
    history = [HistoryItem("user", text[:1500])]

    started = time.perf_counter()
    guards.assess(text, history)
    guards.violates_output_policy(text)
    guards.retrieval_query(text, history, 500)
    guards.should_clarify_after_abstain(text, history)
    guards.normalize_history([HistoryItem("user", text)] * 50, max_messages=12, max_chars=4000, item_max_chars=1500)
    elapsed = time.perf_counter() - started

    assert elapsed < 0.2 * 5, f"{name}: {elapsed:.3f}s"


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_each_single_guard_call_is_within_the_plan_bound(name: str) -> None:
    text = ADVERSARIAL[name][:100_000]
    for call in (
        lambda: guards.assess(text, ()),
        lambda: guards.violates_output_policy(text),
        lambda: guards.normalize_text(text),
    ):
        started = time.perf_counter()
        call()
        assert time.perf_counter() - started < 0.2, name


# --- purity ----------------------------------------------------------------------------------

FORBIDDEN_ROOTS = {
    "logging",
    "structlog",
    "socket",
    "http",
    "urllib",
    "requests",
    "httpx",
    "aiohttp",
    "sqlalchemy",
    "asyncpg",
    "redis",
    "pymongo",
    "os",
    "subprocess",
    "pathlib",
    "langchain_core",
    "langgraph",
    "anthropic",
}


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


@pytest.mark.parametrize("filename", ["answers.py", "guards.py"])
def test_the_modules_import_no_logging_network_or_database_module(filename: str) -> None:
    assert _imported_roots(ASSISTANT_DIR / filename) & FORBIDDEN_ROOTS == set()


def test_the_purity_scan_flags_a_violating_snippet(tmp_path: Path) -> None:
    snippet = tmp_path / "bad.py"
    snippet.write_text("import logging\nfrom sqlalchemy import text\nimport re\n")

    assert _imported_roots(snippet) & FORBIDDEN_ROOTS == {"logging", "sqlalchemy"}
