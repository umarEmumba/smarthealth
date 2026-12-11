"""Chunker unit tests with a FAKE token counter (Phase 5, ING-03 and ING-04, D-02, D-14 to D-17, A19, A23, A26b).

The fake counts whitespace-separated words plus 2 (for [CLS] and [SEP]), so every rule is tested
without loading the real tokenizer. The real-tokenizer proofs live in test_corpus_budget.py.
"""

from __future__ import annotations

import re

import pytest

from libs.embedding import SUPPORTED_MODELS
from services.knowledge.chunking import (
    CHUNKER_VERSION,
    RECORD_ORDINAL_PATTERN,
    Chunk,
    ChunkContext,
    ChunkOverBudget,
    chunk_blocks,
    content_hash,
    is_record_ordinal,
    max_chunk_tokens,
    record_ordinal,
    slug,
)
from services.knowledge.chunking.chunker import record_chunks, record_fits, record_text
from services.knowledge.parsing import Block
from services.knowledge.records import RenderedRecord

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SPEC = SUPPORTED_MODELS[MODEL]
BUDGET = max_chunk_tokens(SPEC)


def fake(text: str) -> int:
    return len(text.split()) + 2


def ctx(doc_type: str, *, audience: str = "public", clinic_id: str | None = None, model: str = MODEL) -> ChunkContext:
    return ChunkContext(document_id="doc-1", doc_type=doc_type, audience=audience, clinic_id=clinic_id, model=model)


def heading(text: str, path: tuple[str, ...], *, page: int = 1, level: int = 2) -> Block:
    return Block("heading", text, page, path, "doc-1", level=level)


def para(text: str, path: tuple[str, ...], *, page: int = 1) -> Block:
    return Block("paragraph", text, page, path, "doc-1")


def table(path: tuple[str, ...], header: tuple[str, ...], rows: list[tuple[str, ...]], pages: list[int] | None = None) -> Block:
    pages = pages or [1] * len(rows)
    text = "\n".join(" | ".join(r) for r in (header, *rows))
    return Block("table", text, pages[0], path, "doc-1", header=header, rows=tuple(rows), row_pages=tuple(pages))


# --- policy clauses -------------------------------------------------------------------------


def test_one_chunk_per_clause_with_marker_paragraphs_and_list_items() -> None:
    path = ("Part A", "1. Scope")
    blocks = [
        heading("Part A", ("Part A",), level=1),
        heading("1. Scope", path),
        para("1.1 First clause text.", path),
        para("Continued paragraph of the first clause.", path),
        para("1.2 Second clause lists:", path),
        para("a) one item;", path),
        para("b) another item.", path),
        heading("2. Other", ("Part A", "2. Other")),
        para("2.1 Third clause.", ("Part A", "2. Other")),
    ]
    chunks = chunk_blocks(blocks, ctx("policy"), fake)

    assert [c.ordinal for c in chunks] == [
        "part-a-1-scope/clause-1-1",
        "part-a-1-scope/clause-1-2",
        "part-a-2-other/clause-2-1",
    ]
    assert chunks[0].text == "Part A > 1. Scope\n1.1 First clause text.\nContinued paragraph of the first clause."
    assert chunks[1].text == "Part A > 1. Scope\n1.2 Second clause lists:\na) one item;\nb) another item."
    assert chunks[0].section == "Part A > 1. Scope"
    assert all(c.page == 1 for c in chunks)


def test_a_heading_starts_a_new_clause_even_with_the_same_path() -> None:
    path = ("Rules",)
    blocks = [heading("Rules", path), para("1. First.", path), heading("Rules", path), para("1. Again.", path)]
    chunks = chunk_blocks(blocks, ctx("policy"), fake)
    assert [c.ordinal for c in chunks] == ["rules/clause-1", "rules/clause-1~2"]


