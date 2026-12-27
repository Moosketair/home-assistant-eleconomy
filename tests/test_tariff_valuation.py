"""Financial invariants on SQLite and an independent, finite tariff oracle."""

from fractions import Fraction as F
from itertools import product
from zoneinfo import ZoneInfo

import pytest

from custom_components.eleconomy.engine.equipment import analysis, residual
from custom_components.eleconomy.engine.model import HOUR, bounds
from custom_components.eleconomy.engine.tariffs import Catalog, Contract
from custom_components.eleconomy.nucleus.proofs import Cell, Group, Series, View, cell, proof_id
from custom_components.eleconomy.nucleus.store import Change
from custom_components.eleconomy.nucleus.valuation import Tariffs, value
from custom_components.eleconomy.nucleus_ha import HAFinance
from tests.test_a2_calculation import DAY, ONE, setup


ZONE = ZoneInfo("Europe/Paris")
A, B = bounds(DAY, ZONE)
COLORS = {DAY-ONE: "white", DAY: "red"}
NATIVE = Series("reference", 1)


def _terms(regime, hp, hc):
    if regime == "base":
        return {"prices": {"base": hp}}
    if regime == "hphc":
        return {"prices": {"hp": hp, "hc": hc}, "hc": "22:00-06:00"}
    return {"prices": {f"{color}_{period}": price for color in ("blue", "white", "red")
                       for period, price in (("hp", hp), ("hc", hc))}}


def _contract(regime, hour, hp, hc):
    return {"effective": A+hour*HOUR, "regime": regime,
            "payload": {"supplier": "Fixture", "monthly": "0", **_terms(regime, hp, hc)}}


def _tariffs(regime, terms):
    contracts = [Contract.parse(revision=i+1, **_contract(regime, *t)) for i, t in enumerate(terms)]
    return Tariffs(Catalog(ZONE, contracts, COLORS))


def _cells(edges, quantities, quality="measured"):
    return tuple(cell(A+lo*HOUR, A+hi*HOUR, kwh, quality=quality)
                 for lo, hi, kwh in zip(edges, edges[1:], quantities))


def _row(view, tariffs, scope):
    cost = value(view, tariffs, day=DAY, complete=True, general=scope == "grid")
    return HAFinance.project(view, cost, (A, B), DAY, scope, tariffs)


@pytest.mark.parametrize("quality", ["estimated", "unqualified", "corrected", "measured"])
@pytest.mark.parametrize("outside", [0, 3])
def test_native_quality_does_not_erase_a_local_contradiction(tmp_path, quality, outside):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    for hours, hc in ((0, ".40"), (6, ".10")):
        finance.apply({"id": f"tempo-{hours}", "contract": _contract("tempo", hours, ".40", hc),
                       "colors": {str(DAY-ONE): "red", str(DAY): "red"}})
    _, total = store.series(ids["energy"])
    cells = (cell(A, A+5*HOUR, outside, quality=quality),
             cell(A+5*HOUR, A+7*HOUR, 10), cell(A+7*HOUR, B, 0))
    target = proof_id(View((Group(total, cells),)))
    claimed = Series("hc-partition", 9, role="partition", category="red_hc", target=target)
    changes = [Change("grid", DAY, total, cells), Change("grid", DAY, claimed, (cell(A+6*HOUR, B, 10),))]
    store.apply(changes, store.ticket(changes))
    store.close(B, era=store.era())
    cost = store.read("grid", DAY).cost
    estimated = outside if quality in ("estimated", "unqualified") else 0
    assert (cost.partition_excess_kwh, cost.total, cost.estimated_kwh) == (10, None, estimated)
    assert cost.justified == (10 + outside - estimated) * F(".40")
    row = finance.history("grid", DAY, DAY+ONE)["days"][0]
    assert (row["energy_status"], row["status"], row["justified_energy"]) == ("conflict", "partial", cost.justified)


@pytest.mark.parametrize("end", [10, 12, 16, 22])
def test_branch_crosses_native_cells_without_changing_the_price(tmp_path, end):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    finance.apply({"id": "hphc", "contract": _contract("hphc", 0, ".30", ".10")})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    changes = [Change("grid", DAY, total, _cells((0, 12, 24), (10, 10))),
               Change(scope, DAY, device, _cells((0, 8, end, 24), (0, 5, 0)))]
    for category, kwh in (("hp", 20), ("hc", 0)):
        register = Series(category, 9, "direct", "register", category, total.meter, False)
        changes.append(Change("grid", DAY, register, (cell(A, B, kwh),)))
    store.apply(changes, store.ticket(changes))
    store.close(B, era=store.era())
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == (15, F("4.50"), "complete")


