"""Retained nucleus witnesses for the historical R1 defects."""

from fractions import Fraction as F

import pytest

from tests.test_nucleus_n2 import J, RAW, STAT, Lab


@pytest.mark.parametrize("delay", [0, 5, 91], ids=["recent", "apres-brut", "archive"])
@pytest.mark.parametrize("action", ["correction-prix", "rejeu-identique"])
def test_r1_defects(delay, action, tmp_path):
    lab = Lab(tmp_path / "new.sqlite")
    lab.price(".30", day=J.replace(month=1, day=1))
    prefix = [("05:01", "05:12", 2), ("07:10", "07:30", 5)]

    def recorder(points):
        lab.put(points, s=RAW)

    recorder(prefix)
    points = [("07:00", 100), ("07:20", 101)]
    lab.points(points)
    assert lab.q()[1] == F(".90")
    if delay:
        lab.purge(delay)
    if action == "correction-prix":
        recorder(prefix + [("07:30", "07:50", 3)])
        lab.price(".40", day=J.replace(month=1, day=1), version=2)
        expected = F("1.20")
    else:
        lab.price(".55", at="08:00")
        recorder(prefix)
        expected = F(".90")
    assert lab.q() == (3, expected)
    new = lab.read()
    assert new.cost.unpriced_kwh == 0
    assert {g.series.origin for g in new.view.native} == {"direct", "recorder"}


def test_partition_hr_repricing_intentional_divergence(tmp_path):
    lab = Lab(tmp_path / "new.sqlite")
    lab.price(".30", day=J.replace(month=1, day=1))
    statistics = [(0, 1, 1), (1, 2, 1)]
    lab.put(statistics, s=STAT)
    points = [("03:00", 100), ("03:20", 101)]
    lab.points(points)
    lab.purge()
    lab.price(".20", day=J.replace(month=1, day=1), version=2)
    lab.price(".30", at="01:00")
    n2 = lab.read()
    assert (n2.view.kwh, n2.cost.justified, n2.cost.unpriced_kwh) == (3, F(".80"), 0)
    assert sum(v for (origin, _), v in n2.coverage.items() if origin == "statistics") // 60_000_000 == 120