def test_a_lettered_item_without_a_clause_opens_its_own_clause() -> None:
    path = ("Rules",)
    blocks = [heading("Rules", path), para("a) loose item.", path), para("1.1 numbered.", path)]
    chunks = chunk_blocks(blocks, ctx("policy"), fake)
    assert [c.ordinal for c in chunks] == ["rules/clause-a", "rules/clause-1-1"]


def test_unmarked_text_before_any_clause_is_prose() -> None:
    path = ("Title",)
    blocks = [heading("Title", path, level=1), para("An introduction paragraph.", path), para("1.1 A clause.", path)]
    chunks = chunk_blocks(blocks, ctx("policy"), fake)
    assert [c.ordinal for c in chunks] == ["title/para-001", "title/clause-1-1"]


def test_a_number_that_is_not_a_clause_marker_stays_in_its_paragraph() -> None:
    path = ("Rules",)
    blocks = [heading("Rules", path), para("1.1 Clause.", path), para("30 percent of the fee applies.", path)]
    chunks = chunk_blocks(blocks, ctx("policy"), fake)
    assert len(chunks) == 1 and "30 percent" in chunks[0].text


# --- over-budget clauses --------------------------------------------------------------------


def test_over_budget_clause_splits_at_sentence_boundaries_into_numbered_parts() -> None:
    path = ("Part B", "3. Cancellation")
    body = "3.3 " + " ".join(f"Sentence {i} says something quite specific about topic {i} today." for i in range(1, 41))
    chunks = chunk_blocks([heading("3. Cancellation", path), para(body, path)], ctx("policy"), fake)

    assert len(chunks) > 1
    assert [c.ordinal for c in chunks] == [f"part-b-3-cancellation/clause-3-3~p{k}" for k in range(1, len(chunks) + 1)]
    for chunk in chunks:
        assert fake(chunk.text) <= BUDGET and chunk.token_count == fake(chunk.text)
        assert chunk.text.startswith("Part B > 3. Cancellation\n3.3")
        assert chunk.text.rstrip().endswith(".")  # never ends mid-sentence
    stitched = " ".join(c.text.split("\n", 1)[1] for c in chunks)
    for i in range(1, 41):
        assert f"Sentence {i} says" in stitched


def test_a_repeated_marker_that_also_splits_gets_both_suffixes() -> None:
    path = ("Rules",)
    long_clause = "1. " + " ".join(f"Sentence {i} says something quite specific about topic {i} today." for i in range(1, 41))
    blocks = [heading("Rules", path), para("1. Short one.", path), para(long_clause, path)]
    chunks = chunk_blocks(blocks, ctx("policy"), fake)
    assert chunks[0].ordinal == "rules/clause-1"
    assert chunks[1].ordinal == "rules/clause-1~2~p1"
    assert chunks[2].ordinal == "rules/clause-1~2~p2"


# --- table rows -----------------------------------------------------------------------------


def test_table_row_is_a_self_contained_sentence_with_every_heading() -> None:
    header = ("Service", "Department", "Duration (min)", "Fee (USD)")
    rows = [("Blood panel", "Laboratory", "15", "40"), ("X-ray", "Radiology", "20", "60")]
    block = table(("Diagnostics",), header, rows, pages=[1, 2])
    chunks = chunk_blocks([heading("Diagnostics", ("Diagnostics",)), block], ctx("catalogue"), fake)

    assert [c.ordinal for c in chunks] == ["diagnostics/row-blood-panel", "diagnostics/row-x-ray"]
    assert chunks[0].text == (
        "Diagnostics\nDiagnostics: Service is Blood panel; Department is Laboratory; Duration (min) is 15; Fee (USD) is 40."
    )
    assert [c.page for c in chunks] == [1, 2]  # the row's own page


def test_duplicate_first_cells_get_the_occurrence_suffix_and_stay_distinct_from_a_look_alike() -> None:
    header = ("Service", "Fee")
    rows = [("Blood panel", "1"), ("Blood panel", "2"), ("Blood panel 2", "3")]
    chunks = chunk_blocks([table(("Diagnostics",), header, rows)], ctx("catalogue"), fake)
    assert [c.ordinal for c in chunks] == [
        "diagnostics/row-blood-panel",
        "diagnostics/row-blood-panel~2",
        "diagnostics/row-blood-panel-2",
    ]


