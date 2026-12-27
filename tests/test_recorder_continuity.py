"""Recorder frontier reopens with a veto, not with missing observations."""

from datetime import timedelta
from decimal import Decimal

import pytest

from custom_components.eleconomy import recorder_port
from custom_components.eleconomy.engine.model import HOUR, Policy, instant
from tests.test_collection_p1 import DAY_HOURS, UTC, recorder_cut  # noqa: F401
from tests.test_collection_recovery import DAY, METER, configured, open_store

pytestmark = pytest.mark.ha
MINUTE = HOUR // 60
MIDNIGHT = DAY_HOURS
TOMORROW = DAY + timedelta(days=1)


@pytest.mark.parametrize("case", ["missing_frontier", "recorded_gap", "retained_frontier", "reset_in_gap"])
def test_recorder_frontier_after_external_purge(recorder_cut, tmp_path, case):
    from homeassistant.helpers.recorder import DATA_INSTANCE

    before = [(MIDNIGHT - 10*MINUTE, 19), (MIDNIGHT, 20)]
    after = [(MIDNIGHT + 20*MINUTE, 21), (MIDNIGHT + 30*MINUTE, 22)]
    purge = True
    expected_support = ((MIDNIGHT + 20*MINUTE, MIDNIGHT + 30*MINUTE),)
    if case == "missing_frontier":
        after.insert(0, (MIDNIGHT + 5*MINUTE, "unavailable"))
    elif case == "recorded_gap":
        before[-1] = (MIDNIGHT, "unavailable")
    elif case == "retained_frontier":
        purge = False
        expected_support = ((MIDNIGHT, MIDNIGHT + 30*MINUTE),)
    else:
        reset = instant(MIDNIGHT + 5*MINUTE).isoformat()
        after = [(MIDNIGHT + 20*MINUTE, 0, reset), (MIDNIGHT + 25*MINUTE, 20, reset),
                 (MIDNIGHT + 30*MINUTE, 21, reset)]
        expected_support = ((MIDNIGHT + 25*MINUTE, MIDNIGHT + 30*MINUTE),)
    hass = recorder_cut(raw=before + after)
    path = tmp_path/"entry.nucleus.sqlite"
    store, epochs = configured(path, METER)
    epoch = epochs["energy"]
    policy = Policy(max_kw=Decimal(250))

    def replay(store, day):
        window = recorder_port.fetch(hass, METER, policy, day, UTC, True, 0,
                                     counter_boundary=store.recorder_boundary(epoch))
        store.import_day(epoch, day, "recorder", window.get("recorder", ()), physical_cut=window.physical_cut)

    replay(store, DAY)
    frontier = store.recorder_boundary(epoch)
    assert frontier.point.at == MIDNIGHT
    assert (frontier.point.value is None) == (case == "recorded_gap")
    store.finish_collection()
    if purge:
        with hass.data[DATA_INSTANCE].engine.begin() as db:
            db.exec_driver_sql("DELETE FROM states WHERE last_updated_ts < ?", ((MIDNIGHT+20*MINUTE)/1_000_000,))
    store = open_store(path)
    store.begin_collection((METER,))
    store.configure((METER,), MIDNIGHT, {}, None, {}, {}, {})
    assert store.recorder_boundary(epoch) == frontier
    replay(store, TOMORROW)
    view = store.read("grid", TOMORROW).view
    assert (view.kwh, view.support) == (1 if purge else 2, expected_support)
    store.finish_collection()


@pytest.mark.parametrize("purge", [False, True])
def test_recorder_frontier_preserves_a_known_outlier(recorder_cut, tmp_path, purge):
    from homeassistant.helpers.recorder import DATA_INSTANCE

    hass = recorder_cut(raw=[
        (MIDNIGHT - MINUTE, 20), (MIDNIGHT, 70), (MIDNIGHT + MINUTE, 71),
        (MIDNIGHT + 2*MINUTE, 72), (MIDNIGHT + 3*MINUTE, 20), (MIDNIGHT + 4*MINUTE, 22),
    ])
    path = tmp_path/"entry.nucleus.sqlite"
    store, epochs = configured(path, METER)
    epoch = epochs["energy"]
    policy = Policy(max_kw=Decimal(250))

    def replay(store, day):
        window = recorder_port.fetch(hass, METER, policy, day, UTC, True, 0,
                                     counter_boundary=store.recorder_boundary(epoch))
        store.import_day(epoch, day, "recorder", window.get("recorder", ()), physical_cut=window.physical_cut)

    replay(store, DAY)
    frontier = store.recorder_boundary(epoch).point
    assert (frontier.at, frontier.counter.level, frontier.counter.broken) == (MIDNIGHT, 20, "outlier")
    store.finish_collection()
    if purge:
        with hass.data[DATA_INSTANCE].engine.begin() as db:
            db.exec_driver_sql("DELETE FROM states WHERE last_updated_ts <= ?", (MIDNIGHT/1_000_000,))
    store = open_store(path)
    store.begin_collection((METER,))
    store.configure((METER,), MIDNIGHT, {}, None, {}, {}, {})
    replay(store, TOMORROW)
    view = store.read("grid", TOMORROW).view
    assert (view.kwh, view.support) == (2, ((MIDNIGHT + 3*MINUTE, MIDNIGHT + 4*MINUTE),))
    store.finish_collection()
