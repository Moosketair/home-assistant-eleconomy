"""Revisions and contradictory tariff evidence, on isolated synthetic SQLite."""

from datetime import timedelta
from dataclasses import replace
from fractions import Fraction as F
from itertools import permutations

import pytest

from custom_components.eleconomy.nucleus.proofs import Series, proof_id
from custom_components.eleconomy.nucleus.store import Stale
from tests.test_nucleus_n2 import CURVE, J, OFF, Lab


@pytest.mark.parametrize("curve_first", (False, True), ids=("withdraw-then-curve", "curve-then-withdraw"))
@pytest.mark.parametrize("age", (0, 91), ids=("recent", "purged"))
def test_official_withdrawal_preserves_newer_curve(curve_first, age, tmp_path):
    lab = Lab(tmp_path / "revision.sqlite", "enedis")
    lab.price()
    lab.put([(0, 24, 10)], s=OFF)
    window = (lab.at(0), lab.at(1))
    withdraw = lab.change([], s=OFF, version=1, correct=window)
    curve = lab.change([(0, 1, 1)], s=CURVE, version=2, correct=window, quality="corrected")
    order = (curve, withdraw) if curve_first else (withdraw, curve)
    lab.apply(order[0])
    if age:
        lab.purge(age)
    lab.reopen()
    lab.apply(order[1])
    before = lab.reopen().read("grid", J)
    assert (before.view.kwh, before.cost.justified) == (1, F(".20"))
    assert before.view.native[0].cells == curve.cells
    assert lab.apply(withdraw) == lab.apply(curve) == 0
    with pytest.raises(Stale):
        lab.put([(0, 1, 2)], s=CURVE)
    assert lab.read() == before


def test_tempo_linked_conflict_keeps_reference_subtotal(tmp_path):
    lab = Lab(tmp_path / "tempo.sqlite")
    yesterday = J-timedelta(days=1)
    lab.price({"red_hp": ".50", "red_hc": ".20", "blue_hc": ".10"},
              regime="tempo", monthly="0", day=yesterday)
    for day in (yesterday, J):
        lab.store.set_color(day, "red", era=0)
    lab.put([(0, 6, 0), (6, 22, 2), (22, 24, 2)])
    attached = Series("fixture-register", 1, role="partition", category="blue_hc",
                      target=proof_id(lab.read().view))
    lab.put([(22, 23, 1)], s=attached)
    lab.close()
    lab.purge()
    result = lab.reopen().read("grid", J)
    assert result.view.kwh == 4 and result.view.alternative[0].series == attached
    assert result.cost.categories == {"red_hp": 2, "red_hc": 2}
    assert result.cost.justified == F("1.40") and result.cost.estimated is None
    assert result.cost.total is None and "partition_conflict" in result.cost.missing
    assert result.cost.partition_excess_kwh == 1
    assert result.cost.estimated_kwh == result.cost.unpriced_kwh == 0


@pytest.mark.parametrize("order", list(permutations(("early", "late", "withdraw"))))
def test_older_withdrawal_compares_only_intersecting_curve_cells(order, tmp_path):
    lab = Lab(tmp_path / "permutation.sqlite", "enedis")
    lab.price()
    lab.put([(0, 24, 10)], s=OFF)
    events = {
        "early": lab.change([(0, 1, 3)], s=CURVE, version=1, correct=(lab.at(0), lab.at(1))),
        "late": lab.change([(1, 2, 1)], s=CURVE, version=3, correct=(lab.at(1), lab.at(2))),
        "withdraw": lab.change([], s=OFF, version=2, correct=(lab.at(0), lab.at(2))),
    }
    for name in order:
        lab.apply(events[name])
    lab.purge()
    r = lab.reopen().read("grid", J)
    assert (r.view.kwh, r.cost.justified) == (1, F(".20"))
    assert r.view.native[0].cells == events["late"].cells
    assert all(lab.apply(events[name]) == 0 for name in reversed(order))
    assert lab.read() == r


@pytest.mark.parametrize("withdraw_first", (False, True))
def test_withdrawal_keeps_disjoint_older_curve_cells(withdraw_first, tmp_path):
    lab = Lab(tmp_path / "partial.sqlite", "enedis")
    lab.price()
    lab.put([(0, 24, 10)], s=OFF)
    curve = lab.change([(0, 1, 3), (2, 3, 2)], s=CURVE, version=1, correct=(lab.at(0), lab.at(3)))
    withdraw = lab.change([], s=OFF, version=2, correct=(lab.at(0), lab.at(1)))
    for event in ((withdraw, curve) if withdraw_first else (curve, withdraw)):
        lab.apply(event)
    r = lab.reopen().read("grid", J)
    assert r.view.native[0].cells == curve.cells[1:]
    assert (r.view.kwh, r.cost.justified) == (2, F(".40"))
    assert lab.apply(curve) == 0