def test_inserting_a_row_mid_table_changes_no_other_rows_key() -> None:
    header = ("Service", "Fee")
    base = [("Alpha", "1"), ("Beta", "2"), ("Gamma", "3")]
    inserted = [base[0], ("Between", "9"), *base[1:]]
    before = {c.ordinal: c.content_hash for c in chunk_blocks([table(("T",), header, base)], ctx("catalogue"), fake)}
    after = {c.ordinal: c.content_hash for c in chunk_blocks([table(("T",), header, inserted)], ctx("catalogue"), fake)}
    assert set(before) < set(after)
    assert {k: after[k] for k in before} == before
    assert set(after) - set(before) == {"t/row-between"}


# --- unique ordinals ------------------------------------------------------------------------


def test_sections_whose_slugs_collide_after_the_cut_keep_distinct_ordinals() -> None:
    long_prefix = "A" * 130
    first, second = (long_prefix + "x",), (long_prefix + "y",)
    blocks = [heading(first[0], first), para("1. One.", first), heading(second[0], second), para("1. Two.", second)]
    chunks = chunk_blocks(blocks, ctx("policy"), fake)
    assert [c.ordinal.split("/")[0] for c in chunks] == ["a" * 120, "a" * 120]
    assert len({c.ordinal for c in chunks}) == 2
    assert chunks[1].ordinal.endswith("~2")


def test_ordinals_are_unique_and_slugs_never_contain_a_tilde() -> None:
    assert "~" not in slug("a~b ~ c")
    path = ("Rules",)
    blocks = [heading("Rules", path)] + [para("1. Same marker.", path) for _ in range(5)]
    ordinals = [c.ordinal for c in chunk_blocks(blocks, ctx("policy"), fake)]
    assert ordinals == ["rules/clause-1"] + [f"rules/clause-1~{n}" for n in range(2, 6)]
    assert all("~" not in o.split("/")[0] for o in ordinals)


# --- faq ------------------------------------------------------------------------------------


def test_faq_question_and_answer_are_one_chunk_with_a_stable_number() -> None:
    cat = ("Booking",)
    blocks = [
        heading("Booking", cat, level=1),
        heading("How early?", (*cat, "How early?")),
        para("Fifteen minutes.", (*cat, "How early?")),
        para("Call if late.", (*cat, "How early?")),
        heading("Can I choose?", (*cat, "Can I choose?")),
        para("Yes.", (*cat, "Can I choose?")),
    ]
    chunks = chunk_blocks(blocks, ctx("faq"), fake)
    assert [c.ordinal for c in chunks] == ["booking/q-001", "booking/q-002"]
    assert chunks[0].text == "Booking > How early?\nFifteen minutes.\nCall if late."


# --- prose ----------------------------------------------------------------------------------


def test_bios_prose_splits_at_sentence_boundaries_only() -> None:
    path = ("Medicine", "Dr. Example")
    text = " ".join(f"Sentence {i} describes this clinician's training in some detail." for i in range(1, 61))
    chunks = chunk_blocks([heading("Dr. Example", path), para(text, path)], ctx("bios"), fake)

    assert len(chunks) > 1
    assert [c.ordinal for c in chunks] == [f"medicine-dr-example/para-{n:03d}" for n in range(1, len(chunks) + 1)]
    for chunk in chunks:
        assert fake(chunk.text) <= BUDGET
        assert chunk.text.rstrip().endswith(".")
        assert re.search(r"Sentence \d+ describes", chunk.text.split("\n", 1)[1])


def test_short_prose_section_is_one_chunk() -> None:
    path = ("Our Providers",)
    chunks = chunk_blocks([heading("Our Providers", path, level=1), para("One. Two.", path), para("Three.", path)], ctx("bios"), fake)
    assert len(chunks) == 1 and chunks[0].text == "Our Providers\nOne. Two.\nThree."


