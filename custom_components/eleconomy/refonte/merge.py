"""Keep a single non-overlapping series, never apportion an index delta to a gap."""

from bisect import bisect_right
from collections import defaultdict

from .tariff import bounds

FILE_SOURCES = ("csv", "xlsx")


def checked(day, points, source):
    start, end = bounds(day)
    cursor = start
    out = []
    for left, right, value in sorted(set(map(tuple, points))):
        if (not all(type(v) is int for v in (left, right, value))
                or not cursor <= left < right <= end or right-left > 3600
                or not 0 <= value <= 10**12 or source not in ("local", "enedis", *FILE_SOURCES)):
            raise ValueError("interval")
        out.append((left, right, value, source))
        cursor = right
    return out


def _choose(candidates):
    """Prefer Enedis coverage, then finer Enedis data, then an explicit file.

    Use whole local intervals only in remaining gaps, maximising their coverage
    and resolution. A conflicting local hour cannot fill half an hour.
    """
    rows = sorted(candidates, key=lambda x: (x[1], x[0], x[3]))
    ends = [row[1] for row in rows]
    best = [(0, 0, 0, 0, 0)]
    previous = []
    for i, (left, right, _, source) in enumerate(rows):
        index = bisect_right(ends, left, 0, i)
        remote, fine, file, seconds, precision = best[index]
        width = right - left
        if source != "local":
            remote += width
            fine -= width * width
        score = (remote, fine, file + (width if source in FILE_SOURCES else 0),
                 seconds + width, precision - width*width)
        take = score > best[-1]
        previous.append(index if take else None)
        best.append(score if take else best[-1])
    i, keep = len(rows), []
    while i:
        parent = previous[i-1]
        if parent is None:
            i -= 1
        else:
            keep.append(rows[i-1])
            i = parent
    return keep[::-1]


def merge(day, existing, points, source, earlier):
    """A missing response never erases a measurement. Revisions replace exact keys."""
    new = checked(day, points, source)
    old = [tuple(row[:4]) for row in existing]
    if not new:
        return old, earlier
    candidates = {(a, b, "file" if s in FILE_SOURCES else s): (a, b, v, s)
                  for a, b, v, s in (*old, *new)}
    chosen = _choose(candidates.values())
    # One explanatory note per overlapping hour, not a second consumption series.
    notes = {note[0]: note for note in earlier}
    old_set = set(old)
    groups = defaultdict(list)
    for row in candidates.values():
        groups[row[0] // 3600 * 3600].append(row)
    winners = defaultdict(set)
    for a, b, v, s in chosen:
        winners[a // 3600 * 3600].add(s)
    for hour, rows in groups.items():
        local = _choose(x for x in rows if x[3] == "local")
        remote = _choose(x for x in rows if x[3] != "local")
        if not any(a < d and c < b for a, b, *_ in local for c, d, *_ in remote):
            # A correction from another Enedis feed can change the winner
            # after the old local detail was discarded. Never reuse its delta.
            if hour in notes and (sorted(winners[hour]) != notes[hour][1] or
                                   any(row not in old_set for row in rows)):
                notes[hour] = [hour, sorted(winners[hour]), None]
            continue
        def spans(items):
            result = []
            for a, b, *_ in items:
                if result and result[-1][1] == a:
                    result[-1][1] = b
                else:
                    result.append([a, b])
            return result
        diff = None
        if spans(local) == spans(remote):
            diff = sum(x[2] for x in local) - sum(x[2] for x in remote)
        notes[hour] = [hour, sorted(winners[hour]), diff]
    return chosen, [notes[key] for key in sorted(notes)]


def gaps(day, graph):
    left, right = bounds(day)
    missing = []
    for start, end, *_ in graph:
        if start > left:
            missing.append([left, start])
        left = end
    if left < right:
        missing.append([left, right])
    return missing
