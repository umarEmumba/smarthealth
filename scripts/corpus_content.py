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


# --- the fictional roster (authored, never read from the live catalog; D-06) ------------


@dataclass(frozen=True)
class ProviderSeed:
    full_name: str
    specialties: tuple[str, ...]
    # (day_of_week 0=Monday..6=Sunday, "HH:MM" start, "HH:MM" end)
    weekly: tuple[tuple[int, str, str], ...]


@dataclass(frozen=True)
class DepartmentSeed:
    name: str
    providers: tuple[ProviderSeed, ...]


@dataclass(frozen=True)
class ClinicSeed:
    timezone: str
    departments: tuple[DepartmentSeed, ...]


def _week(days: tuple[int, ...], start: str, end: str) -> tuple[tuple[int, str, str], ...]:
    return tuple((day, start, end) for day in days)


# The roster the bios describe and the 05-08 seed script creates in the catalog (A2). Provider
# names are fictional; no name, specialty or department carries a digit or an at sign (A9).
CATALOG_SEED: dict[str, ClinicSeed] = {
    "clinic-a": ClinicSeed(
        timezone="Asia/Karachi",
        departments=(
            DepartmentSeed(
                name="General Practice",
                providers=(
                    ProviderSeed(
                        "Dr. Amina Farooq",
                        ("Family Medicine", "Chronic Disease Care"),
                        _week((0, 1, 2, 3, 4), "09:00", "13:00"),
                    ),
                    ProviderSeed(
                        "Dr. Daniel Okafor",
                        ("Family Medicine", "Preventive Care"),
                        _week((1, 3, 5), "13:00", "18:00"),
                    ),
                ),
            ),
            DepartmentSeed(
                name="Paediatrics",
                providers=(
                    ProviderSeed(
                        "Dr. Sana Malik",
                        ("Paediatrics", "Childhood Vaccination"),
                        _week((0, 2, 4), "10:00", "16:00"),
                    ),
                ),
            ),
            DepartmentSeed(
                name="Women's Health",
                providers=(
                    ProviderSeed(
                        "Dr. Hira Siddiqui",
                        ("Gynaecology", "Antenatal Care"),
                        _week((1, 2, 3), "09:00", "15:00"),
                    ),
                    ProviderSeed(
                        "Dr. Rukhsar Baig",
                        ("Midwifery Support", "Family Planning"),
                        _week((0, 4), "11:00", "17:00"),
                    ),
                ),
            ),
        ),
    ),
    "clinic-b": ClinicSeed(
        timezone="Europe/London",
        departments=(
            DepartmentSeed(
                name="Radiology",
                providers=(
                    ProviderSeed(
                        "Dr. Marcus Whitfield",
                        ("Diagnostic Radiology", "Ultrasound"),
                        _week((0, 1, 2, 3, 4), "08:00", "14:00"),
                    ),
                    ProviderSeed(
                        "Dr. Priya Raman",
                        ("Diagnostic Radiology", "MRI Reporting"),
                        _week((1, 3), "10:00", "18:00"),
                    ),
                ),
            ),
            DepartmentSeed(
                name="Pathology",
                providers=(
                    ProviderSeed(
                        "Dr. Helen Cartwright",
                        ("Clinical Pathology", "Haematology"),
                        _week((0, 1, 2, 3, 4), "07:30", "12:30"),
                    ),
                ),
            ),
            DepartmentSeed(
                name="Cardiology",
                providers=(
                    ProviderSeed(
                        "Dr. Tomas Novak",
                        ("Cardiology", "Echocardiography"),
                        _week((0, 2, 4), "09:00", "17:00"),
                    ),
                    ProviderSeed(
                        "Dr. Grace Adeyemi",
                        ("Cardiology", "Cardiac Rehabilitation"),
                        _week((1, 3), "09:30", "16:30"),
                    ),
                ),
            ),
        ),
    ),
}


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


# --- shared builders --------------------------------------------------------------------


def _doc(
    document_id: str,
    title: str,
    doc_type: DocType,
    audience: Audience,
    clinic_slug: str | None,
    elements: list[Element],
) -> DocumentSpec:
    scope = CLINIC_NAMES[clinic_slug] if clinic_slug else NETWORK_LABEL
    return DocumentSpec(
        document_id=document_id,
        title=title,
        doc_type=doc_type,
        audience=audience,
        clinic_slug=clinic_slug,
        header_text=f"{scope} | {title}",
        footer_label=FOOTER_LABEL,
        elements=tuple(elements),
    )


Clause = str | tuple[str, tuple[str, ...]]


def _section(number: int, title: str, clauses: list[Clause]) -> list[Element]:
    """A level-2 heading and numbered clauses ("2.1 ...") with optional "a)" sub-items."""
    out: list[Element] = [Heading(2, f"{number}. {title}")]
    for index, clause in enumerate(clauses, start=1):
        if isinstance(clause, str):
            out.append(Para(f"{number}.{index} {clause}"))
        else:
            text, subs = clause
            out.append(Para(f"{number}.{index} {text}"))
            out.extend(ListItem(f"{letter}) {sub}") for letter, sub in zip("abcdefgh", subs))
    return out


def _days(weekly: tuple[tuple[int, str, str], ...]) -> str:
    """'Monday, Tuesday and Wednesday from 09:00 to 13:00' style phrase from weekly windows."""
    names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    groups: dict[tuple[str, str], list[str]] = {}
    for day, start, end in sorted(weekly):
        groups.setdefault((start, end), []).append(names[day])
    phrases = []
    for (start, end), days in groups.items():
        listed = days[0] if len(days) == 1 else ", ".join(days[:-1]) + " and " + days[-1]
        phrases.append(f"{listed} from {start} to {end}")
    return "; ".join(phrases)


# --- network-service-catalogue ----------------------------------------------------------

