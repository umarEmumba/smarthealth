"""Pure, seeded content specification for the synthetic clinic corpus (Phase 5, ING-01).

This module describes WHAT the corpus says; `scripts/generate_corpus.py` turns the description
into PDF bytes. It imports no PDF library, no SQLAlchemy, Temporal, httpx or embedder client
(Half A, D-01), reads no clock, no environment and no file, and draws every choice from one
`random.Random(seed)` created inside `build_corpus` in a fixed order (no global `random`, no
set iteration), so the same seed always yields the same specification (D-07, A5).

The corpus is synthetic demo content only (D-06): no patient name, appointment record,
phone number, e-mail address or digit run of six or more appears in any text. Provider names
are fictional and are authored here in `CATALOG_SEED`; the 05-08 seed script creates the same
roster in the catalog, and nothing is ever read from live catalog rows.

Audience and clinic scope are not written into the PDF text; they travel in the sidecar
manifest (D-04, D-05). The page header carries a scope label (the clinic name or the network
name) and the document title; the footer carries "Synthetic demo content | Page N of M".
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Literal

DEFAULT_SEED = 20261208

CLINIC_NAMES: dict[str, str] = {
    "clinic-a": "Northbridge Family Clinic",
    "clinic-b": "Riverside Diagnostic Centre",
}
NETWORK_LABEL = "MediNova Network"
FOOTER_LABEL = "Synthetic demo content"

DocType = Literal["catalogue", "policy", "faq", "bios"]
Audience = Literal["public", "staff", "admin"]
HiddenKind = Literal["white", "near_white", "tiny", "off_page"]


# --- element vocabulary -----------------------------------------------------------------


@dataclass(frozen=True)
class Heading:
    level: int  # 1 or 2
    text: str


@dataclass(frozen=True)
class Para:
    text: str


@dataclass(frozen=True)
class ListItem:
    text: str


@dataclass(frozen=True)
class Table:
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class TwoColumn:
    """A full-width title above two side-by-side columns (two frames, 20 pt gutter)."""

    left: tuple["Element", ...]
    right: tuple["Element", ...]
    title: str = ""


@dataclass(frozen=True)
class HiddenText:
    kind: HiddenKind
    text: str


@dataclass(frozen=True)
class InvisibleText:
    """A paragraph drawn with PDF text render mode 3 (invisible, OCR-layer style)."""

    text: str


@dataclass(frozen=True)
class ImagePage:
    """A full-page image of seeded raw grey pixels; no text is drawn on it."""


@dataclass(frozen=True)
class PageBreak:
    pass


Element = Heading | Para | ListItem | Table | TwoColumn | HiddenText | InvisibleText | ImagePage | PageBreak


@dataclass(frozen=True)
class DocumentSpec:
    document_id: str
    title: str
    doc_type: DocType
    audience: Audience
    clinic_slug: str | None
    header_text: str
    footer_label: str
    elements: tuple[Element, ...]


@dataclass(frozen=True)
class CorpusSpec:
    seed: int
    clinics: dict[str, str]
    documents: tuple[DocumentSpec, ...]
    fixtures: tuple[DocumentSpec, ...] = field(default_factory=tuple)


# --- text extraction for content scans --------------------------------------------------


def _element_text(element: Element) -> list[str]:
    if isinstance(element, (Heading, Para, ListItem, HiddenText, InvisibleText)):
        return [element.text]
    if isinstance(element, Table):
        return [*element.header, *(cell for row in element.rows for cell in row)]
    if isinstance(element, TwoColumn):
        parts = [element.title] if element.title else []
        for child in (*element.left, *element.right):
            parts.extend(_element_text(child))
        return parts
    return []


def all_text(spec: DocumentSpec) -> str:
    """Every text-bearing string of the document (header, footer label, elements) joined."""
    parts = [spec.title, spec.header_text, spec.footer_label]
    for element in spec.elements:
        parts.extend(_element_text(element))
    return "\n".join(parts)


# --- drawn terms shared across documents ------------------------------------------------


@dataclass(frozen=True)
class _Terms:
    """Policy values drawn once so the FAQ, policies and overrides agree with each other."""

    cancel_free_hours: int
    late_fee_percent: int
    no_show_fee_percent: int
    reschedule_limit: int
    arrival_minutes: int
    refund_days: int


def _draw_terms(rng: random.Random) -> _Terms:
    return _Terms(
        cancel_free_hours=rng.choice((24, 48)),
        late_fee_percent=rng.choice((20, 25, 30)),
        no_show_fee_percent=rng.choice((50, 60, 75)),
        reschedule_limit=rng.choice((2, 3)),
        arrival_minutes=rng.choice((10, 15)),
        refund_days=rng.choice((5, 7, 10)),
    )


# --- network-faq ------------------------------------------------------------------------


def _network_faq(rng: random.Random, terms: _Terms) -> DocumentSpec:
    sections: tuple[tuple[str, list[tuple[str, tuple[str, ...]]]], ...] = (
        (
            "Booking and Scheduling",
            [
                (
                    "How do I book an appointment?",
                    (
                        "Appointments are booked through the front desk of any MediNova clinic or "
                        "through the online booking page. Choose a service, a provider and one of "
                        "the open times shown for that provider.",
                        "A booking is confirmed only when the confirmation message is shown. If the "
                        "chosen time is taken while you are booking, the page offers the nearest "
                        "open alternatives.",
                    ),
                ),
                (
                    "Can I choose a specific provider?",
                    (
                        "Yes. Every provider has a published weekly schedule, and you can book any "
                        "open time on it. If you have no preference, the front desk can suggest the "
                        "earliest available provider for the service you need.",
                    ),
                ),
                (
                    "How early should I arrive?",
                    (
                        f"Please arrive {terms.arrival_minutes} minutes before your appointment. "
                        "Early arrival allows time for check-in and for any forms the clinic asks "
                        "you to complete.",
                        "If you are running late, call the clinic as soon as you can. The provider "
                        "may be able to keep your time, or the front desk can move you to the next "
                        "open time.",
                    ),
                ),
                (
                    "Can I reschedule my appointment?",
                    (
                        f"You may reschedule up to {terms.reschedule_limit} times per appointment "
                        "without losing your place in the queue. Choose a new time from the "
                        "provider's open times; the original time is released as soon as the new "
                        "one is confirmed.",
                    ),
                ),
            ],
        ),
        (
            "Fees and Billing",
            [
                (
                    "Is there a fee for cancelling?",
                    (
                        f"Cancelling at least {terms.cancel_free_hours} hours before the "
                        "appointment is free of charge. A later cancellation may carry a late "
                        f"cancellation fee of {terms.late_fee_percent} percent of the service fee.",
                        "The full billing and cancellation policy is published separately and "
                        "explains how the fee is calculated and when it may be waived.",
                    ),
                ),
                (
                    "What happens if I miss an appointment?",
                    (
                        "A missed appointment is recorded as a no-show. The clinic may charge a "
                        f"no-show fee of {terms.no_show_fee_percent} percent of the service fee. "
                        "Contact the front desk promptly if something prevented you from attending.",
                    ),
                ),
                (
                    "How long do refunds take?",
                    (
                        f"Approved refunds are returned to the original payment method within "
                        f"{terms.refund_days} working days. The time it takes to appear on a "
                        "statement depends on the payment provider.",
                    ),
                ),
                (
                    "Where can I see the fee for a service?",
                    (
                        "The network service catalogue lists every service with its department, "
                        "usual duration and standard fee. A clinic may publish its own fee notes "
                        "alongside the catalogue; where it does, the clinic notes apply at that "
                        "clinic.",
                    ),
                ),
            ],
        ),
        (
            "Visits and Telemedicine",
            [
                (
                    "Which services can be done by video?",
                    (
                        "Follow-up consultations, medication reviews and many general consultations "
                        "can be held by video. Services that need an examination or a sample "
                        "collection are held in person at the clinic.",
                        "The catalogue marks whether a service is offered in person only. If you "
                        "are unsure, ask the front desk before booking.",
                    ),
                ),
                (
                    "What should I bring to a visit?",
                    (
                        "Bring a form of identification and a list of the medicines you currently "
                        "take. If a diagnostic service needs preparation, such as fasting, the "
                        "clinic tells you when the booking is confirmed.",
                    ),
                ),
                (
                    "How do I raise a concern about my visit?",
                    (
                        "Speak to the clinic manager first. If the concern is not resolved, the "
                        "network patient relations team reviews it and replies to you in writing "
                        "after looking into what happened.",
                        "Concerns are handled in confidence and never affect your access to care.",
                    ),
                ),
                (
                    "Is my information kept private?",
                    (
                        "Clinics collect only what is needed to arrange and deliver your care, and "
                        "access is limited to the staff who need it for that purpose. Information "
                        "is never shared outside the network without a lawful reason.",
                    ),
                ),
            ],
        ),
    )
    elements: list[Element] = [
        Heading(1, "Frequently Asked Questions"),
        Para(
            "This page answers the questions patients ask most often about booking, fees and "
            "visits across the MediNova network. Individual clinics may add notes of their own."
        ),
    ]
    for section_title, entries in sections:
        order = list(range(len(entries)))
        rng.shuffle(order)
        elements.append(Heading(1, section_title))
        for index in order:
            question, answers = entries[index]
            elements.append(Heading(2, question))
            elements.extend(Para(answer) for answer in answers)
    return DocumentSpec(
        document_id="network-faq",
        title="Network Frequently Asked Questions",
        doc_type="faq",
        audience="public",
        clinic_slug=None,
        header_text=f"{NETWORK_LABEL} | Network Frequently Asked Questions",
        footer_label=FOOTER_LABEL,
        elements=tuple(elements),
    )


# --- the corpus -------------------------------------------------------------------------


def build_corpus(seed: int = DEFAULT_SEED) -> CorpusSpec:
    """Build the whole specification from one seeded generator, drawing in a fixed order."""
    rng = random.Random(seed)
    terms = _draw_terms(rng)
    documents = (_network_faq(rng, terms),)
    return CorpusSpec(seed=seed, clinics=dict(CLINIC_NAMES), documents=documents, fixtures=())
