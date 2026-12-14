"""The citation gate: sentence-gated release with valid-marker enforcement (Phase 10, 10-04, OD-10-4).

The model is told to end every sentence with the number of its supporting chunk in square brackets,
for example `[1]` or `[1][2]`. Streaming and "every claim is cited" are compatible only if text
reaches the client after the check, so the gate buffers the provider's deltas and releases one
complete sentence at a time:

* a sentence is released only when it holds at least one valid marker, a number from 1 to the
  count of chunks the caller was actually shown;
* markers outside that range are removed from the released text;
* a sentence with no valid marker is dropped and counted; a sentence the optional policy filter
  rejects is counted as blocked and dropped;
* the result does not depend on how the provider splits its deltas.

The guarantee is structural (every released sentence cites a chunk the caller was shown), not
semantic (the cited chunk really supports it). That limit is accepted (T-10-25) and mitigated by
the prompt, the retrieval abstain threshold and the policy filter.

Sentence segmentation is a heuristic for English prose (A-10-7). A unit ends at a newline, or at a
period, exclamation or question mark that is not part of an abbreviation (Dr, Mr, Mrs, Ms, Prof,
St, vs, etc, e.g, i.e, a.m, p.m), a decimal such as 9.30, an ellipsis or a list number such as
`1.`, once it is followed by optional closing quotes, optional marker groups, whitespace and one
more non-space character (or the end of the stream). A marker written after the full stop
(`nine. [1]`) belongs to the sentence it follows. A mis-split sentence loses its marker and is
dropped; it is never released uncited.

Work is linear: a scan index moves forward over a character list, every look-ahead is bounded by a
small constant (marker length, closing characters, spaces, terminator run), and each unit is
parsed once when it ends. No regular expression runs over the buffer. Pure module: standard
library only, no logging, no I/O.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

_TERMINATORS = ".!?"
_CLOSERS = "\"')”’»"
_SPACES = " \t"
_DIGITS = "0123456789"
_ABBREVIATIONS = frozenset({"dr", "mr", "mrs", "ms", "prof", "st", "vs", "etc", "e.g", "i.e", "a.m", "p.m"})

# Bounds that keep every look-ahead constant (and so the whole scan linear).
_MARKER_MAX = 24  # characters from "[" to "]"
_NUMBER_MAX_DIGITS = 6
_RUN_MAX = 16  # terminator characters examined as one run
_CLOSERS_MAX = 8
_SPACES_MAX = 32
_ABBREVIATION_LOOKBACK = 13
_LIST_NUMBER_LOOKBACK = 16

_WAIT = "wait"
_BOUNDARY = "boundary"
_NONE = "none"


@dataclass(frozen=True, slots=True)
class GateReport:
    released: int
    dropped: int
    blocked: int
    cited: tuple[int, ...]
    released_chars: int


def _parse_marker(seq: "str | list[str]", pos: int) -> tuple[str, int, tuple[int, ...]]:
    """Parse a marker starting at the `[` at `pos`.

    Returns ("ok", end, numbers), ("incomplete", 0, ()) when the sequence ended inside the
    grammar and the length bound is not yet reached, or ("no", 0, ()). Grammar: `[`, a number or a
    comma-separated list of numbers, `]`, with spaces and tabs allowed around the numbers.
    """
    n = len(seq)
    limit = pos + _MARKER_MAX
    i = pos + 1
    state = 0  # 0: expecting a number, 1: inside digits, 2: after a number
    digits_start = i
    numbers: list[int] = []
    while True:
        if i >= limit:
            return "no", 0, ()
        if i >= n:
            return "incomplete", 0, ()
        c = seq[i]
        if state == 0:
            if c in _SPACES:
                i += 1
            elif c in _DIGITS:
                digits_start = i
                state = 1
                i += 1
            else:
                return "no", 0, ()
        elif state == 1:
            if c in _DIGITS:
                i += 1
                if i - digits_start > _NUMBER_MAX_DIGITS:
                    return "no", 0, ()
            else:
                numbers.append(int("".join(seq[digits_start:i])))
                state = 2
        else:
            if c in _SPACES:
                i += 1
            elif c == ",":
                state = 0
                i += 1
            elif c == "]":
                return "ok", i + 1, tuple(numbers)
            else:
                return "no", 0, ()


class CitationGate:
    """Buffers provider deltas and releases cited sentences one at a time."""

    def __init__(self, allowed: int, *, sentence_filter: Callable[[str], bool] | None = None) -> None:
        self._allowed = max(0, int(allowed))
        self._filter = sentence_filter
        self._buf: list[str] = []
        self._start = 0  # index in _buf where the current unit starts
        self._i = 0  # scan index
        self._released = 0
        self._dropped = 0
        self._blocked = 0
        self._cited: set[int] = set()
        self._released_chars = 0
        self._first_segment = True
        self._finished = False

    # --- public API ---------------------------------------------------------------------------

    def feed(self, delta: str) -> list[str]:
        """Add a delta; returns the segments (whole sentences) now safe to release, possibly none."""
        if self._finished or not delta:
            return []
        self._buf.extend(delta)
        out: list[str] = []
        self._scan(out, finishing=False)
        if self._start > 0:
            del self._buf[: self._start]
            self._i -= self._start
            self._start = 0
        return out

    def finish(self) -> tuple[list[str], GateReport]:
        """End of stream: flush or drop the last partial unit by the same rule, return the report."""
        out: list[str] = []
        if not self._finished:
            self._scan(out, finishing=True)
            self._emit("".join(self._buf[self._start :]), out)
            self._buf = []
            self._start = 0
            self._i = 0
            self._finished = True
        return out, self.report

    @property
    def report(self) -> GateReport:
        return GateReport(
            released=self._released,
            dropped=self._dropped,
            blocked=self._blocked,
            cited=tuple(sorted(self._cited)),
            released_chars=self._released_chars,
        )

    # --- segmentation -------------------------------------------------------------------------

    def _scan(self, out: list[str], *, finishing: bool) -> None:
        buf = self._buf
        n = len(buf)
        i = self._i
        start = self._start
        while i < n:
            c = buf[i]
            if c == "\n":
                self._emit("".join(buf[start : i + 1]), out)
                start = i + 1
                i += 1
                continue
            if c not in _TERMINATORS:
                i += 1
                continue
            j = i
            while j + 1 < n and buf[j + 1] in _TERMINATORS and j - i < _RUN_MAX - 1:
                j += 1
            if j + 1 >= n and not finishing and j - i < _RUN_MAX - 1:
                break  # the run of terminators may continue
            if j > i and all(buf[k] == "." for k in range(i, j + 1)):
                i = j + 1  # ellipsis
                continue
            if j == i and c == ".":
                if i - 1 >= start and buf[i - 1] in _DIGITS:
                    if i + 1 >= n:
                        if not finishing:
                            break  # a decimal point needs the next character
                    elif buf[i + 1] in _DIGITS:
                        i += 1
                        continue
                if self._is_abbreviation(i, start) or self._is_list_number(i, start):
                    i += 1
                    continue
            status, end = self._confirm(j + 1, finishing)
            if status == _WAIT:
                break
            if status == _BOUNDARY:
                self._emit("".join(buf[start:end]), out)
                start = end
                i = end
                continue
            i = j + 1
        self._i = i
        self._start = start

    def _is_abbreviation(self, i: int, start: int) -> bool:
        buf = self._buf
        k = i - 1
        stop = max(start, i - _ABBREVIATION_LOOKBACK)
        while k >= stop and (buf[k].isalpha() or buf[k] == "."):
            k -= 1
        return "".join(buf[k + 1 : i]).lower().lstrip(".") in _ABBREVIATIONS

    def _is_list_number(self, i: int, start: int) -> bool:
        buf = self._buf
        k = i - 1
        digits = 0
        while k >= start and buf[k] in _DIGITS and digits <= 3:
            k -= 1
            digits += 1
        if digits == 0 or digits > 3 or k - start + 1 > _LIST_NUMBER_LOOKBACK:
            return False
        return all(buf[m] in " \t" for m in range(start, k + 1))

    def _confirm(self, pos: int, finishing: bool) -> tuple[str, int]:
        """After a terminator run ending before `pos`: is this a sentence boundary, and where does the unit end?"""
        buf = self._buf
        n = len(buf)
        p = pos
        closers = 0
        while p < n and buf[p] in _CLOSERS and closers < _CLOSERS_MAX:
            p += 1
            closers += 1
        while True:
            q = p
            spaces = 0
            while q < n and buf[q] in _SPACES and spaces < _SPACES_MAX:
                q += 1
                spaces += 1
            if q >= n:
                return (_BOUNDARY, n) if finishing else (_WAIT, 0)
            ch = buf[q]
            if ch == "[":
                status, end, _numbers = _parse_marker(buf, q)
                if status == "ok":
                    p = end
                    continue
                if status == "incomplete" and not finishing:
                    return _WAIT, 0
            if ch == "\n":
                return _BOUNDARY, q + 1
            if q > p:
                return _BOUNDARY, q
            return _NONE, 0

    # --- one unit -----------------------------------------------------------------------------

    def _emit(self, text: str, out: list[str]) -> None:
        parts: list[str] = []
        plain: list[str] = []
        valid: list[int] = []
        pos = 0
        while True:
            k = text.find("[", pos)
            if k < 0:
                break
            status, end, numbers = _parse_marker(text, k)
            if status != "ok":
                chunk = text[pos : k + 1]
                parts.append(chunk)
                plain.append(chunk)
                pos = k + 1
                continue
            segment = text[pos:k]
            parts.append(segment)
            plain.append(segment)
            good = [number for number in numbers if 1 <= number <= self._allowed]
            valid.extend(good)
            if len(good) == len(numbers):
                parts.append(text[k:end])
            elif good:
                parts.append("".join(f"[{number}]" for number in good))
            else:
                while parts:
                    stripped = parts[-1].rstrip(" \t")
                    if stripped:
                        parts[-1] = stripped
                        break
                    parts.pop()
            pos = end
        tail = text[pos:]
        parts.append(tail)
        plain.append(tail)
        plain_text = "".join(plain)
        if not any(ch.isalnum() for ch in plain_text):
            return  # whitespace, punctuation or marker-only unit: nothing to release or count
        if not valid:
            self._dropped += 1
            return
        if self._filter is not None and self._filter(plain_text.strip()):
            self._blocked += 1
            return
        segment_text = "".join(parts)
        if self._first_segment:
            segment_text = segment_text.lstrip()
            self._first_segment = False
        self._released += 1
        self._released_chars += len(segment_text)
        self._cited.update(valid)
        out.append(segment_text)


__all__ = ["CitationGate", "GateReport"]
