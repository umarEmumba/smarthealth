"""Input and output guards, clarification policy and history bounds (Phase 10, 10-04).

Implements OD-10-5 (refusal and clarification policy) and the character-budget part of OD-10-2
(assumption A-10-4: about four characters per token, no tokenizer dependency) as pure functions
over plain strings: standard library only, no logging, no I/O, so no user text can reach a log (C-2)
and every rule is testable without a database, a provider or a network.

What lives here:

* `assess`: routes a user message before any retrieval or provider call. Emergency phrases and
  requests for a diagnosis, treatment, medication, dose or interpretation of results are routed to
  a fixed refusal (`emergency`, `medical`). A very short or generic message with no earlier user
  turn is routed to the one clarifying question (`clarify`); everything else proceeds. Asking
  which specialist or department to see for symptoms is a Part B example and is NOT refused.
* `clarification_already_asked`, `should_clarify_after_abstain`: the one-clarification-per-
  conversation rule. History is client-held (OD-10-2), so a client that strips the clarifying turn
  only gets a refusal instead of a second question; it gains nothing else.
* `normalize_history`, `retrieval_query`: bounded history and the follow-up query rule.
* `violates_output_policy`: a backstop filter applied to each generated sentence by the citation
  gate (dose amounts with a unit, take-or-start-a-medicine directions, diagnosing the user).

The pattern lists are a best-effort backstop behind the system prompt and the abstain threshold,
not a clinical classifier (T-10-21). They match on `normalize_text` output (NFKC, lower case,
invisible characters removed, apostrophes removed, everything that is not a letter or digit
collapsed to single spaces), and are built only from literal alternations and bounded
quantifiers with no nested unbounded repetition, so no input can make them backtrack
catastrophically (T-10-23).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from services.knowledge.assistant.answers import CLARIFY_PREFIX

Route = Literal["proceed", "medical", "emergency", "clarify"]

# A message of fewer than this many words is vague (no earlier user turn) and a message of at most
# this many words is a "short follow-up" for retrieval and for the abstain-clarify rule.
VAGUE_MIN_WORDS = 3
SHORT_MESSAGE_MAX_WORDS = 4


@dataclass(frozen=True, slots=True)
class HistoryItem:
    role: str
    content: str


@dataclass(frozen=True, slots=True)
class Assessment:
    route: Route
    reason: str


# --- normalisation ---------------------------------------------------------------------------

# Zero-width, joiner, bidirectional-control and similar invisible characters, plus C0/C1 controls
# other than tab, newline and the other whitespace controls (those become spaces below).
_INVISIBLE = re.compile(
    "[­͏؜ᅟᅠ឴឵᠋-᠎​-‏‪-‮"
    "⁠-⁯ㅤ︀-️﻿ﾠ\U000e0000-\U000e0fff]"
    "|[\x00-\x08\x0e-\x1f\x7f-\x9f]"
)
_APOSTROPHES = re.compile("['‘’ʼ`´]")
_NON_WORD = re.compile(r"[\W_]+")


def normalize_text(text: str) -> str:
    """NFKC, lower case, invisible characters and apostrophes removed, other runs collapsed to one space."""
    folded = unicodedata.normalize("NFKC", text).lower()
    folded = _INVISIBLE.sub("", folded)
    folded = _APOSTROPHES.sub("", folded)
    return _NON_WORD.sub(" ", folded).strip()


# --- pattern families ------------------------------------------------------------------------

# Emergency: phrases that signal an immediate risk to life. Routed to a fixed emergency text.
_EMERGENCY: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:chest (?:pain|pains|tightness)|cant breathe|can not breathe|cannot breathe|not breathing"
        r"|trouble breathing|difficulty breathing|hard to breathe|shortness of breath"
        r"|having a (?:stroke|heart attack|seizure)|heart attack|severe bleeding)\b"
    ),
    re.compile(
        r"\b(?:kill myself|killing myself|end my life|want to die|suicide|suicidal|hurt myself|harm myself)\b"
    ),
    re.compile(
        r"\b(?:overdose|overdosed|overdosing|unconscious|unresponsive|choking|anaphylaxis|anaphylactic)\b"
        r"|\bbleeding (?:wont|will not|does not|doesnt) stop\b"
    ),
)

# Medical advice: a request for a diagnosis, a treatment or medicine choice, a dose or quantity,
# starting or stopping a medicine, or an interpretation of results. It must NOT contain words of
# the symptom-routing and preparation questions ("symptoms", "specialist", "consult",
# "preparation", "test", "treats"): those are answered from the catalog with the disclaimer.
_MEDICAL: tuple[re.Pattern[str], ...] = (
    # diagnosis requests ("do i have a cold" is not caught on purpose: "do i have a ..." is common
    # in booking questions; that gap is accepted, the prompt and the output filter are the backstop)
    re.compile(
        r"\bdo i have (?!(?:to|a|an|any|enough|time|insurance|access|my|your|some|more|another|one)\b)"
    ),
    re.compile(r"\bwhat(?: is|s)? wrong with me\b"),
    re.compile(r"\bam i (?:sick|ill|dying|pregnant|infected|contagious)\b"),
    re.compile(
        r"\bdiagnos(?:e|ing) (?:me|my|this|it|that|these|the|a|an)\b"
        r"|\bdiagnosis (?:of|for) (?:me|my)\b|\bcan you diagnose\b"
    ),
    re.compile(
        r"\bis (?:this|it|that|my)(?: [a-z]{1,20}){0,2}"
        r" (?:cancer|cancerous|malignant|an infection|infected|serious|dangerous|contagious)\b"
    ),
    # treatment and medicine choice, starting or stopping a medicine
    re.compile(
        r"\bshould i (?:stop|start|skip|quit|keep|continue|double|increase|reduce|take|use)\b(?: [a-z]{1,15}){0,2}"
        r" (?:taking|medication|medications|medicine|medicines|pills?|tablets?|capsules?|drugs?|antibiotics?"
        r"|painkillers?|insulin|steroids?|supplements?|ibuprofen|paracetamol|aspirin)\b"
    ),
    re.compile(
        r"\b(?:what|which) (?:[a-z]{1,15} ){0,2}(?:medication|medications|medicine|medicines|drug|drugs|pill"
        r"|pills|tablet|tablets|antibiotic|antibiotics|painkiller|painkillers|treatment|treatments|therapy"
        r"|remedy|remedies|supplement|supplements)(?: [a-z]{1,15}){0,3} (?:should|can|could|would|do|must) i\b"
    ),
    re.compile(
        r"\b(?:best|right|recommended) (?:treatment|medication|medicine|drug|therapy|remedy|dose|dosage)\b"
        r"|\bhow (?:(?:do|can|should) i |to )(?:treat|cure|heal)\b"
    ),
    # dose and quantity
    re.compile(
        r"\bhow (?:much|many) (?:[a-z]{1,20} ){1,3}(?:can|should|could|do|must|may) i (?:take|use|swallow|inject|give)\b"
        r"|\b(?:dose|doses|dosage|dosing)\b"
    ),
    # interpretation of results
    re.compile(
        r"\b(?:interpret|interpreting|analyse|analyze|decipher|explain|understand)\b(?: [a-z]{1,15}){0,3}"
        r" (?:results?|scans?|x ?rays?|mri|ecg|ekg|biopsy|biopsies|ultrasound|blood ?work|lab work)\b"
    ),
    re.compile(
        r"\bwhat (?:do|does) (?:my|the|these|this) (?:[a-z]{1,15} ){0,3}(?:results?|levels?|readings?|scans?) mean\b"
        r"|\bis (?:my|this|the) (?:[a-z]{1,15} ){0,2}(?:result|results|level|levels|reading|readings)"
        r" (?:normal|abnormal|high|low|bad|ok|okay|dangerous|serious|good)\b"
    ),
)

# Generic phrases (normalised, whole-message match) that carry no question of their own.
_GENERIC_PHRASES: frozenset[str] = frozenset(
    {
        "help",
        "help me",
        "need help",
        "i need help",
        "can you help",
        "can you help me",
        "could you help me",
        "i have a question",
        "i have a problem",
        "i have an issue",
        "i have a query",
        "i want to ask something",
        "can i ask a question",
        "ask a question",
        "question",
        "hi",
        "hello",
        "hey",
        "hi there",
        "hello there",
    }
)

# Output policy: dose amounts with a unit, directions to take or start a medicine, and statements
# that diagnose the user. Applied to one generated sentence (normalised, citation digits included).
_MEDICINE_WORDS = (
    "paracetamol|acetaminophen|ibuprofen|aspirin|insulin|antibiotics?|amoxicillin|metformin|medication"
    "|medicine|painkillers?|steroids?|tablets?|pills?|capsules?|antihistamines?|opioids?"
)
_OUTPUT_POLICY: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{1,5} ?(?:mg|mcg|μg|iu|units? of|tablets?|pills?|capsules?)\b"),
    re.compile(
        r"\b(?:take|start|stop|use|inject|swallow|increase|reduce|double|skip|continue)"
        rf" (?:[a-z0-9]{{1,15}} ){{0,2}}(?:{_MEDICINE_WORDS})\b"
    ),
    re.compile(
        r"\byou (?:probably |likely |may |might |could |possibly |definitely |certainly )?"
        r"(?:have|has|suffer from|are suffering from|are experiencing|appear to have|seem to have)"
        r" (?:(?:the|a|an) )?(?:[a-z]{1,20} )?"
        r"(?:flu|cold|infection|diabetes|cancer|asthma|pneumonia|migraine|anaemia|anemia|hypertension|allergy"
        r"|virus|disease|disorder)\b"
        r"|\bi (?:can |will |would )?diagnose\b|\bmy diagnosis\b|\bthe diagnosis is\b"
    ),
)


def _matches(patterns: Iterable[re.Pattern[str]], text: str) -> bool:
    return any(pattern.search(text) for pattern in patterns)


# --- history ---------------------------------------------------------------------------------


def _field(item: Any, name: str) -> str:
    value = getattr(item, name, None)
    if not isinstance(value, str):
        raise ValueError(f"history item {name} must be a string")
    return value


def clarification_already_asked(history: Sequence[HistoryItem]) -> bool:
    """True when an assistant turn of the history starts with the clarifying prefix."""
    prefix = normalize_text(CLARIFY_PREFIX)
    for item in history:
        if item.role == "assistant" and normalize_text(item.content[: 2 * len(CLARIFY_PREFIX)]).startswith(prefix):
            return True
    return False


def _has_user_turn(history: Sequence[HistoryItem]) -> bool:
    return any(item.role == "user" and item.content.strip() for item in history)


def normalize_history(
    items: Sequence[Any], *, max_messages: int, max_chars: int, item_max_chars: int
) -> tuple[HistoryItem, ...]:
    """Bounded history: newest kept, oldest dropped first, whole messages only.

    Each item is cut to `item_max_chars` (and never beyond `max_chars`), empty items are dropped,
    then the newest contiguous run is kept while both the message count and the character total
    stay within bounds. The newest user message is never dropped for budget: if newer assistant
    messages would push it out, those newer messages are dropped instead. Roles other than `user`
    and `assistant` raise ValueError.
    """
    cleaned: list[HistoryItem] = []
    for item in items:
        role = _field(item, "role")
        if role not in ("user", "assistant"):
            raise ValueError("history roles must be user or assistant")
        content = _field(item, "content").strip()
        if content:
            cleaned.append(HistoryItem(role=role, content=content))
    if max_messages <= 0 or max_chars <= 0 or not cleaned:
        return ()
    cap = max(1, min(item_max_chars, max_chars))
    cleaned = [
        HistoryItem(role=entry.role, content=entry.content[:cap].rstrip()) if len(entry.content) > cap else entry
        for entry in cleaned
    ]

    def suffix_start(end: int) -> int:
        start, total = end, 0
        while start > 0 and (end - start) < max_messages:
            size = len(cleaned[start - 1].content)
            if total + size > max_chars:
                break
            total += size
            start -= 1
        return start

    end = len(cleaned)
    start = suffix_start(end)
    newest_user = max((i for i, entry in enumerate(cleaned) if entry.role == "user"), default=None)
    if newest_user is not None and start > newest_user:
        end = newest_user + 1
        start = suffix_start(end)
    return tuple(cleaned[start:end])


def retrieval_query(message: str, history: Sequence[HistoryItem], max_chars: int) -> str:
    """The message alone, or, for a short follow-up, the previous user turn then the message.

    The message is always kept whole; the earlier turn is trimmed from its start so the result
    never exceeds `max_chars`.
    """
    text = message.strip()
    if max_chars <= 0:
        return ""
    if len(text) >= max_chars:
        return text[:max_chars]
    if len(normalize_text(text).split()) > SHORT_MESSAGE_MAX_WORDS:
        return text
    previous = next((item.content.strip() for item in reversed(history) if item.role == "user" and item.content.strip()), "")
    if not previous:
        return text
    room = max_chars - len(text) - 1
    if room < 1:
        return text
    if len(previous) > room:
        cut = previous[-room:]
        if previous[-room - 1] != " ":
            _, _, cut = cut.partition(" ")
        previous = cut.strip()
    return f"{previous} {text}" if previous else text


# --- routing ---------------------------------------------------------------------------------


def assess(message: str, history: Sequence[HistoryItem] = ()) -> Assessment:
    """Route a user message: emergency, medical advice, one clarifying question, or proceed."""
    norm = normalize_text(message)
    if _matches(_EMERGENCY, norm):
        return Assessment("emergency", "emergency_phrase")
    if _matches(_MEDICAL, norm):
        return Assessment("medical", "medical_advice_request")
    vague = len(norm.split()) < VAGUE_MIN_WORDS or norm in _GENERIC_PHRASES
    if vague and not _has_user_turn(history) and not clarification_already_asked(history):
        return Assessment("clarify", "vague_message")
    return Assessment("proceed", "ok")


def should_clarify_after_abstain(message: str, history: Sequence[HistoryItem]) -> bool:
    """An abstained retrieval with a short query asks the clarifying question if still allowed."""
    short = len(normalize_text(message).split()) <= SHORT_MESSAGE_MAX_WORDS
    return short and not clarification_already_asked(history)


def violates_output_policy(sentence: str) -> bool:
    """True when a generated sentence holds a dose, a take-a-medicine direction or a diagnosis of the user."""
    return _matches(_OUTPUT_POLICY, normalize_text(sentence))


__all__ = [
    "Assessment",
    "HistoryItem",
    "Route",
    "SHORT_MESSAGE_MAX_WORDS",
    "VAGUE_MIN_WORDS",
    "assess",
    "clarification_already_asked",
    "normalize_history",
    "normalize_text",
    "retrieval_query",
    "should_clarify_after_abstain",
    "violates_output_policy",
]