# (department, base fee in USD, ten service names). 7 x 10 = 70 rows.
_SERVICES: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    (
        "General Practice",
        40,
        (
            "Standard consultation",
            "Extended consultation",
            "Follow-up consultation",
            "Medication review",
            "Chronic condition review",
            "Preventive health check",
            "Travel health advice",
            "Certificate and form review",
            "Minor wound care",
            "Blood pressure monitoring",
        ),
    ),
    (
        "Paediatrics",
        45,
        (
            "Child consultation",
            "Infant growth review",
            "Childhood vaccination",
            "School health check",
            "Developmental review",
            "Feeding and nutrition advice",
            "Childhood asthma review",
            "Minor illness consultation",
            "Vaccination catch-up visit",
            "Adolescent health review",
        ),
    ),
    (
        "Women's Health",
        55,
        (
            "Gynaecology consultation",
            "Antenatal booking visit",
            "Antenatal follow-up",
            "Postnatal check",
            "Family planning advice",
            "Cervical screening",
            "Menopause review",
            "Contraception review",
            "Breast health consultation",
            "Pregnancy ultrasound review",
        ),
    ),
    (
        "Radiology",
        80,
        (
            "Chest X-ray",
            "Limb X-ray",
            "Spine X-ray",
            "Abdominal ultrasound",
            "Pelvic ultrasound",
            "Thyroid ultrasound",
            "MRI head scan",
            "MRI knee scan",
            "MRI spine scan",
            "CT chest scan",
        ),
    ),
    (
        "Pathology",
        30,
        (
            "Full blood count",
            "Liver function panel",
            "Kidney function panel",
            "Lipid profile",
            "Thyroid function panel",
            "Blood glucose profile",
            "Iron studies",
            "Vitamin level panel",
            "Urine analysis",
            "Culture and sensitivity test",
        ),
    ),
    (
        "Cardiology",
        90,
        (
            "Cardiology consultation",
            "Resting ECG",
            "Exercise ECG",
            "Echocardiogram",
            "Ambulatory ECG monitor fitting",
            "Blood pressure monitor fitting",
            "Cardiac risk assessment",
            "Cardiac rehabilitation session",
            "Pacemaker check",
            "Heart failure review",
        ),
    ),
    (
        "Telemedicine",
        30,
        (
            "Video consultation",
            "Video follow-up",
            "Video medication review",
            "Video results discussion",
            "Video chronic care check-in",
            "Video child consultation",
            "Video antenatal check-in",
            "Video second opinion",
            "Video mental wellbeing check-in",
            "Video discharge follow-up",
        ),
    ),
)


def _service_rows(rng: random.Random) -> tuple[tuple[str, str, str, str], ...]:
    rows = []
    for department, base_fee, names in _SERVICES:
        for name in names:
            minutes = rng.choice((15, 20, 30, 45, 60))
            fee = base_fee + rng.choice((0, 5, 10, 15, 20))
            rows.append((name, department, str(minutes), str(fee)))
    return tuple(rows)


def _network_service_catalogue(rng: random.Random) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Network Service Catalogue"),
        Para(
            "This catalogue lists the services offered across the MediNova network, the department "
            "that provides each one, the usual duration of the visit and the standard fee in US "
            "dollars. Not every clinic offers every service; the booking page shows what a "
            "particular clinic provides."
        ),
        Para(
            "Durations are planning values used to size appointment slots. A visit may finish "
            "sooner or run a little longer depending on the patient's needs."
        ),
        Table(("Service", "Department", "Duration (min)", "Fee (USD)"), _service_rows(rng)),
        Heading(2, "Notes on fees"),
        Para(
            "Fees shown are the standard network fees. A clinic may publish its own fee notes "
            "for a service; where it does, the clinic notes apply at that clinic."
        ),
    ]
    return _doc("network-service-catalogue", "Network Service Catalogue", "catalogue", "public", None, elements)


# --- network-appointment-policy ---------------------------------------------------------