def test_aligned_partition_and_native_complement_count_once():
    tariffs = _tariffs("hphc", [(0, ".20", ".50")])
    native = View((Group(NATIVE, _cells((0, 7, 22, 24), (1, 1, 0))),))
    hc = Series("linked", 2, role="partition", category="hc", target=proof_id(native))
    hp = Series("duplicate", 2, role="partition", category="hp", target=proof_id(native))
    partial = (Group(hc, (cell(A, A+7*HOUR, 1),)),)
    full = partial + (Group(hp, (cell(A+7*HOUR, A+22*HOUR, 1),)),)
    for claims in (partial, full):
        cost = value(View(native.native, claims), tariffs, complete=True)
        assert (cost.justified_kwh, cost.estimated_kwh, cost.unpriced_kwh, cost.total) == (2, 0, 0, F(".70"))


def test_deferred_register_keeps_both_qualities_and_only_applicable_revisions():
    tariffs = _tariffs("hphc", [(0, ".40", ".20"), (12, ".30", ".10")])
    native = (Group(NATIVE, _cells((0, 12, 24), (0, 6))),)
    # The dates of the register observations cannot locate their energy.
    # The measured zero of the main meter rules out the first revision.
    hp = Series("hp", 1, role="register", category="hp", calendar=False)
    hc = Series("hc", 1, role="register", category="hc", calendar=False)
    alternative = (Group(hp, (cell(A, A+12*HOUR, 2), cell(A+12*HOUR, B, 1, quality="estimated"))),
                   Group(hc, (cell(A, B, 3),)))
    cost = value(View(native, alternative), tariffs, complete=True)
    assert (cost.justified, cost.estimated, cost.total) == (F(".90"), F(".30"), None)
    assert (cost.justified_kwh, cost.estimated_kwh, cost.unpriced_kwh) == (5, 1, 0)


def test_revised_price_outside_the_occupied_category_does_not_hide_a_subtotal():
    tariffs = _tariffs("hphc", [(0, None, ".20"), (6, ".30", ".10")])
    native = (Group(NATIVE, (cell(A, B, 6),)),)
    alternative = tuple(Group(Series(cat, 1, role="register", category=cat, calendar=False),
                              (cell(A, B, 3),)) for cat in ("hp", "hc"))
    cost = value(View(native, alternative), tariffs, complete=True)
    assert (cost.justified, cost.justified_kwh, cost.unpriced_kwh, cost.total) == (F(".90"), 3, 3, None)


@pytest.mark.parametrize("extra", [False, True])
def test_linked_partition_preserves_each_measured_support(tmp_path, extra):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    finance.apply({"id": "hphc", "contract": _contract("hphc", 0, ".30", ".10")})
    _, total = store.series(ids["energy"])
    cells = _cells((0, 3, 6, 24), (0, 10, 0))
    part = Series("part", 3, role="partition", category="hc", calendar=False,
                  target=proof_id(View((Group(total, cells),))))
    claims = (cell(A, A+3*HOUR, 10),)
    if extra:
        claims += (cell(A+3*HOUR, A+6*HOUR, 0, quality="estimated"),)
    changes = [Change("grid", DAY, total, cells), Change("grid", DAY, part, claims)]
    store.apply(changes, store.ticket(changes))
    store.close(B, era=store.era())
    cost = store.read("grid", DAY).cost
    assert (cost.justified, cost.partition_excess_kwh, cost.total) == (1, 10, None)
    assert finance.history("grid", DAY, DAY+ONE)["days"][0]["energy_status"] == "conflict"


@pytest.mark.parametrize("claim", [6, 10])
def test_linked_subset_keeps_disjoint_native_subtotal(tmp_path, claim):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    finance.apply({"id": "hphc", "contract": _contract("hphc", 0, ".30", ".10")})
    _, total = store.series(ids["energy"])
    cells = _cells((0, 5, 7, 24), (1, 10, 0))
    part = Series("part", 3, role="partition", category="hp", target=proof_id(View((Group(total, cells),))))
    changes = [Change("grid", DAY, total, cells), Change("grid", DAY, part, (cell(A+6*HOUR, A+7*HOUR, claim),))]
    store.apply(changes, store.ticket(changes))
    store.close(B, era=store.era())
    cost = store.read("grid", DAY).cost
    subtotal = F(".10") + F(".30")*claim
    assert (cost.justified_kwh, cost.justified, cost.unpriced_kwh) == (1+claim, subtotal, 10-claim)
    assert cost.total == (subtotal if claim == 10 else None)
    assert finance.history("grid", DAY, DAY+ONE)["days"][0]["justified_energy"] == subtotal


