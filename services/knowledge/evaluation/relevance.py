"""Relevance judgement of one ranked chunk against a golden query (RET-04, D-36).

A document expectation matches on document id plus a section segment (chunk sections join the
heading path with " > "). A catalog expectation matches on the entity type recorded as the chunk
section plus the record head ("Provider: {name}, ...", "Clinic: {name}. ...").

Pure standard library: no database, HTTP or embedder import.
"""

from __future__ import annotations

from dataclasses import dataclass

from services.knowledge.golden import ExpectedDocument, ExpectedEntity, GoldenQuery

SECTION_SEPARATOR = " > "


@dataclass(frozen=True, slots=True)
class RankedItem:
    document_id: str
    ordinal: str
    section: str | None
    text: str
    score: float | None = None


def _matches_document(item: RankedItem, expected: ExpectedDocument) -> bool:
    if item.document_id != expected.document_id:
        return False
    if expected.section is None:
        return True
    if item.section is None:
        return False
    segments = [segment.strip() for segment in item.section.split(SECTION_SEPARATOR)]
    return expected.section in segments


def _matches_entity(item: RankedItem, expected: ExpectedEntity) -> bool:
    if item.section != expected.entity_type:
        return False
    head = f"{expected.entity_type.capitalize()}: {expected.entity_name}"
    if not item.text.startswith(head):
        return False
    rest = item.text[len(head) :]
    return rest[:1] in (",", ".")


def is_relevant(item: RankedItem, query: GoldenQuery) -> bool:
    """True when the item satisfies any expectation of the query."""
    for expected in query.expected:
        if isinstance(expected, ExpectedEntity):
            if _matches_entity(item, expected):
                return True
        elif _matches_document(item, expected):
            return True
    return False