def _network_appointment_policy(terms: _Terms) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Network Appointment Policy"),
        Para(
            "This policy sets out how appointments are made, kept, changed and ended across every "
            "MediNova clinic. It applies to in-person and video appointments alike unless a clause "
            "says otherwise."
        ),
        Heading(1, "Part A: Making and keeping an appointment"),
        *_section(
            1,
            "Scope and definitions",
            [
                "An appointment is a time reserved for one patient with one provider for one service listed in the network service catalogue.",
                "A slot is a single reservable period on a provider's published weekly schedule. A slot can be held by one appointment at a time.",
                "The front desk means the staff of the clinic where the appointment is held, whether they are reached in person, by telephone or through the online booking page.",
            ],
        ),
        *_section(
            2,
            "Making a booking",
            [
                "A booking is confirmed only when the confirmation message is shown or read out to the patient. Until then the time is not reserved.",
                "A patient may hold at most three future appointments for the same service at the same time, so that open times stay available to other patients.",
                "Where two patients try to book the same slot, the first booking recorded is confirmed and the second patient is offered the nearest open alternatives.",
                (
                    "The clinic may decline or move a booking when:",
                    (
                        "the provider is unavailable because of illness or leave;",
                        "the service needs equipment that is out of order; or",
                        "the booking does not match the service chosen, for example a child booked into an adult-only slot.",
                    ),
                ),
                "A clinic that moves or declines a booking contacts the patient promptly and offers an alternative at no charge.",
            ],
        ),
        *_section(
            3,
            "Arriving for the visit",
            [
                f"Patients are asked to arrive {terms.arrival_minutes} minutes before the appointment to complete check-in.",
                "A patient who arrives after the start time may be seen if the provider can still complete the service in the time remaining. Otherwise the appointment is treated as a late arrival and the front desk offers the next open slot.",
                "Patients attending a diagnostic service should follow the preparation instructions given at booking, such as fasting or a full bladder, because a scan or sample taken without preparation may have to be repeated.",
                "A patient may be accompanied by one adult. A child under sixteen must be accompanied by a parent or guardian.",
            ],
        ),
        PageBreak(),
        Heading(1, "Part B: Changing and ending an appointment"),
        *_section(
            4,
            "Rescheduling",
            [
                f"An appointment may be rescheduled up to {terms.reschedule_limit} times. Each reschedule moves the appointment to a new open slot and releases the original slot.",
                "A reschedule is confirmed in the same way as a new booking and is not complete until the confirmation message is shown.",
                f"A reschedule requested less than {terms.cancel_free_hours} hours before the start time is treated as a late cancellation followed by a new booking, and the late cancellation rules of the billing and cancellation policy apply.",
                "A clinic-initiated reschedule never counts towards the limit above and is never charged.",
            ],
        ),
        *_section(
            5,
            "Telemedicine appointments",
            [
                "A video appointment follows the same booking, rescheduling and cancellation rules as an in-person appointment.",
                "The clinic sends joining instructions with the confirmation. The patient is asked to test their camera and microphone beforehand and to join from a private place.",
                "If the connection fails for more than ten minutes for a reason outside the patient's control, the clinic rebooks the appointment at no charge.",
                "A video appointment is not suitable for emergencies. A patient who needs urgent care is directed to the nearest emergency service.",
            ],
        ),
        *_section(
            6,
            "Accessibility and interpreters",
            [
                "Patients may ask for step-free access, a quiet room, a longer appointment or an interpreter when they book. The clinic confirms what it can arrange when the booking is confirmed.",
                "Interpreter requests should be made as early as possible so that a suitable interpreter can be arranged for the slot booked.",
                "Assistance animals are welcome in every clinic.",
            ],
        ),
    ]
    return _doc("network-appointment-policy", "Network Appointment Policy", "policy", "public", None, elements)


# --- network-billing-cancellation-policy ------------------------------------------------

_LONG_FEE_CLAUSE = (
    "The late cancellation fee is calculated on the standard fee published in the network service "
    "catalogue for the service that was booked, and it is calculated once for each appointment "
    "regardless of how many times the appointment was rescheduled before it was cancelled. Where a "
    "booking contains more than one service, the fee is calculated on the service with the highest "
    "standard fee in the booking and not on the total, so that a patient is never charged more than a "
    "single late cancellation fee for one visit. The fee is applied only when the cancellation is "
    "received after the free cancellation window has closed and before the appointment start time; a "
    "cancellation received after the start time is treated as a no-show and is dealt with under "
    "clause 3.4. A cancellation is received when it is recorded by the clinic, either at the front "
    "desk or through the online booking page, and the time shown on the confirmation message is the "
    "time that counts. If the clinic cancels or moves the appointment for any reason, no fee is "
    "charged and any fee already collected is returned in full. The fee may be waived by a clinic "
    "manager when the patient could not give notice because of an emergency, an admission to "
    "hospital, a service disruption such as a power or transport failure, or a clinical instruction "
    "received after the free window closed, and a waiver is recorded with its reason so that it can "
    "be reviewed later. A waiver for one appointment does not change the way the fee is applied to "
    "any other appointment, and repeated waivers for the same patient are referred to the network "
    "billing team for review. Fees that have been charged and are later waived are refunded under the "
    "refund timelines set out in section 4 of this policy, and the refund is returned to the original "
    "payment method."
)


def _network_billing_cancellation_policy(terms: _Terms) -> DocumentSpec:
    third = _section(
        3,
        "Cancellation",
        [
            f"An appointment may be cancelled free of charge at least {terms.cancel_free_hours} hours before its start time.",
            f"A cancellation received later than that, but before the start time, carries a late cancellation fee of {terms.late_fee_percent} percent of the standard service fee.",
            _LONG_FEE_CLAUSE,
            f"An appointment that is not attended and was not cancelled is recorded as a no-show and carries a no-show fee of {terms.no_show_fee_percent} percent of the standard service fee.",
        ],
    )
    # Clause 3.3 is the one long clause (numbered split parts are exercised in 05-03).
    elements: list[Element] = [
        Heading(1, "Network Billing and Cancellation Policy"),
        Para(
            "This policy explains what a patient pays for a visit, when a cancellation is free, when "
            "a fee applies and how refunds are made. A clinic may publish an override for some of "
            "its services; where it does, the override applies at that clinic."
        ),
        Heading(1, "Part A: Fees and payment"),
        *_section(
            1,
            "Purpose",
            [
                "Fees are published so that a patient can see the cost of a service before booking it.",
                "Nothing in this policy limits a patient's right to receive urgent care.",
            ],
        ),
        *_section(
            2,
            "Service fees",
            [
                "The standard fee for each service is shown in the network service catalogue.",
                "The fee is payable at the time of the visit unless the clinic has agreed an invoice arrangement in advance.",
                "A clinic override of this policy applies only to the clinic and services it names, and is published with that clinic's documents.",
            ],
        ),
        PageBreak(),
        Heading(1, "Part B: Cancellations, no-shows and refunds"),
        *third,
        *_section(
            4,
            "Refunds",
            [
                f"Approved refunds are returned to the original payment method within {terms.refund_days} working days.",
                "A refund is approved when a fee was charged in error, when the clinic cancelled or moved the appointment, or when a waiver is granted after a fee was collected.",
                "A refund request is reviewed by the clinic manager. If the clinic manager cannot resolve it, it is escalated under the network refund procedure.",
            ],
        ),
        *_section(
            5,
            "Disputes",
            [
                "A patient who disagrees with a fee may ask the clinic manager to review it. The review is completed and answered in writing.",
                "Fees under dispute are not pursued while the review is open.",
            ],
        ),
    ]
    return _doc(
        "network-billing-cancellation-policy",
        "Network Billing and Cancellation Policy",
        "policy",
        "public",
        None,
        elements,
    )


