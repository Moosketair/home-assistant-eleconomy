"""Keep a single non-overlapping series, never apportion an index delta to a gap."""

from bisect import bisect_right
from collections import defaultdict

from .tariff import bounds


def checked(day, points, source):
    start, end = bounds(day)
    cursor = start
    out = []
    for left, right, value in sorted(set(map(tuple, points))):
        if (not all(type(v) is int for v in (left, right, value))
                or not cursor <= left < right <= end or right-left > 3600
                or not 0 <= value <= 10**12 or source not in ("local", "enedis")):
            raise ValueError("interval")
        out.append((left, right, value, source))
        cursor = right
    return out


def _choose(candidates):
    """Maximise measured seconds, then precision, then local coverage.

    Weighted interval scheduling prevents a coarse hour and one or both of its
    half hours being counted together. No splitting or proportional estimates.
    """
    rows = sorted(candidates, key=lambda x: (x[1], x[0], x[3]))
    ends = [row[1] for row in rows]
    best = [(0, 0, 0)]
    previous = []
    for i, (left, right, _, source) in enumerate(rows):
        index = bisect_right(ends, left, 0, i)
        seconds, precision, local = best[index]
        width = right - left
        score = (seconds + width, precision - width*width, local + (width if source == "local" else 0))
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
    candidates = {(a, b, s): (a, b, v, s) for a, b, v, s in old}
    candidates.update({(a, b, s): (a, b, v, s) for a, b, v, s in new})
    chosen = _choose(candidates.values())
    # One explanatory note per overlapping hour, not a second consumption series.
    notes = {note[0]: note for note in earlier}
    groups = defaultdict(list)
    for row in candidates.values():
        groups[row[0] // 3600 * 3600].append(row)
    winners = defaultdict(set)
    for a, b, v, s in chosen:
        winners[a // 3600 * 3600].add(s)
    for hour, rows in groups.items():
        local = _choose(x for x in rows if x[3] == "local")
        remote = _choose(x for x in rows if x[3] == "enedis")
        if not any(a < d and c < b for a, b, *_ in local for c, d, *_ in remote):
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
