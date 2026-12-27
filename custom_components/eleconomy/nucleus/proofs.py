"""Normalised energy evidence and the sole source-selection path."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property
from hashlib import sha256

from ..engine.model import HOUR, REGIMES

LOCAL = ("direct", "recorder", "statistics")
DAILY = ("official", "file")
CURVES = ("curve", "filecurve")
QUALITIES = ("estimated", "unqualified", "statistical", "declared", "measured", "corrected")
REGISTERS = set(REGIMES["hphc"].categories + REGIMES["tempo"].categories)
PACKED_AUTHORITY = 9  # optional tenth field of the packed series, after target


@dataclass(frozen=True, order=True)
class Series:
    source: str
    epoch: int
    origin: str = "direct"
    role: str = "energy"
    category: str = ""
    meter: str = ""  # attested binding, not merely a name or matching quantity
    calendar: bool = True
    relay: str = ""  # explicit continuity between disjoint epochs and identities
    target: str = ""  # exact native proof to which an attested subset belongs
    authority: str = ""  # explicitly shared, normalised official revision domain
    recorder_cut: str = ""  # day-specific evidence, outside the stable series key

    def __post_init__(self):
        if (not self.source or type(self.epoch) is not int or self.epoch < 0
                or self.origin not in (*LOCAL, *DAILY, *CURVES)
                or self.role not in ("energy", "register", "power", "period", "comparison", "partition")
                or (self.role == "register" and self.category not in REGISTERS)
                or (self.category and (self.role not in ("register", "partition") or self.category not in REGISTERS))
                or bool(self.target) != (self.role == "partition")
                or (self.authority and (not self.meter or self.origin not in ("official", "curve")))
                or (self.recorder_cut and self.origin not in ("statistics", "recorder"))
                or (self.origin in (*DAILY, *CURVES) and self.role != "energy")):
            raise ValueError("Invalid series")

    @property
    def key(self):
        return (self.origin, self.source, self.epoch, self.role, self.category)


@dataclass(frozen=True, order=True)
class Cell:
    support: tuple[tuple[int, int], ...]
    kwh: Fraction
    quality: str = "measured"
    step: int = 0
    index: bool = False  # a continuous, admissible single-index delta

    def __post_init__(self):
        if (not self.support or self.quality not in QUALITIES or type(self.step) is not int or self.step < 0
                or isinstance(self.kwh, float)):
            raise ValueError("Invalid energy cell")
        # Most cells decoded for a report have a single interval.
        if len(self.support) == 1:
            (start, end), = self.support
            if type(start) is not int or type(end) is not int or end <= start:
                raise ValueError("Invalid energy cell")
        else:
            previous_end = None
            for start, end in self.support:
                if type(start) is not int or type(end) is not int or end <= start:
                    raise ValueError("Invalid energy cell")
                if previous_end is not None and previous_end > start:
                    raise ValueError("Invalid support order")
                previous_end = end
        quantity = self.kwh if type(self.kwh) is Fraction else Fraction(self.kwh)
        if not 0 <= quantity.numerator <= 10**12 * quantity.denominator:
            raise ValueError("Invalid quantity")
        object.__setattr__(self, "kwh", quantity)
        if len(self.support) != 1 or type(self.support) is not tuple:
            object.__setattr__(self, "support", union(self.support))
        if self.index and (self.quality not in ("measured", "corrected") or len(self.support) != 1):
            raise ValueError("Invalid index delta")

    @property
    def start(self):
        return self.support[0][0]

    @property
    def end(self):
        return self.support[-1][1]

    @property
    def resolution(self):
        return self.step or self.end - self.start


def cell(start, end, quantity, **kwargs):
    return Cell(((start, end),), quantity, **kwargs)


def mean_watts(start, end, watts, *, quality="measured"):
    """Active mean W over exactly this interval, not instantaneous power."""
    if isinstance(watts, float):
        raise ValueError("Pass exact power")
    return cell(start, end, Fraction(watts) * (end - start) / (1000 * HOUR), quality=quality)


def statistic(start, previous_sum, current_sum, previous_index, current_index, *,
              previous_at, reset_changed=False, max_kw=100):
    """Two admitted samples of one normalised kWh series; no invented hour."""
    if (previous_at != start - HOUR or reset_changed
            or any(isinstance(v, float) for v in (previous_sum, current_sum, previous_index, current_index))):
        raise ValueError("Incompatible statistics")
    delta = Fraction(current_sum) - Fraction(previous_sum)
    observed = Fraction(current_index) - Fraction(previous_index)
    if not 0 <= delta <= max_kw or observed < 0 or abs(observed - delta) > Fraction("0.001"):
        raise ValueError("Implausible statistics")
    return cell(start, start + HOUR, delta, quality="statistical")


def union(ranges):
    merged = []
    for a, b in sorted(ranges):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return tuple(merged)


def overlaps(ranges, other):
    """Both inputs are ordered, disjoint supports."""
    i = 0
    for a, b in ranges:
        while i < len(other) and other[i][1] <= a:
            i += 1
        if i < len(other) and other[i][0] < b:
            return True
    return False


def gaps(support, left, right):
    cursor = left
    for a, b in support:
        if a > cursor:
            yield cursor, a
        cursor = max(cursor, b)
    if cursor < right:
        yield cursor, right


@dataclass(frozen=True)
class Group:
    series: Series
    cells: tuple[Cell, ...]


@dataclass(frozen=True)
class View:
    native: tuple[Group, ...] = ()
    alternative: tuple[Group, ...] = ()

    @cached_property
    def kwh(self):
        if not self.native:
            return None
        if len(self.native) == 1 and (cells := self.native[0].cells):
            quantity = cells[0].kwh
            if all(c.kwh is quantity for c in cells):
                return quantity * len(cells)
        return sum((c.kwh for g in self.native for c in g.cells), Fraction())

    @cached_property
    def support(self):
        return union(s for g in self.native for c in g.cells for s in c.support)

    @property
    def meter(self):
        meters = {g.series.meter for g in self.native}
        return next(iter(meters)) if len(meters) == 1 else ""

    def within(self, start, end):
        """Retain whole proofs within a window; only a power model is divisible."""
        native = []
        for g in self.native:
            cells = []
            for c in g.cells:
                if start <= c.start and c.end <= end:
                    cells.append(c)
                elif g.series.role == "power":
                    support = tuple((max(a, start), min(b, end)) for a, b in c.support
                                    if max(a, start) < min(b, end))
                    if support:
                        cells.append(Cell(support, c.kwh*duration(support)/duration(c.support), c.quality))
            if cells:
                native.append(Group(g.series, tuple(cells)))
        native = tuple(native)
        if native == self.native and all(start <= c.start and c.end <= end
                                         for group in self.alternative for c in group.cells):
            return self
        return View(native)


def coverage(groups):
    return union(s for g in groups for c in g.cells for s in c.support)


def duration(ranges):
    return sum(b-a for a, b in ranges)


def group(series, cells):
    """Validate one homogeneous input, not a combination of tariff registers."""
    cells = tuple(sorted(set(cells)))
    spans = [s for c in cells for s in c.support]
    if (sum(map(duration, (c.support for c in cells))) != duration(union(spans))
            or any(c.index and (series.origin not in ("direct", "recorder") or series.role != "energy")
                   for c in cells)
            or any(series.origin == "statistics" and c.quality != "statistical"
                   or series.origin in ("file", "filecurve") and c.quality != "declared"
                   or series.role == "power" and c.quality != "estimated" for c in cells)):
        raise ValueError("Invalid packet of evidence")
    return Group(series, cells)


def local_views(groups, domain):
    """Keep statistical imputation separate from the physical chain."""
    streams = defaultdict(dict)
    for g in groups:
        if g.series.origin in LOCAL:
            s = g.series
            streams[s.source, s.epoch, s.role, s.category][s.origin] = g
    choices = []
    for parts in streams.values():
        if len({(g.series.meter, g.series.relay) for g in parts.values()}) != 1:
            raise ValueError("Conflicting identity attestation")
        direct, recorder, stats = (parts.get(name) for name in LOCAL)
        chosen = [direct] if direct else []
        if recorder:
            first = min(c.start for c in direct.cells) if direct else domain[1]
            prefix = tuple(c for c in recorder.cells if c.end <= first)
            if prefix:
                chosen.append(Group(recorder.series, prefix))
        if chosen:
            choices.append(tuple(chosen))
        if stats:
            choices.append((stats,))
    return choices


def _local(choices, domain):
    # A relay joins exclusively disjoint views; an ambiguous relay joins none.
    by_relay = defaultdict(list)
    for parts in choices:
        if parts[0].series.relay and parts[0].series.meter:
            s = parts[0].series
            by_relay[s.relay, s.meter, s.role, s.category, s.origin == "statistics"].append(parts)
    for sets in by_relay.values():
        combined = tuple(sorted((g for parts in sets for g in parts), key=lambda g: g.series))
        if len(sets) > 1 and sum(duration(coverage(parts)) for parts in sets) == duration(coverage(combined)):
            choices.append(combined)
    return max(choices, key=lambda groups: (
        coverage(groups) == (domain,), groups[0].series.role == "energy",
        duration(coverage(groups)), max(g.series.epoch for g in groups),
        tuple(g.series for g in groups),
    ), default=())


def _registers(main, choices, domain, *, statistical):
    if not main.meter or not main.native:
        return ()
    categories = defaultdict(list)
    for parts in choices:
        s = parts[0].series
        if (s.role == "register" and s.meter == main.meter and coverage(parts) == (domain,)
                and (s.origin == "statistics") == statistical):
            categories[s.category].append(parts)
    names = set(categories)
    if (main.support != (domain,) or any(len(parts) != 1 for parts in categories.values())
            or names not in (set(REGIMES["hphc"].categories), set(REGIMES["tempo"].categories))):
        return ()
    parts = tuple(g for name in sorted(names) for g in categories[name][0])
    # Quantities and metadata IDs alone cannot attest that linked Recorder
    # lanes were observed together. This also applies to retained candidates.
    cuts = {g.series.recorder_cut for g in (*main.native, *parts)
            if g.series.origin in ("recorder", "statistics")}
    if len(cuts) > 1 or "separate" in cuts:
        return ()
    kwh = main.kwh
    difference = kwh - sum(c.kwh for g in parts for c in g.cells)
    if difference and not (
        (not statistical and difference < 0)  # Keep a linked overclaim for the conflict check only.
        or (statistical and names == {"hp", "hc"} and 0 <= difference <= min(Fraction("0.5"), kwh / 10))
    ):
        return ()
    return parts


def proof_id(view):
    """Content binding of an explicit, normalised evidence attachment."""
    return sha256(repr(pack(view.native, 0)).encode("utf-8")).hexdigest()


def _with_attachment(view, groups):
    """An input attestation supplies the link, never inferred from kWh equality."""
    if not view.native or not groups:
        return view
    target = proof_id(view)
    parts = tuple(g for g in groups if g.series.target == target)
    if (sum(c.kwh for g in parts for c in g.cells) > view.kwh or
            sum(duration(c.support) for g in parts for c in g.cells) != duration(coverage(parts)) or
            union((*coverage(parts), *view.support)) != view.support):
        raise ValueError("Invalid attested subset")
    if parts and view.alternative and view.alternative != parts:
        raise ValueError("A third partition requires an explicit policy")
    return View(view.native, parts or view.alternative)


def select(groups, domain, mode, *, bridge=False):
    """Return chosen evidence and non-additive local comparator, with no price input."""
    choices = local_views(groups, domain)
    references = [p for p in choices if p[0].series.role in ("energy", "power", "comparison")]
    physical = [p for p in references if p[0].series.origin != "statistics"]
    index = [p for p in physical if p[0].series.role in ("energy", "comparison")]
    local = View(_local(index or physical or references, domain))
    attachments = tuple(g for g in groups if g.series.role == "partition")
    estimated = any(g.series.origin == "statistics" for g in local.native)
    partitions = () if estimated else _registers(local, choices, domain, statistical=False)
    local = _with_attachment(View(local.native, partitions or _registers(local, choices, domain, statistical=True)),
                             attachments)
    if bridge:
        # A register alone can establish a trans-civil delta; do not combine
        # independent registers without a general reference on that domain.
        if not local.native:
            local = View(_local([p for p in choices if p[0].series.role == "register"], domain))
        return (local if mode != "enedis" else View()), View()
    usable = local if mode != "enedis" else View()
    def measured(g):
        return all(c.quality in ("measured", "corrected") for c in g.cells)

    def full(g):
        return coverage((g,)) == (domain,)

    official = [g for g in groups if g.series.origin == "official" and full(g)]
    files = [g for g in groups if g.series.origin == "file" and full(g)]
    curves = sorted((g for g in groups if g.series.origin in CURVES), key=lambda g: (
        full(g), g.series.origin == "curve", duration(coverage((g,))),
        min(QUALITIES.index(c.quality) for c in g.cells), -max(c.resolution for c in g.cells), g.series,
    ), reverse=True)
    if official:
        primary = max(official, key=lambda g: g.series)
        main = View((primary,))
        linked = next((g for g in curves if full(g) and measured(g) and g.series.origin == "curve"
                       and main.meter and g.series.meter == main.meter
                       and g.series.authority == primary.series.authority
                       and (primary.series.authority or g.series.source == primary.series.source)
                       and sum(c.kwh for c in g.cells) == main.kwh), None)
        chosen = View(main.native, (linked,) if linked else ())
    elif curve := next((g for g in curves if full(g) and measured(g) and g.series.origin == "curve"), None):
        chosen = View((curve,))
    elif coverage(g for g in usable.native if g.series.origin != "statistics") == (domain,):
        chosen = usable
    elif curves and full(curves[0]):
        chosen = View((curves[0],))
    elif files:
        chosen = View((max(files, key=lambda g: g.series),))
    elif curves and duration(coverage((curves[0],))) > duration(usable.support):
        chosen = View((curves[0],))
    else:
        chosen = usable
    if chosen != local:
        chosen = _with_attachment(chosen, attachments)
    return chosen, local if chosen != local and mode != "enedis" else View()


def pack(groups, anchor):
    """Packet JSON shape: common provenance once, regular cells as a quantity run."""
    result = []
    for g in groups:
        runs = []
        for c in g.cells:
            if len(c.support) == 1:
                spec = [c.end - c.start, c.quality, c.step, c.index]
                if (runs and runs[-1][1] == spec and
                        runs[-1][0] + spec[0] * len(runs[-1][2]) == c.start - anchor):
                    runs[-1][2].append(str(c.kwh))
                else:
                    runs.append([c.start-anchor, spec, [str(c.kwh)]])
            else:
                runs.append([None, [[a-anchor, b-anchor] for a, b in c.support],
                             [str(c.kwh), c.quality, c.step, c.index]])
        s = g.series
        series = [s.source, s.epoch, s.origin, s.role, s.category, s.meter, s.calendar, s.relay, s.target]
        if s.authority or s.recorder_cut:
            series.append(s.authority)
        if s.recorder_cut:
            series.append(s.recorder_cut)
        result.append([series, runs])
    return result


def unpack(raw, anchor):
    result = []
    for series, runs in raw:
        cells = []
        for offset, spec, values in runs:
            if offset is None:
                cells.append(Cell(tuple((a + anchor, b + anchor) for a, b in spec), *values))
            else:
                width, quality, step, index = spec
                start = anchor + offset
                # Repeated quantities in a run share only their immutable exact
                # fraction. Each cell retains its own validated support and flags.
                previous = quantity = None
                for i, q in enumerate(values):
                    if type(q) is not str or q != previous:
                        previous = q
                        quantity = Fraction(q) if type(q) is str else q
                    cells.append(Cell(((start + i*width, start + (i+1)*width),), quantity, quality, step, index))
        result.append(Group(Series(*series), tuple(cells)))
    return tuple(result)