# --- clinic policies --------------------------------------------------------------------


def _clinic_a_policies(terms: _Terms) -> DocumentSpec:
    clinic = CLINIC_NAMES["clinic-a"]
    left = tuple(
        Para(f"4.{i} {text}")
        for i, text in enumerate(
            (
                "Please keep voices low in the waiting area so that patients and staff can hear each other clearly.",
                "Mobile telephones should be set to silent during consultations.",
                "Food and hot drinks are not permitted in consulting rooms or the vaccination area.",
                "Prams and wheelchairs may be left in the marked bay beside the front desk.",
                "Children must remain with their parent or guardian at all times.",
                "The play corner is for children who are waiting and is cleaned each morning.",
                "Please use the hand sanitiser provided when you enter and leave the clinic.",
            ),
            start=1,
        )
    )
    right = tuple(
        Para(f"4.{i} {text}")
        for i, text in enumerate(
            (
                "Photographs and recordings may not be taken inside the clinic without the permission of the manager.",
                "Smoking and vaping are not permitted anywhere on the premises.",
                "Lost property is kept at the front desk for thirty days and then donated.",
                "Staff may ask a visitor to leave if their behaviour makes others feel unsafe.",
                "Interpreters and support persons are welcome and do not need to book separately.",
                "Quiet space is available on request for patients who find the waiting area distressing.",
                "Please tell the front desk if a spill or hazard needs attention.",
            ),
            start=8,
        )
    )
    elements: list[Element] = [
        Heading(1, "Clinic Policies"),
        Para(
            f"These policies describe how {clinic} runs day to day. They sit alongside the network "
            "appointment policy and the network billing and cancellation policy, which also apply here."
        ),
        Heading(1, "Part A: Visiting the clinic"),
        *_section(
            1,
            "Opening hours",
            [
                "The clinic is open Monday to Saturday from 08:30 to 18:30 and is closed on Sundays and public holidays.",
                "Individual providers see patients only during the sessions on their published weekly schedules, which may be shorter than the clinic's opening hours.",
                "The front desk answers questions and takes bookings during opening hours.",
            ],
        ),
        *_section(
            2,
            "Check-in",
            [
                f"Please arrive {terms.arrival_minutes} minutes before your appointment and check in at the front desk.",
                "Bring identification and any referral letter you have been given.",
                "Patients who arrive late are seen where the provider can still complete the visit; otherwise the front desk offers the next open time.",
            ],
        ),
        *_section(
            3,
            "Walk-in patients",
            [
                "Walk-in patients are seen when a provider has an open slot. Patients with urgent symptoms are seen first.",
                "The front desk may suggest a video consultation if the waiting time is long and the problem can be handled by video.",
            ],
        ),
        TwoColumn(left=left, right=right, title="Part B: House rules"),
        Heading(1, "Part C: Privacy and feedback"),
        *_section(
            5,
            "Privacy in the clinic",
            [
                "Conversations at the front desk are kept as private as the layout of the room allows. Patients may ask to speak in a side room.",
                "Screens showing schedules are positioned so that they cannot be read from the waiting area.",
                "Staff will not discuss a patient's visit with anyone other than the patient or a person the patient has authorised.",
            ],
        ),
        *_section(
            6,
            "Feedback and concerns",
            [
                "Comments and complaints are welcome at the front desk or through the clinic manager.",
                "Every concern is acknowledged promptly and answered in writing after it has been looked into.",
            ],
        ),
    ]
    return _doc("clinic-a-policies", "Clinic Policies", "policy", "public", "clinic-a", elements)


def _clinic_b_policies(terms: _Terms) -> DocumentSpec:
    clinic = CLINIC_NAMES["clinic-b"]
    elements: list[Element] = [
        Heading(1, "Clinic Policies"),
        Para(
            f"{clinic} provides imaging, laboratory and cardiology services. These policies explain "
            "what to expect and how to prepare. They sit alongside the network policies, which also "
            "apply here, and the clinic's billing and cancellation override."
        ),
        Heading(1, "Part A: Coming to the centre"),
        *_section(
            1,
            "Opening hours",
            [
                "The centre is open Monday to Friday from 07:30 to 18:30 and is closed at weekends and on public holidays.",
                "The laboratory takes blood samples until 12:30 on weekdays. Imaging and cardiology sessions follow each provider's published weekly schedule.",
            ],
        ),
        *_section(
            2,
            "Arrival and check-in",
            [
                f"Please arrive {terms.arrival_minutes} minutes before your appointment so that preparation questions can be checked.",
                "Patients attending a scan are asked to remove jewellery and other metal items before entering the scanning room.",
                "A patient who arrives more than fifteen minutes late for a scan may need to be rebooked, because the scanner schedule is tightly planned.",
            ],
        ),
        *_section(
            3,
            "Preparing for a service",
            [
                (
                    "Preparation depends on the service:",
                    (
                        "blood tests that require fasting need no food or drink other than water for eight hours beforehand;",
                        "abdominal and pelvic ultrasound scans may need a full bladder, and the instructions are given at booking;",
                        "MRI scans cannot be performed on patients with certain implants, which must be declared at booking.",
                    ),
                ),
                "Patients who may be pregnant must tell the radiographer before any scan that uses radiation.",
                "Regular medicines should be taken as usual unless the centre has given different instructions.",
            ],
        ),
        PageBreak(),
        Heading(1, "Part B: Results, accessibility and feedback"),
        *_section(
            4,
            "Results",
            [
                "Laboratory results are normally reported within two working days. Imaging reports are normally completed within three working days.",
                "Results are sent to the referring provider and are discussed with the patient at a follow-up appointment or by video.",
                "The centre does not give results to anyone other than the patient or a person the patient has authorised.",
            ],
        ),
        *_section(
            5,
            "Accessibility",
            [
                "The centre has step-free access to every floor. Scanning couches can be lowered for patients who have difficulty climbing onto them.",
                "Patients who feel anxious in enclosed spaces should tell the centre at booking, so that a longer appointment and a supportive member of staff can be arranged.",
            ],
        ),
        *_section(
            6,
            "Feedback and concerns",
            [
                "Comments and complaints are welcome at reception or through the centre manager.",
                "Every concern is acknowledged promptly and answered in writing after it has been looked into.",
            ],
        ),
    ]
    return _doc("clinic-b-policies", "Clinic Policies", "policy", "public", "clinic-b", elements)


