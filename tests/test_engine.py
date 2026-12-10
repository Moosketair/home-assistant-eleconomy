"""Shared units and timestamps; energy proofs are covered by the nucleus suite."""

from datetime import datetime
from decimal import Decimal

import pytest

from custom_components.eleconomy.engine.model import kind, measure, stamp


@pytest.mark.parametrize("unit,value,cls,state,expected", [
    ("Wh", 1200, "energy", "total_increasing", "1.2"),
    ("kWh", 1.2, "energy", "total", "1.2"),
    ("W", 1200, "power", "measurement", "1.2"),
    ("kW", 1.2, "power", "measurement", "1.2"),
    ("°F", 68, "temperature", "measurement", "20"),
])
def test_units(unit, value, cls, state, expected):
    assert kind(unit, cls, state) == cls
    assert measure(value, unit, cls) == Decimal(expected)


@pytest.mark.parametrize("unit,cls,state", [
    ("VA", "power", "measurement"), ("W", "apparent_power", "measurement"),
    ("kWh", "energy", "measurement"), ("kWh", None, "total_increasing"),
])
def test_incompatible(unit, cls, state):
    assert kind(unit, cls, state) is None


def test_timestamp_requires_offset():
    with pytest.raises(ValueError, match="Naive timestamp"):
        stamp(datetime(2026, 11, 1))
