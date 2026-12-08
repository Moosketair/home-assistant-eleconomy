"""Replay the same evidence in two separate laboratory SQLite engines."""

from decimal import Decimal
from datetime import timedelta
from fractions import Fraction as F

import pytest

from custom_components.eleconomy.engine.model import Reading, Span
from tests.test_finance import build, contract, read
from tests.test_nucleus_n2 import J, RAW, STAT, Lab


def minutes(result, field):
    return result[field] // 60_000_000


@pytest.mark.parametrize("delay", [0, 5, 91], ids=["recent", "apres-brut", "archive"])
@pytest.mark.parametrize("action", ["correction-prix", "rejeu-identique"])
def test_r1_defects(delay, action, tmp_path):
    old, finance, ids = build(tmp_path)
    lab = Lab(tmp_path / "new.sqlite")
    epoch = ids["energy"]
    contract(finance, "2026-01-01", prices={"base": ".30"})
    lab.price(".30", day=J.replace(month=1, day=1))
    prefix = [("05:01", "05:12", 2), ("07:10", "07:30", 5)]

    def recorder(points):
        lab.put(points, s=RAW)
        old.import_day(epoch, J, "recorder",
                       [Span(lab.at(a), lab.at(b), Decimal(q)) for a, b, q in points])

    recorder(prefix)
    points = [("07:00", 100), ("07:20", 101)]
    lab.points(points)
    old.ingest([(epoch, Reading(lab.at(a), Decimal(v))) for a, v in points])
    assert old.recalculate(str(J))
    assert read(finance, J)["energy"] == lab.q()[1] == F(".90")
    if delay:
        old.purge(lab.at("12:00", J+timedelta(days=delay)))
        lab.purge(delay)
    if action == "correction-prix":
        recorder(prefix + [("07:30", "07:50", 3)])
        contract(finance, "2026-01-01", prices={"base": ".40"}, correct=True)
        lab.price(".40", day=J.replace(month=1, day=1), version=2)
        expected = F("1.20")
    else:
        contract(finance, f"{J}T08:00", prices={"base": ".55"})
        lab.price(".55", at="08:00")
        old.queue_recalculation(str(J), str(J+timedelta(days=1)), lab.at("20:00"))
        recorder(prefix)
        expected = F(".90")
    during = read(finance, J)
    assert lab.q() == (3, expected)
    assert during["energy"] == (expected if delay else None)
    assert during["kwh"] == (None if action == "rejeu-identique" and not delay else 3)
    assert old.recalculate(str(J))
    after = read(finance, J)
    new = lab.read()
    assert (after["kwh"], after["energy"], after["unpriced_kwh"]) == (new.view.kwh, expected, new.cost.unpriced_kwh)
    assert minutes(after, "coverage_us") == 31
    assert {g.series.origin for g in new.view.native} == {"direct", "recorder"}


def test_partition_hr_repricing_intentional_divergence(tmp_path):
    old, finance, ids = build(tmp_path)
    lab = Lab(tmp_path / "new.sqlite")
    epoch = ids["energy"]
    contract(finance, "2026-01-01", prices={"base": ".30"})
    lab.price(".30", day=J.replace(month=1, day=1))
    statistics = [(0, 1, 1), (1, 2, 1)]
    old.import_day(epoch, J, "statistics", [
        Span(lab.at(a), lab.at(b), Decimal(q), "recorder_unverified") for a, b, q in statistics])
    lab.put(statistics, s=STAT)
    points = [("03:00", 100), ("03:20", 101)]
    old.ingest([(epoch, Reading(lab.at(a), Decimal(v))) for a, v in points])
    lab.points(points)
    old.recalculate(str(J))
    assert read(finance, J)["energy"] == lab.q()[1] == F(".90")
    old.purge(lab.at("12:00", J+timedelta(days=91)))
    lab.purge()
    assert read(finance, J)["energy"] == lab.q()[1] == F(".90")
    contract(finance, "2026-01-01", prices={"base": ".20"}, correct=True)
    lab.price(".20", day=J.replace(month=1, day=1), version=2)
    contract(finance, f"{J}T01:00", prices={"base": ".30"})
    lab.price(".30", at="01:00")
    r1, n2 = read(finance, J), lab.read()
    assert (r1["kwh"], r1["energy"], r1["unpriced_kwh"]) == (3, F(".30"), 2)
    assert (n2.view.kwh, n2.cost.justified, n2.cost.unpriced_kwh) == (3, F(".80"), 0)
    assert minutes(r1, "statistical_coverage_us") == sum(
        v for (origin, _), v in n2.coverage.items() if origin == "statistics") // 60_000_000 == 120