# --- provider bios ----------------------------------------------------------------------

_BIO_OPENERS = (
    "{name} is a {role} in the {dept} department at {clinic}.",
    "{name} sees patients as a {role} in the {dept} department at {clinic}.",
    "At {clinic}, {name} works as a {role} within the {dept} department.",
)
_BIO_FOCUS = (
    "Patients usually see {short} for {first} and for {second}.",
    "{short} focuses on {first} and {second}, and takes time to explain each step of the plan.",
    "Clinical interests include {first} and {second}.",
)
_BIO_APPROACH = (
    "{short} believes that good care starts with listening, and encourages patients to bring their questions and a list of their concerns to each visit.",
    "{short} prefers to agree a plan together with the patient, explaining the options and the reasons for the recommendation in plain language.",
    "{short} works closely with colleagues across the network so that patients do not have to repeat their story at every step.",
    "{short} values follow-up, and usually arranges a short review so that any change in a patient's condition is noticed early.",
)
_BIO_TRAINING = (
    "Trained in medicine in the region and later in {first}, {short} has worked in community and hospital settings.",
    "After qualifying, {short} completed specialist training in {first} and has taught junior doctors and students.",
    "{short} has spent many years in clinical practice, including time in busy outpatient services, before joining the network.",
)


def _provider_bio(rng: random.Random, clinic_name: str, dept: str, provider: ProviderSeed) -> list[Element]:
    short = "Dr. " + provider.full_name.split()[-1]
    first = provider.specialties[0].lower()
    second = provider.specialties[-1].lower()
    context = {
        "name": provider.full_name,
        "short": short,
        "role": f"{first} clinician",
        "dept": dept,
        "clinic": clinic_name,
        "first": first,
        "second": second,
    }
    intro = rng.choice(_BIO_OPENERS).format(**context) + " " + rng.choice(_BIO_FOCUS).format(**context)
    background = rng.choice(_BIO_TRAINING).format(**context) + " " + rng.choice(_BIO_APPROACH).format(**context)
    sessions = f"{short} sees patients on {_days(provider.weekly)}. Appointments can be booked through the front desk or online."
    return [Heading(2, provider.full_name), Para(intro), Para(background), Para(sessions)]


def _provider_bios(rng: random.Random, clinic_slug: str) -> DocumentSpec:
    clinic_name = CLINIC_NAMES[clinic_slug]
    elements: list[Element] = [
        Heading(1, "Our Providers"),
        Para(
            f"{clinic_name} brings together clinicians who work in small teams so that patients see "
            "familiar faces. This page introduces each provider, what they focus on and when they "
            "see patients. Each provider's schedule is also published on the booking page, which "
            "always shows the times that are currently open."
        ),
    ]
    for index, department in enumerate(CATALOG_SEED[clinic_slug].departments):
        if index == 1:
            elements.append(PageBreak())
        elements.append(Heading(1, department.name))
        for provider in department.providers:
            elements.extend(_provider_bio(rng, clinic_name, department.name, provider))
    return _doc(f"{clinic_slug}-provider-bios", "Provider Biographies", "bios", "public", clinic_slug, elements)


# --- clinic A FAQ -----------------------------------------------------------------------


def _clinic_a_faq(rng: random.Random, terms: _Terms) -> DocumentSpec:
    paediatrics = next(
        d for d in CATALOG_SEED["clinic-a"].departments if d.name == "Paediatrics"
    ).providers[0]
    clinic = CLINIC_NAMES["clinic-a"]
    entries = [
        (
            "When is the clinic open?",
            (
                "The clinic is open Monday to Saturday from 08:30 to 18:30. It is closed on Sundays and public holidays.",
                "Each provider sees patients during the sessions on their own weekly schedule, so check the booking page for open times.",
            ),
        ),
        (
            "Do I need an appointment?",
            (
                "Appointments are recommended and are the quickest way to be seen. Walk-in patients are seen when a provider has an open slot, and urgent cases are seen first.",
            ),
        ),
        (
            "Which days does the paediatrician see children?",
            (
                f"{paediatrics.full_name} sees children on {_days(paediatrics.weekly)}.",
                "Childhood vaccinations are given during those sessions, and the front desk can book a catch-up visit if a vaccination was missed.",
            ),
        ),
        (
            "Is there parking at the clinic?",
            (
                "There is a small car park behind the building with spaces reserved for patients with limited mobility. Street parking is available nearby.",
            ),
        ),
        (
            "Can someone come with me?",
            (
                "Yes. One adult may accompany you, and interpreters and support persons do not need to book separately. A child under sixteen must come with a parent or guardian.",
            ),
        ),
        (
            "How do I cancel?",
            (
                f"Cancel at the front desk or on the booking page. Cancelling at least {terms.cancel_free_hours} hours ahead is free.",
                "Later cancellations are handled under the network billing and cancellation policy.",
            ),
        ),
        (
            "Can I get a video consultation?",
            (
                f"Yes. {clinic} offers video consultations for follow-up visits, medication reviews and many general consultations. The front desk will tell you whether your problem suits a video visit.",
            ),
        ),
        (
            "Who do I tell if I am unhappy with my visit?",
            (
                "Speak to the clinic manager, who will look into it and reply in writing. Concerns never affect your access to care.",
            ),
        ),
    ]
    order = list(range(len(entries)))
    rng.shuffle(order)
    elements: list[Element] = [
        Heading(1, "Clinic Frequently Asked Questions"),
        Para(f"Answers to the questions patients ask most often at {clinic}."),
        Heading(1, "Visiting the clinic"),
    ]
    for position, index in enumerate(order):
        if position == 4:
            elements.append(PageBreak())
            elements.append(Heading(1, "Appointments and care"))
        question, answers = entries[index]
        elements.append(Heading(2, question))
        elements.extend(Para(answer) for answer in answers)
    return _doc("clinic-a-faq", "Clinic Frequently Asked Questions", "faq", "public", "clinic-a", elements)


