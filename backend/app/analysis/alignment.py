"""Which parts of two recordings are the same, and where they differ.

Chromaprint gives about 8 codes per second. Two files cut from the same recording share long
runs of codes that agree on most of their 32 bits, even after re-encoding. This module finds
those runs wherever they are, then reads the gaps between them as edits:

1. Index the new file's codes by their top and bottom 16 bits. For each code of the old file,
   the lookups give candidate offsets (old position minus new position). An offset that many
   codes agree on is a stretch of shared audio.
2. Walk each candidate offset code by code and keep runs where the codes really match
   (at most 7 of 32 bits differ, with short dropouts allowed). Different speech matches by
   chance on well under 1% of codes, so a run of 2 seconds or more is not luck.
3. Chain the runs in order, choosing the set that covers the most audio without going
   backwards in either file. This is what lets the edits sit anywhere: at the start, at the
   end, or in the middle, and lets a part be cut, added or replaced.
4. Read the gaps: audio only in the old file was removed, only in the new file was added,
   in both was changed. Gaps shorter than half a second are ignored, because each code
   looks at a little over a second of sound and so blurs the edge of every edit.

Pure Python and integer maths: an hour against an hour takes well under a second when the
files share audio, and much less when they do not, because unrelated files give no offsets.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Literal

_MASK = 0xFFFFFFFF
# Seconds between codes: Chromaprint's 4096-sample frames with 2/3 overlap at 11025 Hz.
SECONDS_PER_CODE = 4096 / 3 / 11025
# Codes that differ on at most this many of 32 bits count as the same sound. The same audio
# re-encoded, or cut half a frame off, stays within 7 on 99% of codes; different speech
# lands there on about 0.3%, because similar voices give similar codes.
MAX_BIT_ERRORS = 7
# A run may carry on through this many codes in a row that do not match (about half a second).
MAX_DROPOUT = 4
# Shortest run worth trusting: about 2 seconds.
MIN_RUN = 16
# Offsets need this many agreeing lookups before they are walked.
MIN_VOTES = 6
# Most offsets walked per comparison.
MAX_OFFSETS = 48
# A 16-bit key seen more often than this in one file is silence or hum, not a landmark.
MAX_POSTINGS = 32
# Gaps shorter than this (half a second, about a word) are edge blur, not an edit.
MIN_GAP = 4

SegmentKind = Literal["same", "changed", "added", "removed"]


@dataclass(frozen=True)
class Segment:
    """A stretch of the comparison, with times in seconds in each file.

    For `added`, the old start and end are equal (the point where the audio was inserted).
    For `removed`, the new start and end are equal.
    """

    kind: SegmentKind
    old_start: float
    old_end: float
    new_start: float
    new_end: float

    def as_dict(self) -> dict[str, float | str]:
        return {
            "kind": self.kind,
            "old_start": round(self.old_start, 2),
            "old_end": round(self.old_end, 2),
            "new_start": round(self.new_start, 2),
            "new_end": round(self.new_end, 2),
        }


@dataclass(frozen=True)
class Comparison:
    """How much of two recordings is shared, and where they differ."""

    match_ratio: float  # shared audio over the average length: 0 to 1
    old_coverage: float  # share of the old file found in the new one
    new_coverage: float  # share of the new file found in the old one
    old_seconds: float
    new_seconds: float
    segments: list[Segment] = field(default_factory=list)

    @property
    def differences(self) -> list[Segment]:
        return [s for s in self.segments if s.kind != "same"]

    def as_dict(self) -> dict:
        return {
            "match_ratio": round(self.match_ratio, 3),
            "old_coverage": round(self.old_coverage, 3),
            "new_coverage": round(self.new_coverage, 3),
            "old_seconds": round(self.old_seconds, 2),
            "new_seconds": round(self.new_seconds, 2),
            "segments": [s.as_dict() for s in self.segments],
        }


@dataclass
class _Run:
    new_start: int
    new_end: int  # exclusive
    offset: int  # old position minus new position

    @property
    def old_start(self) -> int:
        return self.new_start + self.offset

    @property
    def old_end(self) -> int:
        return self.new_end + self.offset

    def __len__(self) -> int:
        return self.new_end - self.new_start


class CodeIndex:
    """The new file's codes, indexed once and compared with many old files."""

    def __init__(self, codes: list[int]) -> None:
        self.codes = [c & _MASK for c in codes]
        high: defaultdict[int, list[int]] = defaultdict(list)
        low: defaultdict[int, list[int]] = defaultdict(list)
        for i, code in enumerate(self.codes):
            high[code >> 16].append(i)
            low[code & 0xFFFF].append(i)
        self._high = {k: v for k, v in high.items() if len(v) <= MAX_POSTINGS}
        self._low = {k: v for k, v in low.items() if len(v) <= MAX_POSTINGS}

    def offsets(self, old: list[int]) -> list[int]:
        """Offsets (old position minus new position) that enough codes agree on, best first."""
        votes: Counter[int] = Counter()
        for j, code in enumerate(old):
            for i in self._high.get(code >> 16, ()):
                votes[j - i] += 1
            for i in self._low.get(code & 0xFFFF, ()):
                votes[j - i] += 1
        # Neighbouring offsets are the same alignment seen through a slightly different frame
        # boundary, so a peak also lends its votes to the offsets beside it.
        chosen: list[int] = []
        for offset, count in votes.most_common():
            if count < MIN_VOTES or len(chosen) >= MAX_OFFSETS:
                break
            if all(abs(offset - c) > 1 for c in chosen):
                chosen.append(offset)
        return chosen