def test_unknown_doc_type_is_refused_by_id() -> None:
    with pytest.raises(ValueError) as raised:
        chunk_blocks([], ctx("minutes"), fake)
    assert "doc-1" in str(raised.value)


# --- stability and hashing (D-17) -----------------------------------------------------------


def _policy_blocks(word: str) -> list[Block]:
    path = ("Part A", "1. Scope")
    return [
        heading("1. Scope", path),
        para("1.1 The clinic opens early.", path),
        para(f"1.2 The fee is {word} dollars.", path),
        para("1.3 Bring identification.", path),
    ]


def test_a_one_word_edit_changes_one_hash_and_no_key() -> None:
    before = chunk_blocks(_policy_blocks("forty"), ctx("policy"), fake)
    after = chunk_blocks(_policy_blocks("fifty"), ctx("policy"), fake)
    assert [c.ordinal for c in before] == [c.ordinal for c in after]
    changed = [a.ordinal for b, a in zip(before, after, strict=True) if b.content_hash != a.content_hash]
    assert changed == ["part-a-1-scope/clause-1-2"]


def test_content_hash_covers_every_scope_field() -> None:
    base = content_hash("t", "v1", "m", "public", None)
    assert len(base) == 64
    assert content_hash("t", "v1", "m", "staff", None) != base
    assert content_hash("t", "v1", "m2", "public", None) != base
    assert content_hash("t", "v2", "m", "public", None) != base
    assert content_hash("t2", "v1", "m", "public", None) != base
    with_clinic = content_hash("t", "v1", "m", "public", "11111111-1111-1111-1111-111111111111")
    assert with_clinic != base
    assert content_hash("t", "v1", "m", "public", "none") != base  # a literal "none" is not "no clinic"
    assert content_hash("t", "v1", "m", "public", None) == base
    assert content_hash("t", "v1", "m", "public", None, 3) != base  # page is part of the hash (WR-02)
    assert content_hash("t", "v1", "m", "public", None, 3) != content_hash("t", "v1", "m", "public", None, 4)
    assert content_hash("t", "v1", "m", "public", None, None) == base


def test_a_paragraph_that_moves_to_another_page_changes_its_hash_not_its_key() -> None:
    """05 review WR-02: same text, same ordinal, new page must not diff as "unchanged", or a carried
    row keeps the stale provenance page."""
    path = ("Part A", "1. Scope")

    def blocks(page: int) -> list[Block]:
        return [heading("1. Scope", path), para("1.1 The clinic opens early.", path, page=page)]

    before = chunk_blocks(blocks(1), ctx("policy"), fake)
    after = chunk_blocks(blocks(2), ctx("policy"), fake)
    assert [c.ordinal for c in before] == [c.ordinal for c in after]
    assert [c.text for c in before] == [c.text for c in after]
    assert [c.page for c in before] != [c.page for c in after]
    assert all(b.content_hash != a.content_hash for b, a in zip(before, after, strict=True))


def test_audience_or_clinic_change_alone_changes_the_chunk_hash() -> None:
    blocks = _policy_blocks("forty")
    public = chunk_blocks(blocks, ctx("policy"), fake)
    staff = chunk_blocks(blocks, ctx("policy", audience="staff"), fake)
    scoped = chunk_blocks(blocks, ctx("policy", clinic_id="22222222-2222-2222-2222-222222222222"), fake)
    assert [c.text for c in public] == [c.text for c in staff] == [c.text for c in scoped]
    assert all(a.content_hash != b.content_hash for a, b in zip(public, staff, strict=True))
    assert all(a.content_hash != b.content_hash for a, b in zip(public, scoped, strict=True))
    assert all(c.chunker_version == CHUNKER_VERSION for c in public)


# --- page rule (A19, A23) -------------------------------------------------------------------