@pytest.mark.parametrize("split", [False, True])
def test_linked_subset_in_the_gap_of_a_discontinuous_native_cell(tmp_path, split):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    contract = _contract("hphc", 0, ".30", ".10")
    contract["payload"]["hc"] = "22:00-06:00,14:00-16:00"
    finance.apply({"id": "hphc", "contract": contract})
    _, total = store.series(ids["energy"])
    six, noon, start, end, five, ten = (A+h*HOUR for h in (6, 12, 14, 16, 17, 22))
    hp = (Cell(((six, noon), (five, ten)), 1),)
    if split:
        hp = (cell(six, noon, F(".5")), cell(five, ten, F(".5")))
    cells = tuple(sorted((cell(A, six, 0), *hp, cell(noon, five, 1), cell(ten, B, 0))))
    part = Series("part", 3, role="partition", category="hc", target=proof_id(View((Group(total, cells),))))
    changes = [Change("grid", DAY, total, cells), Change("grid", DAY, part, (cell(start, end, 1),))]
    store.apply(changes, store.ticket(changes))
    store.close(B, era=store.era())
    report = store.read("grid", DAY)
    assert report.view.native[0].cells == cells
    cost = report.cost
    assert (cost.justified_kwh, cost.unpriced_kwh, cost.justified, cost.total) == (2, 0, F(".40"), F(".40"))
    row = finance.history("grid", DAY, DAY+ONE)["days"][0]
    assert (row["categories_kwh"], row["priced_kwh"], row["total"], row["status"]) == (
        {"hp": 1, "hc": 1}, 2, F(".40"), "complete")


