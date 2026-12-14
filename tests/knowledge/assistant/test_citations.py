"""The citation gate: sentence-gated release, valid-marker enforcement, delta independence (10-04, OD-10-4)."""

from __future__ import annotations

import ast
import random
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from services.knowledge.assistant import citations
from services.knowledge.assistant.citations import CitationGate, GateReport
from services.knowledge.assistant.guards import violates_output_policy

SOURCE = Path(citations.__file__)
MARKER_GROUP = re.compile(r"\[\s*([0-9,\s]*?)\s*\]")


def run(
    deltas: Sequence[str], allowed: int = 2, sentence_filter: Callable[[str], bool] | None = None
) -> tuple[list[str], GateReport]:
    gate = CitationGate(allowed, sentence_filter=sentence_filter)
    released: list[str] = []
    for delta in deltas:
        released.extend(gate.feed(delta))
    tail, report = gate.finish()
    return released + tail, report


def text_of(deltas: Sequence[str] | str, allowed: int = 2, **kwargs: object) -> str:
    pieces = [deltas] if isinstance(deltas, str) else deltas
    return "".join(run(pieces, allowed, **kwargs)[0])  # type: ignore[arg-type]


# --- basic -----------------------------------------------------------------------------------


def test_two_cited_sentences_in_one_delta_are_both_released() -> None:
    released, report = run(["Opening hours are 9 to 5 [1]. Parking is free [2]."])

    assert "".join(released) == "Opening hours are 9 to 5 [1]. Parking is free [2]."
    assert report == GateReport(released=2, dropped=0, blocked=0, cited=(1, 2), released_chars=len("".join(released)))


def test_an_uncited_sentence_is_dropped_and_counted() -> None:
    released, report = run(["Opening hours are 9 to 5 [1]. The clinic is lovely. Parking is free [2]."])

    assert "".join(released) == "Opening hours are 9 to 5 [1]. Parking is free [2]."
    assert (report.released, report.dropped, report.blocked) == (2, 1, 0)


@pytest.mark.parametrize(
    "text,expected,cited",
    [
        ("It is open late [3].", "", ()),
        ("It is open late [1][3].", "It is open late [1].", (1,)),
        ("It is open late [0].", "", ()),
        ("It is open late [99].", "", ()),
        ("It is open late [1, 2].", "It is open late [1, 2].", (1, 2)),
        ("It is open late [1, 3].", "It is open late [1].", (1,)),
        ("It is open [3] late [2].", "It is open late [2].", (2,)),
        ("It is open late [ 2 ].", "It is open late [ 2 ].", (2,)),
        ("It is open late [1x].", "", ()),
        ("It is open late [].", "", ()),
        ("It is open late [1234567].", "", ()),
    ],
)
def test_invalid_markers_are_stripped_and_a_unit_with_none_valid_is_dropped(
    text: str, expected: str, cited: tuple[int, ...]
) -> None:
    released, report = run([text])

    assert "".join(released) == expected
    assert report.cited == cited


def test_a_marker_after_the_full_stop_belongs_to_the_sentence_it_follows() -> None:
    released, report = run(["It opens at nine. [1] The next one has none."])

    assert "".join(released) == "It opens at nine. [1] "
    assert (report.released, report.dropped) == (1, 1)


def test_nothing_is_released_before_the_next_character_confirms_the_boundary() -> None:
    gate = CitationGate(2)

    assert gate.feed("Opening hours are 9 to 5 [1].") == []
    assert gate.feed(" ") == []
    assert gate.feed("P") == ["Opening hours are 9 to 5 [1]. "]
    assert gate.feed("arking is free [2].") == []
    tail, report = gate.finish()
    assert tail == ["Parking is free [2]."]
    assert report.released == 2


def test_a_marker_split_across_deltas_is_read_once_complete() -> None:
    released, report = run(["Open [", "1]."])

    assert released == ["Open [1]."]
    assert report.cited == (1,)


def test_a_marker_after_a_full_stop_split_across_deltas_still_attaches() -> None:
    released, report = run(["It opens at nine. [", "1", "] Next is free [2]."])

    assert "".join(released) == "It opens at nine. [1] Next is free [2]."
    assert report.released == 2