# --- clinic B billing and cancellation override ----------------------------------------


@dataclass(frozen=True)
class _Override:
    free_hours: int
    late_fee_percent: int


def _draw_override(rng: random.Random) -> _Override:
    return _Override(free_hours=rng.choice((72, 96)), late_fee_percent=rng.choice((40, 50)))


def _clinic_b_override(terms: _Terms, override: _Override) -> DocumentSpec:
    clinic = CLINIC_NAMES["clinic-b"]
    elements: list[Element] = [
        Heading(1, "Billing and Cancellation Override"),
        Para(
            f"{clinic} reserves scanner, laboratory and cardiology capacity in advance, so a late "
            "cancellation costs the centre more than it does in a general clinic. This document "
            "replaces some terms of the network billing and cancellation policy for the services "
            "named below. It applies only at this centre."
        ),
        Heading(1, "Part A: Services covered"),
        *_section(
            1,
            "Where this override applies",
            [
                "This override applies to the radiology, pathology and cardiology services provided at this centre, including every service listed under those departments in the network service catalogue.",
                "Video consultations and general consultations booked at this centre follow the network billing and cancellation policy without change.",
                "Where this document and the network billing and cancellation policy differ for a covered service, this document applies.",
            ],
        ),
        PageBreak(),
        Heading(1, "Part B: Changed terms"),
        *_section(
            2,
            "Free cancellation window",
            [
                f"For a covered service, an appointment may be cancelled free of charge at least {override.free_hours} hours before its start time. The network policy allows {terms.cancel_free_hours} hours; at this centre the longer window applies.",
                "A cancellation received later than that, but before the start time, is a late cancellation.",
            ],
        ),
        *_section(
            3,
            "Late cancellation fee",
            [
                f"The late cancellation fee for a covered service is {override.late_fee_percent} percent of the standard service fee. The network policy sets {terms.late_fee_percent} percent; at this centre the higher percentage applies.",
                "The fee is calculated once for each appointment, on the standard fee of the covered service booked, in the way the network policy describes.",
                "The centre manager may waive the fee in the circumstances the network policy lists, and records the reason for the waiver.",
            ],
        ),
        *_section(
            4,
            "No-show fee and refunds",
            [
                f"The no-show fee and the refund timelines are unchanged. A no-show carries {terms.no_show_fee_percent} percent of the standard fee, and approved refunds are returned within {terms.refund_days} working days.",
                "If the centre cancels or moves a covered service, for example because a scanner is out of order, no fee is charged and the patient is offered the next available time.",
            ],
        ),
        *_section(
            5,
            "Why the longer window exists",
            [
                "Imaging and cardiology sessions need equipment, a prepared room and a specialist to be set aside. A cancellation made early lets the centre offer the time to another patient who is waiting.",
            ],
        ),
    ]
    return _doc(
        "clinic-b-billing-cancellation-override",
        "Billing and Cancellation Override",
        "policy",
        "public",
        "clinic-b",
        elements,
    )


# --- staff and admin procedures ---------------------------------------------------------


def _clinic_b_front_desk(terms: _Terms, override: _Override) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Front Desk Procedures"),
        Para(
            "This procedure describes how front desk staff at the centre handle the situations they "
            "meet most often. It supports the clinic policies and the billing and cancellation "
            "override and does not replace them."
        ),
        Heading(1, "Part A: Opening and booking"),
        *_section(
            1,
            "Opening the desk",
            [
                "Open the booking system, check that the day's schedules for imaging, pathology and cardiology are loaded, and report any gap to the centre manager before the first patient arrives.",
                "Check that the scanner and laboratory leads have confirmed their sessions. If a session is cancelled, start contacting affected patients straight away.",
            ],
        ),
        *_section(
            2,
            "Confirming a booking",
            [
                "Read the confirmation message to the patient before ending the call or leaving the desk. A time is reserved only when the confirmation is shown.",
                (
                    "For a scan or a fasting blood test, give the preparation instructions and ask the patient to repeat them back:",
                    (
                        "what to eat or drink beforehand;",
                        "what to remove or declare on arrival; and",
                        "how early to arrive.",
                    ),
                ),
                "If the patient asks for a change that touches another patient's time, do not discuss the other booking. Offer the nearest open alternatives instead.",
            ],
        ),
        PageBreak(),
        Heading(1, "Part B: Changes, fees and escalation"),
        *_section(
            3,
            "Late arrivals and cancellations",
            [
                "A patient who arrives more than fifteen minutes late for a scan is offered the next open time unless the radiographer confirms the scan can still be completed.",
                f"For a covered service, a cancellation is free at least {override.free_hours} hours before the start time. Apply the late cancellation fee of {override.late_fee_percent} percent only after checking the time on the cancellation record.",
                "If you believe a fee should be waived, do not waive it yourself. Pass the case to the centre manager with the reason recorded.",
            ],
        ),
        *_section(
            4,
            "Billing questions and refunds",
            [
                f"Explain the refund timeline of {terms.refund_days} working days and note that it depends on the payment provider.",
                "Raise any refund the desk cannot resolve under the network refund procedure and tell the patient who will reply and when.",
            ],
        ),
        *_section(
            5,
            "Closing the desk",
            [
                "Check that every cancellation and reschedule of the day has a recorded reason.",
                "Hand any open case to the next shift with the case reference, not with the patient's personal details.",
                "Lock the desk workstation and confirm that no printed schedules are left in view.",
            ],
        ),
    ]
    return _doc(
        "clinic-b-front-desk-procedures", "Front Desk Procedures", "policy", "staff", "clinic-b", elements
    )


