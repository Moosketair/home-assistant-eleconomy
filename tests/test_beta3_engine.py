"""Beta.3 invariants without importing HA."""

import base64
from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from custom_components.eleconomy.engine.file_import import FileImport
from custom_components.eleconomy.engine.forecast import plan_settings
from custom_components.eleconomy.engine.model import HOUR, TEMPO_ZONE, Source, Span, bounds
from custom_components.eleconomy.engine.store import Store
from custom_components.eleconomy.engine.tariffs import Catalog, Contract, effective_at


def test_annual_standing_charge_is_exact_and_independent():
    day = date(2028, 2, 29)
    at = effective_at("2028-02-01", TEMPO_ZONE)
    data = {"supplier": "Fixture", "annual": "100.01", "prices": {"base": ".20"}}
    contract = Contract.parse(at, 1, "base", data)
    assert contract.monthly == Fraction("100.01") / 12
    assert Catalog(TEMPO_ZONE, [contract]).subscription(day) == (Fraction("100.01") / 12 / 29, True)
    assert plan_settings({"monthly": "85", "budget": "90"}) == {"monthly": "85", "budget": "90"}
    with pytest.raises(ValueError):
        Contract.parse(at, 2, "base", {**data, "monthly": "10"})


@pytest.mark.parametrize("cutover,expected", [(None, (None, "hp")), (420, ("hc", "hp")), (0, ("hp", "hp"))])
def test_season_cutover_is_explicit_not_assumed(cutover, expected):
    day = date(2028, 4, 1)
    payload = {"supplier": "Fixture", "seasons": {"04-01": "23:00-03:00", "11-01": "22:00-06:00"},
               "season_uncertain": True, "season_transition": cutover}
    start = bounds(day, TEMPO_ZONE)[0]
    contract = Contract.parse(start-HOUR*35*24, 1, "hphc", payload)
    catalog = Catalog(TEMPO_ZONE, [contract])
    assert catalog.rate(start+4*HOUR).category == expected[0]
    assert catalog.rate(start+9*HOUR).category == expected[1]
    assert catalog.rate(start+4*HOUR, "hc").category == ("hc" if cutover != 0 else None)
    assert catalog.rate(effective_at("2028-02-29T04:00", TEMPO_ZONE)).category == "hc"


@pytest.mark.parametrize("label,hours", [("2026-03-29", 23), ("2026-10-25", 25)])
def test_statistics_are_daily_only_and_preserve_unverified_provenance(tmp_path, label, hours):
    day = date.fromisoformat(label)
    start, end = bounds(day, TEMPO_ZONE)
    assert end-start == hours*HOUR
    store = Store(tmp_path/"data.sqlite", TEMPO_ZONE.key)
    store.initialize()
    src = Source("energy", "sensor.meter", "registered-meter", "energy", "grid_import", "base", "total_increasing")
    epoch = store.configure([src], end, end)["energy"]
    values = tuple(Span(at, at+HOUR, Decimal(1), "recorder_unverified") for at in range(start, end, HOUR))
    assert store.import_day(epoch, day, "statistics", values, bootstrap_since=start)
    assert not store.import_day(epoch, day, "statistics", values, bootstrap_since=start)
    assert not store.import_day(epoch, day, "statistics", values[:-1], bootstrap_since=start)
    store.maintain(end)
    selected = store.day(day, "grid_import")["total"]
    assert (Decimal(selected["value"]), selected["coverage"], selected["ranges"]) == (hours, 0, [[start, end]])
    assert not store.detail(day, "grid_import")["half"]
    # A later reassignment may not use statistics to claim the earlier scope.
    other = Source("energy", "sensor.other", "different", "energy", "grid_import", "base", "total_increasing")
    epoch2 = store.configure([other], end, end)["energy"]
    assert not store.import_day(epoch2, day, "statistics", values, bootstrap_since=start)


def test_conso_downloader_original_filename_and_no_production(tmp_path):
    now = effective_at("2026-12-01", TEMPO_ZONE)
    store = Store(tmp_path/"file.sqlite", TEMPO_ZONE.key)
    store.initialize()
    meter = "00000000000001"
    original = f"historique_conso_{meter}_2026-11-30.csv"
    content = 'debut;fin;kW\n2026-11-29T00:00:00+01:00;2026-11-29T00:30:00+01:00;"1,25"\n'
    encoded = base64.b64encode(content.encode()).decode()
    importer = FileImport()
    for bad in (None, original.replace("conso", "prod"), original.replace(meter, "00000000000002")):
        with pytest.raises(ValueError):
            importer.run(store, encoded, meter, None, now, "admin", filename=bad)
    preview = importer.run(store, encoded, meter, None, now, "admin", filename=original)
    assert preview["kwh"] == Decimal(".625") and preview["identity"] == "user_attestation"
    assert preview["format"] == "conso_downloader" and meter not in str(preview)
    imported = importer.run(store, encoded, meter, None, now, "admin", preview["receipt"], original)
    assert imported["imported"] == 1