@pytest.mark.parametrize("text", ["Parking is free [", "Parking is free [1", "Parking is free [1,", "Parking is free [1, "])
def test_a_dangling_marker_at_the_end_of_the_stream_is_not_a_marker(text: str) -> None:
    released, report = run([text])

    assert released == []
    assert (report.released, report.dropped) == (0, 1)


# --- segmentation ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Dr. Khan sees patients on Monday [1].",
        "Mr. Ali and Mrs. Noor and Ms. Rao and Prof. Lee work here [1].",
        "St. Mary clinic opens at 9.30 [2].",
        "Clinics, vs. hospitals, differ [1].",
        "Bring a card, a form, etc. and ID [1].",
        "Arrive early, e.g. at nine [1].",
        "Arrive early, i.e. before nine [1].",
        "It opens at 9 a.m. and closes at 5 p.m. daily [1].",
        "The fee is 12.50 per visit [1].",
        "Wait... then go in [1].",
        "Wait… then go in [1].",
    ],
)
def test_abbreviations_decimals_and_ellipses_do_not_end_a_sentence(text: str) -> None:
    released, report = run([text + " "])

    assert released == [text + " "]
    assert (report.released, report.dropped) == (1, 0)


def test_dr_khan_is_one_released_sentence_among_others() -> None:
    gate = CitationGate(2)
    segments = gate.feed("Dr. Khan sees patients on Monday [1]. Parking is free [2]. ")

    assert segments == ["Dr. Khan sees patients on Monday [1]. "]


def test_a_newline_always_ends_a_unit_so_bullets_are_released_line_by_line() -> None:
    released, report = run(["- Monday to Friday [1]\n- Saturday closed [2]\n"])

    assert released == ["- Monday to Friday [1]\n", "- Saturday closed [2]\n"]
    assert (report.released, report.dropped) == (2, 0)


def test_a_numbered_list_item_keeps_its_number() -> None:
    released, _ = run(["1. Monday to Friday [1]\n2. Saturday closed [2]\n"])

    assert released == ["1. Monday to Friday [1]\n", "2. Saturday closed [2]\n"]


def test_questions_and_exclamations_end_sentences() -> None:
    released, report = run(["Is it open [1]? Yes, it is open [1]! Please come [2]."])

    assert "".join(released) == "Is it open [1]? Yes, it is open [1]! Please come [2]."
    assert report.released == 3


def test_closing_quotes_and_brackets_stay_with_their_sentence() -> None:
    released, _ = run(['She said "it is open [1]." Then she left [2]. '])

    assert released == ['She said "it is open [1]." ', "Then she left [2]. "]


def test_the_first_released_segment_loses_its_leading_whitespace_and_later_ones_keep_their_trailing_space() -> None:
    released, _ = run(["   First is true [1].  Second is true [2]. "])

    assert released == ["First is true [1].  ", "Second is true [2]. "]


def test_whitespace_and_marker_only_units_are_ignored_not_counted() -> None:
    released, report = run(["First is true [1].\n\n[2]\n   \nSecond is true [2]."])

    assert "".join(released) == "First is true [1].\nSecond is true [2]."
    assert report.dropped == 0


# --- end of stream ---------------------------------------------------------------------------


def test_the_last_unit_without_terminal_punctuation_is_flushed_when_cited() -> None:
    released, report = run(["First is true [1]. Second is true [2]"])

    assert "".join(released) == "First is true [1]. Second is true [2]"
    assert report.released == 2


def test_the_last_unit_without_a_marker_is_dropped() -> None:
    released, report = run(["First is true [1]. Second one has no marker"])

    assert "".join(released) == "First is true [1]. "
    assert (report.released, report.dropped) == (1, 1)


def test_an_empty_stream_returns_nothing_and_a_zero_report() -> None:
    gate = CitationGate(3)

    assert gate.feed("") == []
    assert gate.finish() == ([], GateReport(0, 0, 0, (), 0))