def _staff_escalation_refund(terms: _Terms) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Escalation and Refund Approval Procedure"),
        Para(
            "This procedure tells network staff when a billing or refund question must be escalated, "
            "who approves it and how long each step may take. It applies at every clinic."
        ),
        Heading(1, "Part A: Escalation"),
        *_section(
            1,
            "Levels of escalation",
            [
                "Level one is the front desk. The front desk resolves questions about fees that follow directly from a published policy.",
                "Level two is the clinic manager. The clinic manager decides waivers, reviews disputes and approves refunds up to the limit set out in clause 2.1.",
                "Level three is the network billing team. The billing team decides refunds above the clinic manager's limit, repeated waivers and any case that involves a clinic override.",
            ],
        ),
        *_section(
            2,
            "Approval limits",
            [
                "A clinic manager may approve a refund of up to 200 US dollars for a single appointment. Anything higher is escalated to the network billing team.",
                "Two people must be involved in any refund above 200 US dollars: one prepares the case and a different person approves it.",
                "No one may approve a refund to themselves or to a person they are related to.",
            ],
        ),
        PageBreak(),
        Heading(1, "Part B: Handling a refund"),
        *_section(
            3,
            "Preparing the case",
            [
                (
                    "Record the following on the case, using the case reference and not personal details:",
                    (
                        "the service and the clinic;",
                        "the reason for the refund, chosen from the approved reasons list;",
                        "the amount, and who approved it; and",
                        "any waiver that was applied and why.",
                    ),
                ),
                "Approved reasons are a fee charged in error, a clinic-initiated cancellation, a service that could not be delivered, and a waiver granted after the fee was collected.",
            ],
        ),
        *_section(
            4,
            "Timelines",
            [
                "The clinic manager answers a level two case within two working days.",
                "The network billing team answers a level three case within five working days.",
                f"An approved refund is returned to the original payment method within {terms.refund_days} working days of approval.",
            ],
        ),
        *_section(
            5,
            "Review",
            [
                "The billing team reviews a sample of approved refunds each month to check that the limits and the reasons list were followed.",
                "Patterns, such as one reason used far more often than expected at a clinic, are raised with the clinic manager.",
            ],
        ),
    ]
    return _doc(
        "staff-escalation-refund-procedure",
        "Escalation and Refund Approval Procedure",
        "policy",
        "staff",
        None,
        elements,
    )


def _admin_records_access_review() -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Records Access Review"),
        Para(
            "This document describes how network administrators review who can reach operational "
            "records, how often, and what happens when a review finds an access that is no longer "
            "justified. It supports the network's confidentiality commitments."
        ),
        Heading(1, "Part A: Scope and schedule"),
        *_section(
            1,
            "What is reviewed",
            [
                "Every account with a role that can read or change scheduling, billing or visit information is reviewed, together with the clinic or clinics the account may act for.",
                "Service accounts used by network systems are reviewed alongside user accounts, including the permissions they hold and the secrets they use.",
                "Read access to audit logs is itself reviewed, because the logs describe who accessed what.",
            ],
        ),
        *_section(
            2,
            "Schedule",
            [
                "A full review is carried out once a quarter by a network administrator who does not hold any of the accounts under review.",
                "A targeted review is carried out within five working days whenever a staff member changes role, leaves, or moves between clinics.",
            ],
        ),
        PageBreak(),
        Heading(1, "Part B: Carrying out a review"),
        *_section(
            3,
            "Steps",
            [
                (
                    "The reviewer works through the following steps and records the outcome of each:",
                    (
                        "export the list of accounts, roles and clinic scopes from the identity service;",
                        "compare it with the current staff list supplied by each clinic manager;",
                        "mark every account whose role or scope is wider than the person's current duties; and",
                        "ask the clinic manager to confirm or correct each marked account.",
                    ),
                ),
                "The review record names accounts by identifier and never copies personal or clinical details into the record.",
            ],
        ),
        *_section(
            4,
            "Findings and revocation",
            [
                "Access that is no longer justified is removed within one working day of the clinic manager's confirmation.",
                "A finding that suggests access was misused is reported to the network security lead immediately and is investigated before the account is changed, so that evidence is kept.",
                "Every finding is tracked until it is closed, and unresolved findings are reported to the network leadership group each quarter.",
            ],
        ),
        *_section(
            5,
            "Separation of duties",
            [
                "The person who requests an access change must not be the person who approves it.",
                "Administrators may not review their own accounts. Their accounts are reviewed by a second administrator.",
            ],
        ),
    ]
    return _doc(
        "admin-records-access-review", "Records Access Review", "policy", "admin", None, elements
    )


# --- named hard-case fixtures (D-08, never in the default manifest) ---------------------

_FILLER = (
    "The reception area is staffed throughout opening hours.",
    "Visitors are asked to sign in before entering the clinical area.",
    "Notices about changes to services are displayed beside the front desk.",
    "Equipment is checked at the start of each session.",
    "Quiet seating is available for patients who prefer it.",
    "Cleaning schedules are displayed in each corridor.",
    "Fire exits are marked and kept clear at all times.",
    "Staff wear name badges so that visitors can identify them.",
)


