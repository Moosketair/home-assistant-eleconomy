"""Coarse evidence: only whole disjoint cells may supplement an aggregate."""

from decimal import Decimal
from hashlib import sha256

from .model import Profile, Span, ZERO


def union(ranges):
    result = []
    for left, right in sorted(ranges):
        if result and left <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], right))
        else:
            result.append((left, right))
    return result


def overlaps(left, right, ranges):
    return any(left < b and a < right for a, b in ranges)


def recorder_prefix(cells, until):
    profile = Profile()
    prefix = []
    for left, right, value in cells:
        if right > until:
            break
        prefix.append((left, right, value))
        profile.add(Span(left, right, Decimal(value)))
    return profile, prefix


def recorder_prefix_digest(cells):
    """Witness equality of the native deltas without retaining those deltas."""
    digest = sha256()
    for left, right, value in cells:
        numerator, denominator = Decimal(value).as_integer_ratio()
        digest.update(f"{left}:{right}:{numerator}/{denominator}\n".encode("ascii"))
    return digest.hexdigest()


def recorder_before_live(profile, native, until):
    """Return the same Recorder subset for publication and retention."""
    if not profile.ranges or until is None:
        return None, False
    if profile.ranges[-1][1] <= until:
        return profile, False
    if cells := native.get("recorder_cells"):
        prefix, _ = recorder_prefix(cells, until)
        if prefix.ranges:
            return prefix, True
    elif archived := native.get("prefix"):
        if archived["ranges"][-1][1] <= until:
            return Profile(Decimal(archived["value"]), list(map(tuple, archived["ranges"])), archived["quality"]), True
    return None, False


def owns_ranges(owned, support):
    """A proof is indivisible, but each supporting range can have its own owner range."""
    return bool(support) and all(any(a <= left < right <= b for a, b in owned)
                                 for left, right in support)


def profile_cell(profile):
    """Bound a quantity in time, not its coverage (the envelope can contain gaps)."""
    return profile.ranges[0][0], profile.ranges[-1][1], profile.amount


def owned_profile_cell(owned, profile):
    return profile_cell(profile) if owns_ranges(owned, profile.ranges) else None


def cells_or_whole(profile, cells):
    # A beta.4 daily aggregate can supplement another one only as a unit.
    # Its amount is not known for any individual range.
    if cells:
        return cells
    if profile.ranges:
        return [(profile.ranges[0][0], profile.ranges[-1][1], profile.amount)]
    return []


def tariff_boundaries(slices, left, right):
    return tuple(i for i, (a, b, _) in enumerate(slices) if left < b and a < right)


def compact_pricing(cells, slices):
    """Merge monetary alternatives within identical bounds, not coverage ranges.

    The envelope is sufficient to check future tariffs. It never asserts
    measurement during a gap or the quantity on either side of a new edge.
    """
    result = []
    previous = None
    for left, right, value in cells:
        key = tariff_boundaries(slices, left, right)
        if result and previous == key:
            start, _, amount = result[-1]
            result[-1] = (start, right, Decimal(amount) + Decimal(value))
        else:
            result.append((left, right, value))
        previous = key
    return result


def compact(cells, slices, selected_ranges):
    """Keep homogeneous contiguous blocks, without inventing hourly amounts.

    Never merge across a rejected/accepted boundary of today's feasible fusion.
    Preserve unpriced blocks as energy evidence too. A later tariff boundary
    inside an archived block can make its full quantity unpriceable.
    """
    result = []
    previous = None
    for left, right, value in cells:
        key = (tariff_boundaries(slices, left, right), overlaps(left, right, selected_ranges))
        if result and previous == key and result[-1][1] == left:
            start, _, amount = result[-1]
            result[-1] = (start, right, Decimal(amount) + Decimal(value))
        else:
            result.append((left, right, value))
        previous = key
    return result


def supplement(primary, statistical_profile, statistical_cells):
    """Do not subtract a reading from an overlapping coarse cell."""
    ranges = primary.ranges if primary else []
    if statistical_cells:
        selected = [(a, b, v) for a, b, v in statistical_cells if not overlaps(a, b, ranges)]
        return selected, union((a, b) for a, b, _ in selected), sum((Decimal(v) for _, _, v in selected), ZERO)
    if statistical_profile.ranges and not any(
        overlaps(a, b, ranges) for a, b in statistical_profile.ranges
    ):
        return cells_or_whole(statistical_profile, []), statistical_profile.ranges, statistical_profile.amount
    return [], [], ZERO