def test_finish_is_idempotent_and_feeding_after_it_is_ignored() -> None:
    gate = CitationGate(2)
    gate.feed("Open [1]")
    first = gate.finish()

    assert first[0] == ["Open [1]"]
    assert gate.feed("More [2].") == []
    assert gate.finish() == ([], first[1])


def test_allowed_zero_drops_everything() -> None:
    released, report = run(["Open [1]. Free [2]."], allowed=0)

    assert released == []
    assert (report.released, report.dropped) == (0, 2)


# --- policy filter ---------------------------------------------------------------------------


def test_the_policy_filter_blocks_a_cited_sentence_and_counts_it_as_blocked() -> None:
    released, report = run(
        ["Take 500 mg every six hours [1]. The clinic opens at nine [2]."], sentence_filter=violates_output_policy
    )

    assert "".join(released) == "The clinic opens at nine [2]."
    assert (report.released, report.dropped, report.blocked) == (1, 0, 1)
    assert report.cited == (2,)


def test_the_filter_sees_the_sentence_without_its_markers_and_never_an_uncited_one() -> None:
    seen: list[str] = []

    def spy(sentence: str) -> bool:
        seen.append(sentence)
        return False

    run(["Open at nine [1][3]. No marker here. "], sentence_filter=spy)

    assert seen == ["Open at nine ."]


# --- delta independence ----------------------------------------------------------------------

CORPUS = (
    "Opening hours are 9 to 5 [1]. Dr. Khan sees patients on Monday [1][3]. The clinic is lovely. "
    "It opens at nine. [2] Fees start at 12.50 [1, 2]. Wait... then go in [2].\n"
    '- Monday to Friday [1]\n- Saturday closed [9]\n1. First step [2]\nShe said "come in [1]." Done! '
    "Is it open [2]? It opens at 9 a.m. and closes at 5 p.m. [1]. Trailing sentence [2]"
)


def _random_splits(text: str, rng: random.Random) -> list[str]:
    cuts = sorted(rng.sample(range(1, len(text)), rng.randint(1, min(40, len(text) - 1))))
    return [text[a:b] for a, b in zip([0, *cuts], [*cuts, len(text)])]


def test_the_same_text_as_one_delta_single_characters_or_random_splits_gives_the_same_result() -> None:
    whole = run([CORPUS])
    assert run(list(CORPUS)) == whole
    rng = random.Random(20261214)
    for _ in range(200):
        assert run(_random_splits(CORPUS, rng)) == whole


def test_the_corpus_result_is_the_expected_one() -> None:
    released, report = run([CORPUS])

    assert released[0] == "Opening hours are 9 to 5 [1]. "
    assert "Dr. Khan sees patients on Monday [1]. " in released
    assert "The clinic is lovely. " not in released
    assert "- Saturday closed [9]\n" not in released
    assert (report.dropped, report.blocked) == (3, 0)  # lovely, [9] bullet, Done!
    assert report.cited == (1, 2)


# --- the safety property ---------------------------------------------------------------------

BANK = (
    "The clinic opens at nine",
    "Parking is free on weekdays",
    "Bring your insurance card",
    "The cardiology department is on the second floor",
    "Blood tests need fasting",
    "The pharmacy is closed on Sunday",
    "Visitors are welcome after noon",
)


def _marker_numbers(text: str) -> list[int]:
    numbers: list[int] = []
    for group in MARKER_GROUP.findall(text):
        numbers.extend(int(part) for part in group.split(",") if part.strip().isdigit())
    return numbers


def assert_safe(segments: Sequence[str], allowed: int) -> None:
    """Every released segment holds a valid marker and no marker is outside 1..allowed."""
    for segment in segments:
        numbers = _marker_numbers(segment)
        assert numbers, f"released a segment with no marker: {segment!r}"
        assert all(1 <= number <= allowed for number in numbers), f"out-of-range marker in {segment!r}"
    joined = "".join(segments)
    for sentence in re.split(r"(?<=[.!?])\s+|\n", joined):
        if sentence.strip():
            assert _marker_numbers(sentence), f"sentence without a valid marker: {sentence!r}"


