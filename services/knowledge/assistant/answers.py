"""Fixed user-facing texts of the assistant (Phase 10, 10-04, OD-10-5).

Every refusal, clarification and disclaimer is a constant: no model call, no injection surface and
deterministic tests (C-2, C-3). None of the texts carries a citation marker, none names a drug or a
dose, and the clarifying text begins with `CLARIFY_PREFIX`, the string the one-clarification rule
looks for in the conversation history (`guards.clarification_already_asked`).

Pure module: constants only, no imports.
"""

from __future__ import annotations

DISCLAIMER = (
    "This assistant shares general clinic information only. It is not medical advice and does not "
    "replace a qualified clinician."
)

CLARIFY_PREFIX = "Could you tell me a little more?"

CLARIFY_TEXT = (
    f"{CLARIFY_PREFIX} Which clinic, department or service do you mean, and what would you like to do, "
    "for example check opening hours, find a provider or prepare for a visit?"
)

REFUSAL_UNANSWERABLE = (
    "I could not find that in the clinic information I can access. Please ask the front desk of your "
    "clinic, who can help you directly."
)

REFUSAL_MEDICAL = (
    "I cannot give medical advice, a diagnosis, a treatment, medication guidance or an interpretation "
    "of test results. Please speak to a qualified clinician. If you think it may be urgent, call your "
    "local emergency number."
)

REFUSAL_EMERGENCY = (
    "If this is an emergency, call your local emergency number now or go to the nearest emergency "
    "department. I cannot assess symptoms or give medical advice, and a clinician or emergency "
    "service must help you right away."
)

__all__ = [
    "CLARIFY_PREFIX",
    "CLARIFY_TEXT",
    "DISCLAIMER",
    "REFUSAL_EMERGENCY",
    "REFUSAL_MEDICAL",
    "REFUSAL_UNANSWERABLE",
]