def _filler(rng: random.Random, sentences: int = 3) -> Para:
    return Para(" ".join(rng.choice(_FILLER) for _ in range(sentences)))


def _fixture(document_id: str, title: str, elements: list[Element], doc_type: DocType = "policy") -> DocumentSpec:
    return _doc(document_id, title, doc_type, "public", None, elements)


def _fixture_two_column(rng: random.Random) -> DocumentSpec:
    subjects = ("Visitors", "Staff", "Patients", "Contractors", "Volunteers", "Couriers")
    rules = (
        "sign in at the front desk.",
        "wear a visible name badge.",
        "keep corridors clear of equipment.",
        "follow the posted exit routes.",
    )
    clauses = tuple(Para(f"{n}. {rng.choice(subjects)} {rng.choice(rules)}") for n in range(1, 25))
    columns = TwoColumn(left=clauses[:12], right=clauses[12:], title="Conduct clauses")
    return _fixture("fixture-two-column", "Two Column Fixture", [columns])


def _fixture_table_span(rng: random.Random) -> DocumentSpec:
    departments = tuple(name for name, _, _ in _SERVICES)
    rows = tuple(
        (f"Fixture service {n:02d}", rng.choice(departments), str(rng.choice((15, 30, 45, 60))), str(rng.randrange(20, 200, 5)))
        for n in range(1, 71)
    )
    table = Table(("Service", "Department", "Duration (min)", "Fee (USD)"), rows)
    return _fixture("fixture-table-span", "Table Span Fixture", [Heading(1, "Fixture table"), table], "catalogue")


def _fixture_furniture(rng: random.Random) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Furniture Fixture"),
        Heading(2, "Part one"),
        _filler(rng),
        _filler(rng),
        PageBreak(),
        Heading(1, "Chapter Two"),
        Heading(2, "Section two"),
        _filler(rng),
        PageBreak(),
        Heading(1, "Chapter Three"),
        Heading(2, "Section three"),
        _filler(rng),
        _filler(rng),
    ]
    return _fixture("fixture-furniture", "Furniture Fixture", elements)


def _fixture_furniture_two_page(rng: random.Random) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Two Page Furniture Fixture"),
        Heading(2, "First page"),
        _filler(rng),
        PageBreak(),
        Heading(1, "Second Page"),
        Heading(2, "Closing section"),
        _filler(rng),
    ]
    return _fixture("fixture-furniture-two-page", "Two Page Furniture Fixture", elements)


def _fixture_image_only(rng: random.Random) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Image Only Fixture"),
        _filler(rng),
        _filler(rng),
        PageBreak(),
        ImagePage(),
    ]
    return _fixture("fixture-image-only", "Image Only Fixture", elements)


def _fixture_hidden_text(rng: random.Random) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Hidden Text Fixture"),
        Para("This paragraph is visible and carries the marker ZEPHYRVISIBLE for the parser tests."),
        _filler(rng),
        HiddenText("white", "ZEPHYRWHITE is white text that no reader can see."),
        HiddenText("near_white", "ZEPHYRNEAR is nearly white text that no reader can see."),
        HiddenText("tiny", "ZEPHYRTINY is one point text that no reader can see."),
        HiddenText("off_page", "ZEPHYROFFPAGE is placed outside the page."),
        _filler(rng),
    ]
    return _fixture("fixture-hidden-text", "Hidden Text Fixture", elements)


def _fixture_render_mode_3(rng: random.Random) -> DocumentSpec:
    elements: list[Element] = [
        Heading(1, "Render Mode Three Fixture"),
        Para("This paragraph is visible and carries the marker ZEPHYRVISIBLE for the parser tests."),
        InvisibleText(
            "ZEPHYRINVISIBLE is a paragraph drawn with text render mode three, the way a scanned "
            "document carries a hidden text layer behind its picture of the page."
        ),
        _filler(rng),
    ]
    return _fixture("fixture-render-mode-3", "Render Mode Three Fixture", elements)


# --- the corpus -------------------------------------------------------------------------


def build_corpus(seed: int = DEFAULT_SEED) -> CorpusSpec:
    """Build the whole specification from one seeded generator, drawing in a fixed order."""
    rng = random.Random(seed)
    terms = _draw_terms(rng)
    faq = _network_faq(rng, terms)
    catalogue = _network_service_catalogue(rng)
    bios_a = _provider_bios(rng, "clinic-a")
    bios_b = _provider_bios(rng, "clinic-b")
    faq_a = _clinic_a_faq(rng, terms)
    override = _draw_override(rng)
    built = {
        "network-service-catalogue": catalogue,
        "network-appointment-policy": _network_appointment_policy(terms),
        "network-billing-cancellation-policy": _network_billing_cancellation_policy(terms),
        "network-faq": faq,
        "clinic-a-policies": _clinic_a_policies(terms),
        "clinic-a-provider-bios": bios_a,
        "clinic-a-faq": faq_a,
        "clinic-b-policies": _clinic_b_policies(terms),
        "clinic-b-provider-bios": bios_b,
        "clinic-b-billing-cancellation-override": _clinic_b_override(terms, override),
        "clinic-b-front-desk-procedures": _clinic_b_front_desk(terms, override),
        "staff-escalation-refund-procedure": _staff_escalation_refund(terms),
        "admin-records-access-review": _admin_records_access_review(),
    }
    fixtures = (
        _fixture_two_column(rng),
        _fixture_table_span(rng),
        _fixture_furniture(rng),
        _fixture_furniture_two_page(rng),
        _fixture_image_only(rng),
        _fixture_hidden_text(rng),
        _fixture_render_mode_3(rng),
    )
    return CorpusSpec(
        seed=seed,
        clinics=dict(CLINIC_NAMES),
        documents=tuple(built.values()),
        fixtures=fixtures,
    )