@pytest.mark.parametrize("authority", ("", "another-authority"))
@pytest.mark.parametrize("withdraw_first", (False, True))
def test_withdrawal_does_not_compare_unrelated_revisions(authority, withdraw_first, tmp_path):
    lab = Lab(tmp_path / "authority.sqlite", "enedis")
    lab.price()
    lab.put([(0, 24, 10)], s=OFF)
    foreign = replace(CURVE, source="other-provider", authority=authority)
    candidate = lab.change([(0, 1, 1)], s=foreign)
    withdraw = lab.change([], s=OFF, version=9, correct=(lab.at(0), lab.at(1)))
    for change in ((withdraw, candidate) if withdraw_first else (candidate, withdraw)):
        lab.apply(change)
    r = lab.reopen().read("grid", J)
    assert r.view.native[0].series == foreign and r.view.kwh == 1 and r.cost.justified == F(".20")


def test_independent_hybrid_comparison_keeps_exact_official_total(tmp_path):
    lab = Lab(tmp_path / "hybrid.sqlite", "hybrid")
    lab.price(monthly="0")
    lab.put([(0, 24, 15)])
    lab.put([(0, 24, 10)], s=OFF)
    lab.close()
    r = lab.read()
    assert r.view.kwh == 10 and r.local.kwh == 15
    assert r.difference()[0] == -5
    assert r.cost.total == 2 and r.local_cost.justified == 3
    assert not r.cost.missing and r.cost.partition_excess_kwh is None


def test_withdrawn_series_cannot_switch_revision_authority(tmp_path):
    lab = Lab(tmp_path / "binding.sqlite", "enedis")
    lab.price()
    lab.put([(0, 1, 1)], s=CURVE)
    lab.put([(0, 24, 10)], s=OFF)
    lab.put([], s=OFF, version=1, correct=(lab.at(0), lab.at(1)))
    lab.purge()
    assert lab.reopen().read("grid", J).view.kwh is None
    with pytest.raises(ValueError):
        lab.put([(0, 1, 1)], s=replace(CURVE, authority="unrelated"))
    assert lab.q() == (None, None)


def test_unbound_corrective_candidate_payload_expires(tmp_path):
    lab = Lab(tmp_path / "expiry.sqlite", "enedis")
    lab.price()
    lab.put([(0, 24, 10)], s=OFF)
    lab.put([(0, 1, 1)], s=replace(CURVE, authority=""), version=1, correct=(lab.at(0), lab.at(1)))
    assert lab.purge() == 1
    assert lab.reopen().read("grid", J).view.kwh == 10
    with lab.store._tx() as db:
        assert db.execute("SELECT version,payload FROM packets").fetchall() == [(1, None)]


def test_linked_quantities_cannot_move_into_a_proven_zero_period(tmp_path):
    lab = Lab(tmp_path / "support.sqlite")
    lab.hc({"hp": ".20", "hc": ".10"}, monthly="0")
    lab.hc({"hp": ".40", "hc": ".10"}, at="12:00", monthly="0")
    lab.put([(0, 6, 2), (6, 12, 2), (12, 24, 0)])
    target = proof_id(lab.read().view)
    hc = Series("claim-hc", 1, role="partition", category="hc", target=target)
    hp = Series("claim-hp", 1, role="partition", category="hp", target=target)
    lab.apply(lab.change([(0, 6, 2)], s=hc), lab.change([(12, 22, 2)], s=hp))
    lab.close()
    r = lab.reopen().read("grid", J)
    assert r.view.kwh == 4 and r.cost.justified == F(".60")
    assert r.cost.total is None and "partition_conflict" in r.cost.missing


def test_estimated_claim_is_not_a_proven_contradiction(tmp_path):
    lab = Lab(tmp_path / "estimate.sqlite")
    lab.price({"red_hp": ".50", "red_hc": ".20", "blue_hc": ".10"},
              regime="tempo", monthly="0", day=J-timedelta(days=1))
    for day in (J-timedelta(days=1), J):
        lab.store.set_color(day, "red", era=0)
    lab.put([(0, 6, 0), (6, 22, 2), (22, 24, 2)])
    attached = Series("estimated-register", 1, role="partition", category="blue_hc",
                      target=proof_id(lab.read().view))
    lab.put([(22, 23, 1)], s=attached, quality="estimated")
    lab.close()
    r = lab.read()
    assert r.cost.total == F("1.40") and "partition_conflict" not in r.cost.missing