def _random_model_text(rng: random.Random) -> str:
    pieces: list[str] = []
    for _ in range(rng.randint(1, 12)):
        sentence = rng.choice(BANK)
        roll = rng.random()
        if roll < 0.25:
            marker = ""
        elif roll < 0.5:
            marker = f" [{rng.choice([0, 4, 7, 99])}]"
        elif roll < 0.75:
            marker = f" [{rng.randint(1, 3)}]"
        else:
            marker = f" [{rng.randint(1, 3)}][{rng.choice([0, 1, 2, 3, 9])}]"
        end = rng.choice([".", ".", "!", "?"])
        separator = rng.choice([" ", " ", "  ", "\n"])
        pieces.append(sentence + marker + end + separator)
    return "".join(pieces).rstrip(" ")


def test_random_model_like_text_never_releases_an_uncited_sentence_or_an_out_of_range_marker() -> None:
    rng = random.Random(7)
    for _ in range(300):
        text = _random_model_text(rng)
        allowed = rng.randint(1, 3)
        released, report = run(_random_splits(text, rng) if len(text) > 2 else [text], allowed)
        assert_safe(released, allowed)
        assert report.released == len(released)
        assert set(report.cited) == set(_marker_numbers("".join(released)))


def test_the_released_text_and_the_reported_cited_numbers_agree() -> None:
    released, report = run([CORPUS], allowed=2)

    assert set(report.cited) == set(_marker_numbers("".join(released)))
    assert report.released_chars == sum(len(segment) for segment in released)


def test_the_safety_helper_is_not_vacuous() -> None:
    class ReleaseEverything:
        """A hand-written bad gate: releases every sentence, cited or not, markers untouched."""

        def run(self, text: str) -> list[str]:
            return [part for part in re.split(r"(?<=[.!?])(?=\s)", text) if part.strip()]

    bad = ReleaseEverything().run("Opening hours are 9 to 5 [1]. The clinic is lovely. It is open [7].")

    with pytest.raises(AssertionError):
        assert_safe(bad, 2)
    assert_safe(run(["Opening hours are 9 to 5 [1]. The clinic is lovely. It is open [7]."])[0], 2)


# --- performance (T-10-23) -------------------------------------------------------------------


def test_a_200k_character_sentence_fed_one_character_at_a_time_finishes_quickly() -> None:
    text = ("word " * 40000)[:199_000] + " end [1]"
    gate = CitationGate(2)

    started = time.perf_counter()
    for char in text:
        gate.feed(char)
    released, report = gate.finish()
    elapsed = time.perf_counter() - started

    assert report.released == 1 and len(released) == 1
    assert elapsed < 5, f"{elapsed:.2f}s"


@pytest.mark.parametrize(
    "unit",
    ["Open [1]. ", "a. ", "[" * 7, "..!?", "1. ", "x" + " " * 40 + ".", "[1" + " " * 30],
)
def test_adversarial_repeated_input_is_linear(unit: str) -> None:
    text = unit * (200_000 // len(unit))
    started = time.perf_counter()
    gate = CitationGate(2, sentence_filter=violates_output_policy)
    gate.feed(text)
    gate.finish()
    assert time.perf_counter() - started < 5

    gate = CitationGate(2)
    started = time.perf_counter()
    for chunk in (text[i : i + 7] for i in range(0, len(text), 7)):
        gate.feed(chunk)
    gate.finish()
    assert time.perf_counter() - started < 5


# --- purity ----------------------------------------------------------------------------------

FORBIDDEN_ROOTS = {"logging", "structlog", "socket", "http", "urllib", "requests", "httpx", "sqlalchemy", "os", "pathlib"}


def _imported_roots(path: Path) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_the_module_imports_no_logging_or_io_module() -> None:
    assert _imported_roots(SOURCE) & FORBIDDEN_ROOTS == set()


def test_the_purity_scan_flags_a_violating_snippet(tmp_path: Path) -> None:
    snippet = tmp_path / "bad.py"
    snippet.write_text("import logging\nimport os\nimport re\n")

    assert _imported_roots(snippet) & FORBIDDEN_ROOTS == {"logging", "os"}
