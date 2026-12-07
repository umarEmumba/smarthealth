"""Detect new test failures between two recorded pytest outcome files (plan 04-01, KNW-05).

    python scripts/compare_test_outcomes.py BASELINE CURRENT

Outcome file format (one block per section, written by hand from `pytest -rfE`):

    # section non-e2e: <command>
    FAILED tests/x.py::test_a - reason
    ERROR tests/y.py::test_b
    SUMMARY non-e2e: <pytest final summary line>
    # section e2e: <command>
    ...
    SUMMARY e2e: <pytest final summary line>

Exit codes:
    0  no test fails or errors now that did not fail in the baseline
    1  one or more new failures (their ids are printed)
    2  the current file is incomplete: a section or SUMMARY line the baseline
       has is missing, or a SUMMARY says "no tests ran". A crashed or empty run
       must never read as "no new failures" (T-04-44).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_HEADER_RE = re.compile(r"^# section ([^:\s]+):", re.MULTILINE)


def sections(text: str) -> dict[str, str]:
    """Map each `# section NAME:` header to the text up to the next header."""
    matches = list(_HEADER_RE.finditer(text))
    result: dict[str, str] = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        result[match.group(1)] = text[match.start() : end]
    return result


def _summary(section_text: str, name: str) -> str | None:
    prefix = f"SUMMARY {name}:"
    for line in section_text.splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :].strip()
    return None


def failed_ids(text: str) -> set[str]:
    """Collect the test id of every `FAILED ` or `ERROR ` line."""
    ids: set[str] = set()
    for line in text.splitlines():
        if line.startswith(("FAILED ", "ERROR ")):
            parts = line.split()
            if len(parts) >= 2:
                ids.add(parts[1])
    return ids


def new_failures(baseline_text: str, current_text: str) -> list[str]:
    """Sorted ids that fail or error in `current_text` but not in `baseline_text`."""
    return sorted(failed_ids(current_text) - failed_ids(baseline_text))


def _incomplete(baseline_text: str, current_text: str) -> str | None:
    base_sections = sections(baseline_text)
    cur_sections = sections(current_text)
    for name in base_sections:
        if name not in cur_sections:
            return f"missing section {name}"
        summary = _summary(cur_sections[name], name)
        if summary is None:
            return f"missing SUMMARY line in section {name}"
        if "no tests ran" in summary.lower():
            return f"section {name} reports 'no tests ran'"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("baseline")
    parser.add_argument("current")
    args = parser.parse_args(argv)
    try:
        baseline_text = Path(args.baseline).read_text(encoding="utf-8")
        current_text = Path(args.current).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"cannot read outcome file: {exc}", file=sys.stderr)
        return 2
    problem = _incomplete(baseline_text, current_text)
    if problem:
        print(f"incomplete outcome file: {problem}")
        return 2
    fresh = new_failures(baseline_text, current_text)
    if fresh:
        print("new failures:")
        for test_id in fresh:
            print(f"  {test_id}")
        return 1
    print("no new failures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