@pytest.mark.parametrize("reverse", [False, True])
def test_two_branches_share_the_common_native_and_register_intersections(tmp_path, reverse):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    finance.apply({"id": "hphc", "contract": _contract("hphc", 0, ".30", ".10")})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    hp = Series("hp", 9, "direct", "register", "hp", total.meter, False)
    raw = Series("hp", 9, "recorder", "register", "hp", total.meter, False)
    hc = Series("hc", 9, "direct", "register", "hc", total.meter, False)
    changes = [Change("grid", DAY, total, _cells((0, 12, 24), (10, 10))),
               Change("grid", DAY, raw, (cell(A, A+8*HOUR, 10),)),
               Change("grid", DAY, hp, (cell(A+8*HOUR, B, 10),)),
               Change("grid", DAY, hc, (cell(A, B, 0),))]
    other_scope = "equipment:heater"
    intervals = [(7, 10), (10, 14)]
    if reverse:
        intervals.reverse()
    for (name, series), (start, end) in zip(((scope, device), (other_scope, Series("heater", 99))), intervals):
        changes.append(Change(name, DAY, series, _cells((0, start, end, 24), (0, 5, 0))))
    store.apply(changes, store.ticket(changes))
    store.close(B, era=store.era())
    assert store.read("grid", DAY).cost.total == 6
    graph = {"reference": "grid", "disjoint": True,
             "devices": {key: {"room": "", "category": "", "include": True, "parent": None}
                         for key in (scope, other_scope)}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == (10, 3, "complete")


def test_independent_joint_placements_with_ambiguous_registers():
    """Both the general and the first device can exchange morning and evening HC."""
    tariffs = _tariffs("hphc", [(0, ".30", ".10")])
    unit = F(1, 8)

    def meter(scope, half, peak):
        native = Group(NATIVE, _cells((0, 12, 24), (unit*half, unit*half)))
        registers = tuple(Group(Series(cat, 2, role="register", category=cat, calendar=False),
                                (cell(A, B, count*unit),))
                          for cat, count in (("hc", 2*half-peak), ("hp", peak)))
        return _row(View((native,), registers), tariffs, scope)

    def placements(half, peak):
        # Manual order: HC, HP | HP, HC. One free integer per meter.
        return [(half-x, x, peak-x, half-peak+x) for x in range(half+1) if 0 <= peak-x <= half]

    fixed = {parts: _row(View((Group(NATIVE, _cells((0, 6, 12, 22, 24),
                                                    tuple(q*unit for q in parts))),)), tariffs, "equipment:fixed")
             for parts in product(range(2), repeat=4)}
    for peak, device_peak in product(range(5), range(3)):
        main = meter("grid", 2, peak)
        device = meter("equipment:meter", 1, device_peak)
        for parts, other in fixed.items():
            possible = any(all(b+c <= a for a, b, c in zip(whole, member, parts))
                           for whole in placements(2, peak) for member in placements(1, device_peak))
            result = residual(main, [device, other])
            if possible:
                hp = peak - device_peak - parts[1] - parts[2]
                remaining = 2 - sum(parts)
                euros = unit * (hp*F(".30") + (remaining-hp)*F(".10"))
                assert (result["kwh"], result["energy"], result["status"]) == (remaining*unit, euros, "complete")
            else:
                assert result["energy"] is None


@pytest.mark.parametrize("regime", ["base", "hphc", "tempo"])
def test_independent_four_period_oracle(regime):
    # Each tuple is a separate manual tariff ledger, in civil order. Neither
    # the expected prices nor the boundaries come from the production catalog.
    edges = (0, 6, 12, 22, 24)
    for first_hp, second_hc in ((".40", ".20"), ("0", "0"), (None, None)):
        tariffs = _tariffs(regime, [(0, first_hp, ".10"), (12, ".30", second_hc)])
        prices = ((first_hp, first_hp, ".30", ".30") if regime == "base"
                  else (".10", first_hp, ".30", second_hc))
        for quantities in product((0, 1, 3), repeat=4):
            for uncertain in (False, True):
                cells = tuple(cell(A+lo*HOUR, A+hi*HOUR, q, quality="estimated" if uncertain and i % 2 else "measured")
                              for i, (lo, hi, q) in enumerate(zip(edges, edges[1:], quantities)))
                view = View((Group(NATIVE, cells),))
                cost = value(view, tariffs, complete=True)
                exact = [(q, F(p)) for i, (q, p) in enumerate(zip(quantities, prices))
                         if p is not None and not (uncertain and i % 2)]
                model = [(q, F(p)) for i, (q, p) in enumerate(zip(quantities, prices))
                         if p is not None and uncertain and i % 2]
                unknown = sum(q for q, p in zip(quantities, prices) if p is None)
                known = sum(q for q, _ in exact)
                estimated = sum(q for q, _ in model)
                assert (cost.justified_kwh, cost.estimated_kwh, cost.unpriced_kwh) == (known, estimated, unknown)
                euros = sum(q*p for q, p in exact) if known or (exact and not sum(quantities)) else None
                assert cost.justified == euros
                assert cost.estimated == (sum(q*p for q, p in model) if model else None)
                # A zero sum proves neither the absence of a model nor that
                # every required period has a known price.
                assert cost.total == (euros if not uncertain and None not in prices else None)


@pytest.mark.parametrize("regime", ["hphc", "tempo"])
def test_independent_enumeration_of_branch_placements(regime):
    """Enumerate all whole-kWh placements, without using the feasibility implementation."""
    tariffs = _tariffs(regime, [(0, ".30", ".10"), (12, ".30", ".20")])
    # Same HP unit cost across both revisions. Only HP is occupied.
    hp = "hp" if regime == "hphc" else "red_hp"
    register = Series("hp", 2, role="register", category=hp, calendar=False)
    for morning, afternoon in product(range(3), repeat=2):
        general = View((Group(NATIVE, _cells((0, 12, 24), (morning, afternoon))),),
                       (Group(register, (cell(A, B, morning+afternoon),)),))
        main = _row(general, tariffs, "grid")
        for early, late, spanning in product(range(3), repeat=3):
            branches = [_row(View((Group(NATIVE, _cells((0, 6, 12, 22, 24), (0, early, late, 0))),)),
                             tariffs, "equipment:fixed"),
                        _row(View((Group(NATIVE, _cells((0, 8, 16, 24), (0, spanning, 0))),)),
                             tariffs, "equipment:crossing")]
            possible = any(early+q <= morning and late+spanning-q <= afternoon for q in range(spanning+1))
            remaining = morning+afternoon-early-late-spanning
            row = residual(main, branches)
            if possible:
                assert (row["kwh"], row["energy"], row["status"]) == (remaining, remaining*F(".30"), "complete")
            else:
                assert row["energy"] is None and row["status"] in ("inconsistent", "inconsistent_tariff")
