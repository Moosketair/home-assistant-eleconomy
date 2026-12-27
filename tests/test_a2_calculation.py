"""Independent quantities for cross-day selection, corrections and period valuation."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import product
from threading import Event, get_ident

import pytest

from custom_components.eleconomy.engine.equipment import analysis
from custom_components.eleconomy.engine.model import HOUR, Reading, Source, Span, bounds
from custom_components.eleconomy.nucleus.imports import Imports, recorder_report
from custom_components.eleconomy.nucleus.proofs import Group, Series, View, cell, proof_id
from custom_components.eleconomy.nucleus.store import Change, Stale
from custom_components.eleconomy.nucleus_ha import HAFinance, HAStore, TransitionRequired
from custom_components.eleconomy.recorder_port import RecorderWindow, statistical_spans
from custom_components.eleconomy.ui_data import timeline
from tests.nucleus_fixture import configure, store_at


DAY = date(2026, 12, 5)
ONE = timedelta(days=1)


def setup(path, zone="UTC"):
    store = store_at(path, zone=zone)
    store.initialize()
    a, _ = bounds(DAY, store.zone)
    sources = (
        Source("energy", "sensor.meter", "meter", "energy", "grid"),
        Source("equipment:oven", "sensor.oven", "oven", "energy", "equipment:oven"),
    )
    return store, HAFinance(store), configure(store, sources, a - 2*HOUR)


def base_price(finance, at, price, *, monthly="0"):
    finance.apply({"id": f"base:{at}:{price}", "contract": {"effective": at, "regime": "base",
                  "payload": {"supplier": "Fixture", "monthly": monthly, "prices": {"base": price}}}})


def recorder(a, before, after, *, at=0):
    start = a + at*HOUR
    records = [{"start": (start-HOUR)/1_000_000, "sum": before, "state": before + 100},
               {"start": start/1_000_000, "sum": after, "state": after + 100}]
    spans = tuple(statistical_spans(records, "kWh", a, a+24*HOUR, Decimal(36), a-HOUR, check_reset=True))
    assert len(spans) == 1
    window = RecorderWindow(statistics=spans)
    window.signature = [1, "kWh"]
    return window


def commit(store, epoch, day, window):
    changes = store.recorder_changes(epoch, day, window)
    return store.apply(changes, store.ticket(changes))


@pytest.mark.parametrize("statistical_first", (True, False))
def test_real_statistical_imputation_and_direct_are_exclusive_even_across_midnight(tmp_path, statistical_first):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    base_price(finance, a, ".25")
    epoch = ids["energy"]
    statistics = recorder(b, 10, 12)

    def direct():
        store.ingest([(epoch, Reading(b-HOUR//4, Decimal(110))), (epoch, Reading(b, Decimal(111)))])

    if statistical_first:
        commit(store, epoch, DAY+ONE, statistics)
        estimate = finance.history("grid", DAY+ONE, DAY+2*ONE)["days"][0]
        assert (estimate["kwh"], estimate["estimated_energy"], estimate["justified_energy"]) == (
            2, Fraction(".50"), None)
        assert timeline(finance, "grid", DAY+ONE, DAY+2*ONE, "day",
                        include_statistics=True)["statistical_reference"]["shared_with_observed"]
        response = store.prepared_read("grid", DAY+ONE)
        direct()
        with pytest.raises(Stale):
            store.deliver(response, lambda result: pytest.fail("stale statistical result escaped"))
    else:
        direct()
        commit(store, epoch, DAY+ONE, statistics)
    store.close(b+24*HOUR, era=store.era())
    store.purge(b+24*100*HOUR, era=store.era())
    store, finance, _ = setup(store.path.parent)
    report = finance.history("grid", DAY, DAY+2*ONE)
    assert [r["kwh"] for r in report["days"]] == [1, None]
    assert report["summary"]["kwh"] == 1
    assert report["summary"]["energy"] == Fraction(".25")
    alternate = report["statistical_reference"]
    assert (alternate["kwh"], alternate["total"], alternate["nature"], alternate["coverage_us"]) == (
        2, Fraction(".50"), "estimated", HOUR)
    graph = timeline(finance, "grid", DAY, DAY+2*ONE, "day", include_statistics=True)
    assert not graph["statistical_reference"]["shared_with_observed"]


def test_timeline_identifies_statistics_used_for_price_only(tmp_path):
    store = store_at(tmp_path/"entry", "UTC")
    store.initialize()
    a, b = bounds(DAY, store.zone)
    roles = ("energy", "tariff:hp", "tariff:hc")
    sources = tuple(Source(role, f"sensor.meter_{i}", f"meter_{i}", "energy", "grid", "hphc")
                    for i, role in enumerate(roles))
    epochs = configure(store, sources, a-HOUR)
    finance = HAFinance(store)
    finance.apply({"id": "test-price", "contract": {"effective": a, "regime": "hphc", "payload": {
        "supplier": "Fixture", "monthly": "0", "prices": {"hp": ".20", "hc": ".10"}, "hc": "22:00-06:00",
    }}})
    store.close(b, era=store.era())
    assert store.import_day(epochs["energy"], DAY, "recorder", [Span(a, b, Decimal(10))])
    for role, hour, quantity in zip(roles, (12, 12, 3), (10, 6, 4), strict=True):
        windows = [Span(a+i*HOUR, a+(i+1)*HOUR, Decimal(quantity if i == hour else 0), "recorder_unverified")
                   for i in range(24)]
        store.import_day(epochs[role], DAY, "statistics", windows)
    row, = finance.history("grid", DAY, DAY+ONE)["days"]
    assert (row["kwh"], row["statistical_coverage_us"], row["estimated_energy"]) == (10, 0, Fraction("1.60"))
    chart = timeline(finance, "grid", DAY, DAY+ONE, "day", include_statistics=True)
    assert chart["statistical_reference"]["shared_with_observed"]


def test_statistical_contradiction_is_atomic_exactly_bound_and_never_uses_purge_as_a_withdrawal(tmp_path):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    base_price(finance, a, ".25")
    grid, oven = ids["energy"], ids["equipment:oven"]
    commit(store, grid, DAY, recorder(a, 10, 12))
    store.ingest([(oven, Reading(a, Decimal(50))), (oven, Reading(a+HOUR//4, Decimal(54)))])
    assert store.read("grid", DAY).view.kwh == 2
    before = store.prepared_read("grid", DAY)
    changes = store.recorder_changes(grid, DAY, recorder(a, 10, 13))
    ticket = store.ticket(changes)

    def interrupted():
        raise RuntimeError("interrupted before commit")

    with pytest.raises(RuntimeError, match="interrupted"):
        store.apply(changes, ticket, before_commit=interrupted)
    assert store.statistical_reviews("grid") is None
    assert store.read("grid", DAY).view.kwh == 2
    store.apply(changes, ticket)
    conflict = store.statistical_reviews("grid")
    assert conflict["status"] == "contested"
    assert store.read("grid", DAY).view.kwh is None
    assert store.read("equipment:oven", DAY).view.kwh == 4
    with pytest.raises(Stale):
        store.deliver(before, lambda result: pytest.fail("contested result escaped"))
    commit(store, grid, DAY, RecorderWindow())  # absence is not a contrary observation
    assert store.statistical_reviews("grid") == conflict
    commit(store, grid, DAY, recorder(a, 10, 14))
    with pytest.raises(Stale):
        store.withdraw_statistics("grid", conflict["id"])
    new = store.statistical_reviews("grid")
    store.purge(b+24*100*HOUR, era=store.era())
    store, _, _ = setup(store.path.parent)
    result = store.withdraw_statistics("grid", new["id"])
    assert result["status"] == "withdrawn" and result == store.withdraw_statistics("grid", new["id"])
    assert store.read("grid", DAY).view.kwh is None


def test_standalone_register_bridge_cannot_replace_the_general_reference(tmp_path):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    base_price(finance, a, ".25")
    commit(store, ids["energy"], DAY, recorder(a, 10, 12))
    hp = Series("tariff:hp", 9, role="register", category="hp", meter="local")
    bridge = Change("grid", DAY, hp, (cell(b-HOUR//4, b+HOUR//4, 1),), bridge=True)
    store.apply((bridge,), store.ticket((bridge,)))
    primary = finance.history("grid", DAY, DAY+2*ONE)["summary"]
    assert primary["kwh"] == 2 and primary["estimated_energy"] == Fraction(".50")
    assert "trans_civil" not in primary


def test_withdrawn_hp_register_stops_at_its_own_reference_and_disappears_from_tariff_detail(tmp_path):
    store = store_at(tmp_path / "entry")
    store.initialize()
    a, b = bounds(DAY, store.zone)
    ids = configure(store, (
        Source("energy", "sensor.meter", "meter", "energy", "grid"),
        Source("tariff:hp", "sensor.hp", "hp", "energy", "grid"),
    ), a-2*HOUR)
    finance = HAFinance(store)
    base_price(finance, a, ".25")
    commit(store, ids["energy"], DAY, recorder(a, 10, 12))
    hp_day = DAY+ONE
    commit(store, ids["tariff:hp"], hp_day, recorder(b, 10, 12, at=7))
    assert [r["value"] for r in store.day_report(hp_day, "grid")["tariff_day"]] == ["2"]
    commit(store, ids["tariff:hp"], hp_day, recorder(b, 10, 13, at=7))
    review = store.statistical_reviews("grid")
    assert review["status"] == "contested"
    assert store.day_report(hp_day, "grid")["tariff_day"] == []
    assert store.withdraw_statistics("grid", review["id"])["status"] == "withdrawn"
    assert store.day_report(hp_day, "grid")["tariff_day"] == []
    primary = finance.history("grid", DAY, hp_day)["summary"]
    assert primary["kwh"] == 2 and primary["estimated_energy"] == Fraction(".50")


def test_terminal_import_rechecks_a_contestation_after_its_read_cut(tmp_path, monkeypatch):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    base_price(finance, a, ".25")
    epoch = ids["energy"]
    records = [{"start": (a+i*HOUR)/1_000_000, "sum": i+1, "state": 100+i+1} for i in range(-1, 24)]
    window = RecorderWindow(
        statistics=tuple(statistical_spans(records, "kWh", a, b, Decimal(36), a-HOUR, check_reset=True)))
    window.signature = [1, "kWh"]
    jobs = Imports(store)
    era = store.era()
    jobs.start("native", {"kind": "recorder"}, era=era)
    jobs.plan("native", [(DAY, "grid", "energy")], era=era)
    changes = store.recorder_changes(epoch, DAY, window)
    jobs.publish("native", 0, [(changes, "ok")], store.ticket(changes))
    assert store.read("grid", DAY).view.kwh == 24
    gate, resume = Event(), Event()
    tx = store._tx
    verifier = None

    @contextmanager
    def held(write=False, **kwargs):
        if write and get_ident() == verifier:
            gate.set()
            assert resume.wait(5)
        with tx(write, **kwargs) as db:
            yield db

    def verify():
        nonlocal verifier
        verifier = get_ident()
        jobs.verify("native", era=era)

    monkeypatch.setattr(store, "_tx", held)
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(verify)
        try:
            assert gate.wait(5)
            commit(store, epoch, DAY, recorder(a, 0, 2))
            assert store.read("grid", DAY).view.kwh is None
        finally:
            resume.set()
        work.result(timeout=5)
    result = jobs.status("native")
    assert result["status"] == "partial" and result["withdrawn_after_publication"] == 1
    assert result["complete_days"] == result["days_with_cost"] == 0
    source = result["report_by_source"]["energy"]
    assert (source["complete_days"], source["missing_days"], source["withdrawn_days"], source["written_days"]) == (
        0, 1, 1, 1)
    assert "retained_first" not in source and "retained_last" not in source
    assert recorder_report({"reason": "available"}, source)["reason"] == "partial"


def test_open_read_keeps_whole_proven_prefix_when_a_newer_sample_exists(tmp_path):
    store, finance, ids = setup(tmp_path / "entry")
    a, _ = bounds(DAY, store.zone)
    base_price(finance, a, ".25")
    store.ingest([(ids["energy"], Reading(a+i*HOUR//2, Decimal(quantity)))
                  for i, quantity in enumerate((100, 102, 103))])
    cutoff = a+3*HOUR//4
    report = finance.history("grid", DAY, DAY+ONE, open_at=cutoff)["days"][0]
    assert (report["kwh"], report["energy"], report["status"], report["through"]) == (
        2, Fraction(".50"), "provisional", a+HOUR//2)
    (view, cost), = store.window("grid", a, cutoff)
    assert (view.kwh, cost.justified, view.support) == (2, Fraction(".50"), ((a, a+HOUR//2),))


def test_cross_midnight_bridge_retains_bounds_and_uses_same_period_for_singleton_group(tmp_path):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    end = b + 24*HOUR
    epoch = ids["equipment:oven"]
    scope, series = store.series(epoch)
    base_price(finance, a, ".20")
    base_price(finance, b, ".30")
    assert store.ingest([(epoch, Reading(b-HOUR//4, Decimal(100))),
                         (epoch, Reading(b+HOUR//4, Decimal(103)))])
    changes = (Change(scope, DAY, series, (cell(a, b-HOUR//4, 2),)),
               Change(scope, DAY+ONE, series, (cell(b+HOUR//4, end, 4),)))
    store.apply(changes, store.ticket(changes))
    store.close(end, era=store.era())
    left = finance.history(scope, DAY, DAY+ONE)["summary"]
    right = finance.history(scope, DAY+ONE, DAY+2*ONE)["summary"]
    period = finance.history(scope, DAY, DAY+2*ONE)["summary"]
    assert (left["kwh"], right["kwh"], period["kwh"]) == (2, 4, 9)
    assert [x["energy_maximum"] for x in (left["boundary_bridges"][0], right["boundary_bridges"][0])] == [
        Fraction(".60"), Fraction(".90")]
    assert (period["energy"], period["energy_minimum"], period["energy_maximum"]) == (
        Fraction("1.60"), Fraction("2.20"), Fraction("2.50"))
    assert len(period["trans_civil"]) == 1
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    report = analysis(finance, "grid", DAY, DAY+2*ONE, graph, attested_epochs={scope: [epoch]})
    assert report["groups"]["room"]["Kitchen"]["summary"] == report["devices"][scope] == period
    other = analysis(finance, "grid", DAY, DAY+2*ONE, graph, attested_epochs={scope: []})
    assert other["groups"]["room"]["Kitchen"]["status"] == "unattested_epoch"
    sibling = "equipment:heater"
    other_epoch = epoch+1
    independent = Change(sibling, DAY, Series(sibling, other_epoch), (cell(a, b, 1),))
    store.apply((independent,), store.ticket((independent,)))
    graph["devices"][sibling] = graph["devices"][scope].copy()
    duo = analysis(finance, "grid", DAY, DAY+ONE, graph, attested_epochs={scope: [epoch], sibling: [other_epoch]})
    summary = duo["groups"]["room"]["Kitchen"]["summary"]
    (boundary,) = summary["boundary_bridges"]
    assert summary["kwh"] == 3 and summary["energy"] == Fraction(".60")
    assert boundary["scope"] == scope and boundary["energy_maximum"] == Fraction(".60")
    assert boundary["kwh_minimum"] == 0 and summary["energy_maximum"] is None
    proof = store.read(scope, DAY+ONE)
    finance.apply({"id": "correct-midnight-price", "contract": {"effective": b, "regime": "base", "correct": True,
                  "payload": {"supplier": "Fixture", "monthly": "0", "prices": {"base": ".20"}}}})
    repriced = finance.history(scope, DAY, DAY+2*ONE)["summary"]
    assert (repriced["kwh"], repriced["total"], repriced["status"]) == (9, Fraction("1.80"), "complete")
    after = store.read(scope, DAY+ONE)
    assert (after.view, after.revision) == (proof.view, proof.revision)
    with store.transaction(write=False) as db:
        assert db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] == 9


def test_linked_statistical_tariff_breakdown_only_prices_an_estimated_subset(tmp_path):
    store, finance, _ = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    finance.apply({"id": "two-rates", "contract": {"effective": a, "regime": "hphc",
                  "payload": {"supplier": "Fixture", "monthly": "0", "hc": "22:00-06:00",
                              "prices": {"hp": ".30", "hc": ".10"}}}})
    entries = [Change("grid", DAY, Series("total", 1, meter="linked"), (cell(a, b, 10),))]
    for category, quantity in (("hp", 7), ("hc", "2.5")):
        register = Series(category, 2, "statistics", "register", category, "linked", False)
        entries.append(Change("grid", DAY, register, (cell(a, b, quantity, quality="statistical"),)))
    store.apply(entries, store.ticket(entries))
    store.close(b, era=store.era())
    report = store.read("grid", DAY)
    assert report.view.kwh == 10
    assert report.cost.estimated == Fraction("2.35") and report.cost.unpriced_kwh == Fraction(".5")
    assert report.cost.justified is None and report.cost.total is None
    assert (report.cost.energy_minimum, report.cost.energy_maximum) == (1, 3)


@pytest.mark.parametrize(("registers", "appliance", "expected"), [
    (True, 0, (10, Decimal("2.40"), "estimated")),
    (True, 1, (9, Decimal("2.30"), "estimated")),
    (True, None, (0, Decimal("0"), "estimated")),
    (True, 4, (6, None, "energy_only")),
    (False, 0, (10, None, "energy_only")),
    (False, None, (0, Decimal("0"), "complete")),
], ids=("p1", "estimated-minus-justified", "estimated-zero", "incompatible-estimate", "indeterminate", "proven-zero"))
def test_disjoint_equipment_residual_preserves_cost_quality(tmp_path, registers, appliance, expected):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    finance.apply({"id": "p1-tariff", "contract": {"effective": a, "regime": "hphc",
                  "payload": {"supplier": "Fixture", "monthly": "31", "hc": "22:00-06:00",
                              "prices": {"hp": ".30", "hc": ".10"}}}})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    split = (cell(a, a+6*HOUR, 3), cell(a+6*HOUR, a+22*HOUR, 7), cell(a+22*HOUR, b, 0))
    main = split if appliance is None and not registers else (cell(a, b, 10),)
    member = split if appliance is None else (cell(a, a+6*HOUR, appliance), cell(a+6*HOUR, b, 0))
    changes = [Change("grid", DAY, total, main), Change(scope, DAY, device, member)]
    if registers:
        for category, quantity in (("hp", 7), ("hc", 3)):
            register = Series(category, 9, "statistics", "register", category, total.meter, False)
            changes.append(Change("grid", DAY, register, (cell(a, b, quantity, quality="statistical"),)))
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    if registers:
        cost = store.read("grid", DAY).cost
        assert (cost.justified, cost.estimated, cost.energy_minimum) == (None, Decimal("2.40"), 1)
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    report = analysis(finance, "grid", DAY, DAY+ONE, graph,
                      attested_epochs={"grid": [total.epoch], scope: [device.epoch]})
    row = report["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == expected


@pytest.mark.parametrize("hc_price", (".10", "0"))
def test_statistical_allocation_cannot_undercut_native_cost_floor(tmp_path, hc_price):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    for hours, price in ((0, ".30"), (12, ".40")):
        finance.apply({"id": f"hphc-{hours}", "contract": {"effective": a+hours*HOUR, "regime": "hphc",
                      "payload": {"supplier": "Fixture", "monthly": "0", "hc": "22:00-06:00",
                                  "prices": {"hp": price, "hc": hc_price}}}})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    changes = [Change("grid", DAY, total, (cell(a, a+11*HOUR, 0), cell(a+11*HOUR, a+13*HOUR, 10),
                                           cell(a+13*HOUR, b, 0))),
               Change(scope, DAY, device, (cell(a, b, 0),))]
    for category, quantity in (("hp", 0), ("hc", 10)):
        register = Series(category, 9, "statistics", "register", category, total.meter, False)
        changes.append(Change("grid", DAY, register, (cell(a, b, quantity, quality="statistical"),)))
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    cost = store.read("grid", DAY).cost
    assert (cost.energy_minimum, cost.energy_maximum) == (3, 4)
    assert (row["kwh"], row["energy"], row["status"]) == (10, None, "energy_only")
    assert cost.estimated is None and cost.justified is None


@pytest.mark.parametrize(("member_at_morning", "spanning", "expected"), [
    (0, False, (None, None, "inconsistent_tariff")),
    (5, False, (5, Decimal(".50"), "complete")),
    (0, True, (5, None, "energy_only")),
], ids=("exact-conflict", "compatible", "indivisible"))
def test_residual_reconciles_measured_quantities_across_price_revisions(tmp_path, member_at_morning,
                                                                spanning, expected):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    midday = a+12*HOUR
    base_price(finance, a, ".10")
    base_price(finance, midday, ".20")
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    main = (cell(a, b, 10),) if spanning else (cell(a, midday, 10), cell(midday, b, 0))
    member = (cell(a, midday, member_at_morning), cell(midday, b, 5-member_at_morning))
    changes = (Change("grid", DAY, total, main), Change(scope, DAY, device, member))
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == expected


@pytest.mark.parametrize(("last", "expected"), [
    (4, (None, None, "inconsistent_tariff")),
    (1, (6, Decimal(".60"), "complete")),
], ids=("shared-budget-conflict", "compatible"))
def test_price_revisions_cannot_spend_the_same_indivisible_energy_twice(tmp_path, last, expected):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    morning, afternoon = a+8*HOUR, a+16*HOUR
    base_price(finance, a, ".10")
    base_price(finance, morning, ".20")
    base_price(finance, afternoon, ".20", monthly="62")
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    changes = (Change("grid", DAY, total, (cell(a, morning, 6), cell(morning, b, 5))),
               Change(scope, DAY, device, (cell(a, morning, 0), cell(morning, afternoon, 4),
                                           cell(afternoon, b, last))))
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == expected


@pytest.mark.parametrize(("category", "origin", "expected"), [
    ("red_hc", "statistics", (10, None, "energy_only")),
    ("red_hp", "statistics", (10, Decimal("4.00"), "estimated")),
    ("red_hc", "direct", (10, None, "energy_only")),
    ("red_hp", "direct", (10, Decimal("4.00"), "complete")),
], ids=("estimated-impossible", "estimated-possible", "measured-impossible", "measured-possible"))
def test_tempo_allocation_respects_the_measured_support_within_money_bounds(tmp_path, category, origin, expected):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    a, b = bounds(DAY, store.zone)
    prices = {"blue_hc": ".10", "blue_hp": ".15", "white_hc": ".10", "white_hp": ".25",
              "red_hc": ".20", "red_hp": ".40"}
    finance.apply({"id": "tempo", "contract": {"effective": a, "regime": "tempo",
                  "payload": {"supplier": "Fixture", "monthly": "0", "prices": prices}},
                  "colors": {str(DAY-ONE): "white", str(DAY): "red"}})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    changes = [Change("grid", DAY, total, (cell(a, a+5*HOUR, 0), cell(a+5*HOUR, a+7*HOUR, 10),
                                           cell(a+7*HOUR, b, 0))),
               Change(scope, DAY, device, (cell(a, b, 0),))]
    for register_category in prices:
        register = Series(register_category, 9, origin, "register", register_category, total.meter, False)
        changes.append(Change("grid", DAY, register, (
            cell(a, b, 10 if register_category == category else 0,
                 quality="statistical" if origin == "statistics" else "measured"),)))
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    cost = store.read("grid", DAY).cost
    minimum = 4 if origin == "direct" and category == "red_hp" else 1
    assert (cost.energy_minimum, cost.energy_maximum) == (minimum, 4)
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == expected


@pytest.mark.parametrize("appliance", tuple(product((0, 5, 10), repeat=4)))
@pytest.mark.parametrize("pricing", ("swapped", "free", "missing", "gap"))
def test_equipment_residual_requires_joint_tariff_support(tmp_path, appliance, pricing):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    if pricing == "free":
        morning, afternoon = ("0", ".20"), (".20", "0")
    elif pricing == "missing":
        morning, afternoon = (None, ".20"), (".20", ".10")
    else:
        morning, afternoon = (".10", ".20"), (".20", ".10")
    for hours, (hc, hp) in ((0, morning), (12, afternoon)):
        finance.apply({"id": f"hphc-{hours}", "contract": {"effective": a+hours*HOUR, "regime": "hphc",
                      "payload": {"supplier": "Fixture", "monthly": "0", "hc": "22:00-06:00",
                                  "prices": {"hp": hp, "hc": hc}}}})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    edges = a, a+6*HOUR, a+12*HOUR, a+22*HOUR, b
    main = (10, 0, 10, 0)  # HC morning, HP morning, HP afternoon, HC afternoon
    changes = [Change(name, DAY, series, tuple(cell(lo, hi, qty)
               for lo, hi, qty in zip(edges, edges[1:], kwh) if not (pricing == "gap" and name == scope and lo == a)))
               for name, series, kwh in (("grid", total, main), (scope, device, appliance))]
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    # Independent reference: the branch must fit each of these four fixed
    # slots, whether or not its marginal totals and priced totals happen to fit.
    remainder = tuple(limit-qty for limit, qty in zip(main, appliance))
    if pricing == "gap":
        expected = (None, None, "unavailable")
    elif sum(remainder) < 0:
        expected = (None, None, "inconsistent")
    elif min(remainder) < 0:
        expected = (None, None, "inconsistent_tariff")
    elif pricing == "missing":
        expected = (sum(remainder), None, "energy_only")
    else:
        expected = (sum(remainder), Decimal(morning[0])*remainder[0] + Decimal(afternoon[1])*remainder[2], "complete")
    assert (row["kwh"], row["energy"], row["status"]) == expected


@pytest.mark.parametrize(("begin", "end", "expected"), [
    (0, 6, (15, None, "energy_only")),
    (6, 22, (15, Decimal("2.50"), "complete")),
    (8, 10, (15, Decimal("2.50"), "complete")),
])
def test_equipment_cannot_use_flexibility_from_an_incompatible_tariff_model(tmp_path, begin, end, expected):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    finance.apply({"id": "hphc", "contract": {"effective": a, "regime": "hphc",
                  "payload": {"supplier": "Fixture", "monthly": "0", "hc": "22:00-06:00",
                              "prices": {"hp": ".30", "hc": ".10"}}}})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    start, stop = a+begin*HOUR, a+end*HOUR
    usage = tuple(cell(lo, hi, qty) for lo, hi, qty in ((a, start, 0), (start, stop, 5), (stop, b, 0)) if lo < hi)
    changes = [Change("grid", DAY, total, (cell(a, a+22*HOUR, 10), cell(a+22*HOUR, b, 10))),
               Change(scope, DAY, device, usage)]
    for category in ("hp", "hc"):
        register = Series(category, 9, "direct", "register", category, total.meter, False)
        changes.append(Change("grid", DAY, register, (cell(a, b, 10),)))
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    assert store.read("grid", DAY).cost.justified == 4
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    # All measured 10 kWh at night belong to late HC, so the model puts
    # the first block in HP. The device's morning HC cannot fit both proofs.
    assert (row["kwh"], row["energy"], row["status"]) == expected


def test_residual_cannot_spend_a_quantity_from_another_interval_at_the_same_tariff(tmp_path):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    base_price(finance, a, ".10")
    base_price(finance, a+12*HOUR, ".20")
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    edges = a, a+6*HOUR, a+12*HOUR, b
    changes = [Change(name, DAY, series, tuple(cell(lo, hi, qty) for lo, hi, qty in zip(edges, edges[1:], qtys)))
               for name, series, qtys in (("grid", total, (10, 0, 10)), (scope, device, (0, 5, 0)))]
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == (None, None, "inconsistent_tariff")


@pytest.mark.parametrize("case", ("same-color", "different-colors", "contradictory-measured", "contradictory-estimated"))
def test_tempo_registers_cannot_refute_native_tariff_proof(tmp_path, case):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    a, b = bounds(DAY, store.zone)
    prices = {"blue_hc": ".10", "blue_hp": ".15", "white_hc": ".20", "white_hp": ".25",
              "red_hc": ".20", "red_hp": ".20"}
    if case == "same-color":
        prices = {category: ".10" if category.endswith("_hc") else ".15" for category in prices}
    colors = {str(DAY-ONE): "white"}
    if case.startswith("contradictory"):
        colors[str(DAY)] = "red"
    finance.apply({"id": "tempo", "contract": {"effective": a, "regime": "tempo",
                  "payload": {"supplier": "Fixture", "monthly": "0", "prices": prices}}, "colors": colors})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    if case.startswith("contradictory"):
        native = (cell(a, a+5*HOUR, 0), cell(a+5*HOUR, a+7*HOUR, 10), cell(a+7*HOUR, b, 0))
        claimed = {"red_hc": 10}
    else:
        native = (cell(a, a+6*HOUR, 0), cell(a+6*HOUR, a+22*HOUR, 5), cell(a+22*HOUR, b, 5))
        claimed = {"blue_hp": 5, "blue_hc" if case == "same-color" else "red_hc": 5}
    changes = [Change("grid", DAY, total, native), Change(scope, DAY, device, (cell(a, b, 0),))]
    statistical = case == "contradictory-estimated"
    for category in prices:
        register = Series(category, 9, "statistics" if statistical else "direct", "register",
                          category, total.meter, False)
        changes.append(Change("grid", DAY, register, (cell(a, b, claimed.get(category, 0),
                      quality="statistical" if statistical else "measured"),)))
        branch_register = Series(category, 9, "direct", "register", category, device.meter, False)
        changes.append(Change(scope, DAY, branch_register, (cell(a, b, 0),)))
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    cost = store.read("grid", DAY).cost
    if case == "same-color":
        assert (cost.total, cost.partition_excess_kwh) == (Decimal("1.25"), None)
    elif statistical:
        assert (cost.justified, cost.total, cost.partition_excess_kwh) == (2, 2, None)
    else:
        assert (cost.justified, cost.total) == (2 if case == "contradictory-measured" else None, None)
        assert cost.partition_excess_kwh
        day = finance.history("grid", DAY, DAY+ONE)["days"][0]
        assert day["energy_status"] == "conflict" and day["status"] != "complete"
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    if case == "same-color":
        assert (row["kwh"], row["energy"], row["status"]) == (10, Decimal("1.25"), "complete")
    else:
        assert (row["kwh"], row["energy"], row["status"]) == (10, None, "energy_only")


@pytest.mark.parametrize(("quality", "later_quality", "excess"), [
    ("measured", "measured", 5),
    ("measured", "estimated", 5),
    ("estimated", "estimated", None),
])
def test_estimated_fragment_cannot_hide_a_measured_tariff_conflict(tmp_path, quality, later_quality, excess):
    store, finance, ids = setup(tmp_path / "entry", zone="Europe/Paris")
    a, b = bounds(DAY, store.zone)
    prices = {f"{color}_{period}": price for color in ("blue", "white", "red")
              for period, price in (("hc", ".20"), ("hp", ".30"))}
    finance.apply({"id": "tempo", "contract": {"effective": a, "regime": "tempo",
                  "payload": {"supplier": "Fixture", "monthly": "0", "prices": prices}},
                  "colors": {str(DAY-ONE): "red", str(DAY): "red"}})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    cells = (cell(a, a+6*HOUR, 0), cell(a+6*HOUR, a+7*HOUR, 5),
             cell(a+7*HOUR, a+22*HOUR, 0), cell(a+22*HOUR, b, 10))
    target = proof_id(View((Group(total, cells),)))
    partition = Series("hc-partition", 9, role="partition", category="red_hc", target=target)
    changes = [Change("grid", DAY, total, cells), Change(scope, DAY, device, (cell(a, b, 0),)),
               Change("grid", DAY, partition, (cell(a, a+7*HOUR, 5, quality=quality),
                                              cell(a+22*HOUR, a+23*HOUR, 1, quality=later_quality)))]
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    cost = store.read("grid", DAY).cost
    expected_total = None if excess else Decimal("3.50")
    assert (cost.justified, cost.partition_excess_kwh, cost.total) == (Decimal("3.50"), excess, expected_total)
    projected = finance.history("grid", DAY, DAY+ONE)["days"][0]
    assert projected["energy_status"] == ("conflict" if excess else "complete")
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == (
        15, expected_total, "energy_only" if excess else "complete")


def test_fixed_branch_can_share_a_register_budget_across_two_native_cells(tmp_path):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    finance.apply({"id": "hphc", "contract": {"effective": a, "regime": "hphc",
                  "payload": {"supplier": "Fixture", "monthly": "0", "hc": "22:00-06:00",
                              "prices": {"hp": ".30", "hc": ".10"}}}})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    changes = [Change("grid", DAY, total, (cell(a, a+12*HOUR, 10), cell(a+12*HOUR, b, 10))),
               Change(scope, DAY, device, (cell(a, a+8*HOUR, 0), cell(a+8*HOUR, a+10*HOUR, 5),
                                          cell(a+10*HOUR, b, 0)))]
    for category, kwh in (("hp", 20), ("hc", 0)):
        register = Series(category, 9, "direct", "register", category, total.meter, False)
        changes.append(Change("grid", DAY, register, (cell(a, b, kwh),)))
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    graph = {"reference": "grid", "disjoint": True,
             "devices": {scope: {"room": "Kitchen", "category": "", "include": True, "parent": None}}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == (15, Decimal("4.50"), "complete")


@pytest.mark.parametrize(("same_slot", "expected"), [
    (True, (None, None, "inconsistent_tariff")),
    (False, (7, Decimal(".70"), "complete")),
])
def test_equipment_branches_must_fit_the_tariffs_together(tmp_path, same_slot, expected):
    store, finance, ids = setup(tmp_path / "entry")
    a, b = bounds(DAY, store.zone)
    for hours, prices in ((0, {"hc": ".10", "hp": ".20"}), (12, {"hc": ".20", "hp": ".10"})):
        finance.apply({"id": f"hphc-{hours}", "contract": {"effective": a+hours*HOUR, "regime": "hphc",
                      "payload": {"supplier": "Fixture", "monthly": "0", "hc": "22:00-06:00", "prices": prices}}})
    scope, device = store.series(ids["equipment:oven"])
    _, total = store.series(ids["energy"])
    other_scope = "equipment:heater"
    other = Series(other_scope, 99)
    edges = a, a+6*HOUR, a+12*HOUR, a+22*HOUR, b
    changes = [Change(name, DAY, series, tuple(cell(lo, hi, qty) for lo, hi, qty in zip(edges, edges[1:], kwh)))
               for name, series, kwh in (("grid", total, (10, 0, 10, 0)), (scope, device, (7, 0, 0, 0)),
                                         (other_scope, other, (6, 0, 0, 0) if same_slot else (0, 0, 6, 0)))]
    store.apply(changes, store.ticket(changes))
    store.close(b, era=store.era())
    graph = {"reference": "grid", "disjoint": True,
             "devices": {key: {"room": "Kitchen", "category": "", "include": True, "parent": None}
                         for key in (scope, other_scope)}}
    row = analysis(finance, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert (row["kwh"], row["energy"], row["status"]) == expected


def test_previous_lab_format_is_refused_without_changes(tmp_path):
    class C2(HAStore):
        application_id = 0x454C4E35
        storage_version = 5
        filename = "nucleus-v5.sqlite"

    path = tmp_path / "entry"
    current = store_at(path)
    previous = C2(path, entry_id=current.entry_id, zone="Europe/Paris", mode="local",
                  policy=current.policy, thresholds=current.thresholds)
    previous.initialize()
    old = {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in path.iterdir()}
    with pytest.raises(TransitionRequired):
        current.initialize()
    assert old == {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in path.iterdir()}