def _chunk(ordinal: str, page: int | None) -> Chunk:
    return Chunk("entity-1", ordinal, page, "provider", None, "public", MODEL, 384, CHUNKER_VERSION, "0" * 64, "t", 3)


@pytest.mark.parametrize(
    ("ordinal", "page"),
    [("record", 1), ("record-2", 1), ("clause/x", None), ("clause/x", 0), ("record-1", None), ("record-02", None), ("record-0", None)],
)
def test_chunk_rejects_page_rule_violations_with_ids_only(ordinal: str, page: int | None) -> None:
    with pytest.raises(ValueError) as raised:
        _chunk(ordinal, page)
    message = str(raised.value)
    assert "entity-1" in message and ordinal in message


def test_chunk_accepts_the_two_legal_page_shapes() -> None:
    assert _chunk("record", None).page is None
    assert _chunk("record-10", None).page is None
    assert _chunk("a/q-001", 1).page == 1


def test_is_record_ordinal_and_helper() -> None:
    assert re.fullmatch(RECORD_ORDINAL_PATTERN, "record")
    for good in ("record", "record-2", "record-10", "record-99"):
        assert is_record_ordinal(good)
    for bad in ("record-1", "record-0", "record-02", "record-", "record/x", "a/record", "record-2/x", "record\n"):
        assert not is_record_ordinal(bad)
    assert [record_ordinal(k) for k in (1, 2, 3, 10)] == ["record", "record-2", "record-3", "record-10"]
    with pytest.raises(ValueError):
        record_ordinal(0)


# --- records (ING-04, A23) ------------------------------------------------------------------


def _record(parts: tuple[str, ...]) -> RenderedRecord:
    return RenderedRecord("provider", "prov-1", "clinic-1", "Dr Example", parts)


def test_record_chunks_one_per_part_in_order() -> None:
    parts = ("Provider: Dr Example. Specialties: a.", "Provider: Dr Example. Specialties: b.", "Provider: Dr Example. Specialties: c.")
    chunks = record_chunks(_record(parts), ctx("record", clinic_id="ignored"), fake)

    assert [c.ordinal for c in chunks] == ["record", "record-2", "record-3"]
    for part, chunk in zip(parts, chunks, strict=True):
        assert chunk.page is None
        assert chunk.section == "provider"
        assert chunk.document_id == "prov-1"
        assert chunk.clinic_id == "clinic-1"  # from the record, not from the context
        assert chunk.text == record_text("provider", part) == f"provider\n{part}"
        assert chunk.token_count == fake(chunk.text)
        assert chunk.dimension == 384 and chunk.model == MODEL and chunk.chunker_version == CHUNKER_VERSION
        assert chunk.content_hash == content_hash(chunk.text, CHUNKER_VERSION, MODEL, "public", "clinic-1")


def test_a_one_part_record_is_exactly_record() -> None:
    assert [c.ordinal for c in record_chunks(_record(("only part",)), ctx("record"), fake)] == ["record"]


def test_record_chunks_names_the_part_that_is_over_budget() -> None:
    part = " ".join(["word"] * BUDGET)
    with pytest.raises(ChunkOverBudget) as raised:
        record_chunks(_record(("small", part)), ctx("record"), fake)
    assert raised.value.document_id == "prov-1" and raised.value.ordinal == "record-2"
    assert "word" not in str(raised.value)


def test_record_fits_agrees_with_record_chunks_at_the_boundary() -> None:
    fits = record_fits(SPEC, fake)
    # fake(record_text) = 1 ("provider") + words + 2
    for words in (BUDGET - 4, BUDGET - 3, BUDGET - 2, BUDGET - 1):
        part = " ".join(["w"] * words)
        accepted = True
        try:
            record_chunks(_record((part,)), ctx("record"), fake)
        except ChunkOverBudget:
            accepted = False
        assert fits("provider", part) is accepted
    assert fits("provider", " ".join(["w"] * (BUDGET - 3))) is True
    assert fits("provider", " ".join(["w"] * (BUDGET - 2))) is False