def _runs_on(new: list[int], old: list[int], offset: int) -> list[_Run]:
    """Stretches where the two files match when the old one is shifted by `offset`."""
    start = max(0, -offset)
    stop = min(len(new), len(old) - offset)
    runs: list[_Run] = []
    run_start = -1
    last_good = -1
    good_count = 0
    for i in range(start, stop):
        if ((new[i] ^ old[i + offset]) & _MASK).bit_count() <= MAX_BIT_ERRORS:
            if run_start < 0:
                run_start, good_count = i, 0
            last_good = i
            good_count += 1
        elif run_start >= 0 and i - last_good > MAX_DROPOUT:
            _keep(runs, run_start, last_good + 1, good_count, offset)
            run_start = -1
    if run_start >= 0:
        _keep(runs, run_start, last_good + 1, good_count, offset)
    return runs


def _keep(runs: list[_Run], start: int, end: int, good: int, offset: int) -> None:
    if end - start >= MIN_RUN and good >= 0.6 * (end - start):
        runs.append(_Run(start, end, offset))


def _chain(runs: list[_Run]) -> list[_Run]:
    """The runs that cover the most audio while moving forwards in both files.

    Neighbouring runs may overlap by a few codes (edge blur); the overlap is trimmed after.
    """
    if not runs:
        return []
    runs = sorted(runs, key=lambda r: (r.new_start, r.old_start))
    slack = MIN_GAP
    best = [len(r) for r in runs]
    previous = [-1] * len(runs)
    for k, run in enumerate(runs):
        for p in range(k):
            before = runs[p]
            if (
                before.new_end <= run.new_start + slack
                and before.old_end <= run.old_start + slack
                and before.new_start < run.new_start
                and before.old_start < run.old_start
                and best[p] + len(run) > best[k]
            ):
                best[k] = best[p] + len(run)
                previous[k] = p
    k = max(range(len(runs)), key=best.__getitem__)
    chain: list[_Run] = []
    while k >= 0:
        chain.append(runs[k])
        k = previous[k]
    chain.reverse()

    trimmed: list[_Run] = []
    for run in chain:
        run = _Run(run.new_start, run.new_end, run.offset)
        if trimmed:
            before = trimmed[-1]
            cut = max(before.new_end - run.new_start, before.old_end - run.old_start, 0)
            run.new_start += cut
        if len(run) > 0:
            trimmed.append(run)
    return trimmed


def _segments(chain: list[_Run], n_old: int, n_new: int, old_s: float, new_s: float) -> list[Segment]:
    """Turns the chained runs into same / changed / added / removed stretches, in seconds."""
    # Scale code positions to each file's real length; the last codes are cut short by
    # Chromaprint's context window, so the very end is matched to the file's end.
    old_scale = old_s / max(n_old, 1)
    new_scale = new_s / max(n_new, 1)

    def segment(kind: SegmentKind, o0: int, o1: int, n0: int, n1: int) -> Segment:
        return Segment(kind, o0 * old_scale, o1 * old_scale, n0 * new_scale, n1 * new_scale)

    def gap(o0: int, o1: int, n0: int, n1: int) -> Segment | None:
        old_gap, new_gap = o1 - o0, n1 - n0
        if old_gap < MIN_GAP and new_gap < MIN_GAP:
            return None
        if old_gap >= MIN_GAP and new_gap >= MIN_GAP:
            return segment("changed", o0, o1, n0, n1)
        if new_gap >= MIN_GAP:
            return segment("added", o0, o0, n0, n1)
        return segment("removed", o0, o1, n0, n0)

    if not chain:
        return [segment("changed", 0, n_old, 0, n_new)]

    out: list[Segment] = []
    o, n = 0, 0
    for run in chain:
        edit = gap(o, run.old_start, n, run.new_start)
        if edit is not None:
            out.append(edit)
            out.append(segment("same", run.old_start, run.old_end, run.new_start, run.new_end))
        else:
            # A gap too small to show joins the shared stretch after it.
            out.append(segment("same", o, run.old_end, n, run.new_end))
        o, n = run.old_end, run.new_end
    tail = gap(o, n_old, n, n_new)
    if tail is not None:
        out.append(tail)
    else:
        out.append(segment("same", o, n_old, n, n_new))

    merged: list[Segment] = []
    for seg in out:
        if merged and seg.kind == "same" and merged[-1].kind == "same":
            last = merged.pop()
            seg = Segment("same", last.old_start, seg.old_end, last.new_start, seg.new_end)
        merged.append(seg)
    return merged


def compare(
    old: list[int],
    new: list[int] | CodeIndex,
    old_seconds: float | None = None,
    new_seconds: float | None = None,
) -> Comparison:
    """Compares two fingerprints. Pass a CodeIndex for `new` when comparing it with many files."""
    index = new if isinstance(new, CodeIndex) else CodeIndex(new)
    new_codes = index.codes
    old_codes = [c & _MASK for c in old]
    old_s = old_seconds if old_seconds is not None else len(old_codes) * SECONDS_PER_CODE
    new_s = new_seconds if new_seconds is not None else len(new_codes) * SECONDS_PER_CODE
    if not old_codes or not new_codes:
        return Comparison(0.0, 0.0, 0.0, old_s, new_s, [])

    runs: list[_Run] = []
    for offset in index.offsets(old_codes):
        runs.extend(_runs_on(new_codes, old_codes, offset))
    chain = _chain(runs)

    shared = sum(len(r) for r in chain)
    n_old, n_new = len(old_codes), len(new_codes)
    segments = _segments(chain, n_old, n_new, old_s, new_s) if chain else []
    return Comparison(
        match_ratio=min(1.0, 2 * shared / (n_old + n_new)),
        old_coverage=min(1.0, shared / n_old),
        new_coverage=min(1.0, shared / n_new),
        old_seconds=old_s,
        new_seconds=new_s,
        segments=segments,
    )