@pytest.mark.parametrize("curve_first", (False, True))
def test_equal_revision_withdrawal_wins_only_on_overlap(curve_first, tmp_path):
    lab = Lab(tmp_path / "equal.sqlite", "enedis")
    lab.price()
    lab.put([(0, 24, 10)], s=OFF)
    curve = lab.change([(0, 2, 1), (2, 3, 2)], s=CURVE, version=1, correct=(lab.at(0), lab.at(3)))
    withdraw = lab.change([], s=OFF, version=1, correct=(lab.at(1), lab.at(2)))
    first, second = (curve, withdraw) if curve_first else (withdraw, curve)
    lab.apply(first)
    lab.purge()
    lab.reopen()
    lab.apply(second)
    r = lab.reopen().read("grid", J)
    assert r.view.native[0].cells == curve.cells[1:]
    assert (r.view.kwh, r.cost.justified) == (2, F(".40"))
    assert lab.apply(curve) == lab.apply(withdraw) == 0
    assert lab.read() == r


def test_linked_fragments_share_one_measured_cap(tmp_path):
    lab = Lab(tmp_path / "shared-cap.sqlite")
    lab.hc({"hp": ".20", "hc": ".10"}, monthly="0")
    lab.hc({"hp": ".40", "hc": ".10"}, at="12:00", monthly="0")
    lab.put([(0, 6, 2), (6, 12, 2), (12, 22, 1), (22, 24, 0)])
    target = proof_id(lab.read().view)
    hc = Series("claim-hc", 1, role="partition", category="hc", target=target)
    hp = Series("claim-hp", 1, role="partition", category="hp", target=target)
    lab.apply(lab.change([(0, 6, 2)], s=hc), lab.change([(6, 12, 1), (12, 14, 1), (14, 22, 1)], s=hp))
    lab.close()
    r = lab.reopen().read("grid", J)
    assert r.view.kwh == 5 and r.cost.justified == F("1")
    assert r.cost.partition_excess_kwh == 1 and r.cost.total is None


@pytest.mark.parametrize(("wide_claim", "excess", "total"), (
    (F("1.5"), F(".5"), None),
    (F("1"), None, F("1")),
), ids=("over-budget", "exact-budget"))
def test_linked_fragments_share_a_cap_across_two_native_cells(wide_claim, excess, total, tmp_path):
    lab = Lab(tmp_path / "shared-two-cell-cap.sqlite")
    lab.hc({"hp": ".20", "hc": ".10"}, monthly="0")
    lab.hc({"hp": ".40", "hc": ".10"}, at="12:00", monthly="0")
    lab.put([(0, 6, 2), (6, 12, 0), (12, 14, 1), (14, 22, 1), (22, 24, 0)])
    hp = Series("claim-hp", 1, role="partition", category="hp", target=proof_id(lab.read().view))
    # The disjoint claims both use the first native cell; the wider claim
    # also uses the second. Neither claim alone exceeds its measured cap.
    lab.put([(12, 13, 1), (13, 22, wide_claim)], s=hp)
    lab.close()
    lab.purge()
    r = lab.reopen().read("grid", J)
    assert r.view.kwh == 4 and r.view.alternative[0].series == hp
    assert r.cost.justified == F("1")
    assert r.cost.partition_excess_kwh == excess
    assert ("partition_conflict" in r.cost.missing) == (excess is not None)
    assert r.cost.total == total


def test_deferred_estimate_does_not_hide_measured_claim(tmp_path):
    lab = Lab(tmp_path / "mixed-deferred.sqlite")
    yesterday = J-timedelta(days=1)
    lab.price({"red_hp": ".50", "red_hc": ".20", "blue_hc": ".10"},
              regime="tempo", monthly="0", day=yesterday)
    for day in (yesterday, J):
        lab.store.set_color(day, "red", era=0)
    lab.put([(0, 6, 0), (6, 22, 2), (22, 24, 2)])
    blue = Series("deferred", 1, role="partition", category="blue_hc",
                  target=proof_id(lab.read().view), calendar=False)
    lab.put([lab.change([(22, 23, 1)], s=blue).cells[0],
             lab.change([(23, 24, 1)], s=blue, quality="estimated").cells[0]], s=blue)
    lab.close()
    r = lab.reopen().read("grid", J)
    assert r.view.kwh == 4 and r.cost.justified == F("1.40")
    assert r.cost.partition_excess_kwh == 1 and r.cost.total is None


def test_linked_subset_is_not_an_upper_bound_for_reference(tmp_path):
    lab = Lab(tmp_path / "subset.sqlite")
    lab.price(monthly="0")
    lab.put([(0, 24, 2)])
    subset = Series("unclassified-subset", 1, role="partition", target=proof_id(lab.read().view))
    lab.put([(0, 24, 1)], s=subset)
    lab.close()
    r = lab.reopen().read("grid", J)
    assert r.view.kwh == 2 and r.cost.total == F(".40")
    assert r.cost.partition_excess_kwh is None and "partition_conflict" not in r.cost.missing
