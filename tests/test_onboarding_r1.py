"""Functional receipts for separation of saves and native financial forms."""

import asyncio
from datetime import datetime
from decimal import Decimal
import json

import pytest

pytest.importorskip("homeassistant")

from homeassistant.config_entries import SOURCE_RECONFIGURE
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.finance_fields import hour_rows, hour_string, money, month_day
from custom_components.eleconomy.finance_flow import object_field
from custom_components.eleconomy.finance_selectors import to_legacy_form
from custom_components.eleconomy.engine.evidence import catalog_from
from custom_components.eleconomy.engine.forecast import plan_settings
from custom_components.eleconomy.engine.tariffs import windows
from custom_components.eleconomy.review import review_values
from tests.test_ha import (ENERGY, complete, finance_options, fresh, init, options_sources, report_delta,
                           setup_ha, wait_suspension)

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]


@pytest.mark.parametrize("route", ("reconfigure", "options"))
async def test_registered_source_and_rate_need_separate_native_saves(setup_ha, route):
    hass, _ = await setup_ha()
    registry = er.async_get(hass)
    record = registry.async_get_or_create("sensor", "fixture", "registered-r1")
    meter = record.entity_id
    hass.states.async_set(meter, "10", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": meter}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    old_epoch = runtime.epochs["energy"]
    old_confirmation = entry.options["confirmation"]
    await report_delta(hass, meter, "10", "10.0001")
    original = await fresh(runtime, Decimal("0.0001"))
    moved = registry.async_update_entity(meter, new_entity_id="sensor.synthetic_moved")
    await wait_suspension(runtime)
    hass.states.async_remove(meter)
    assert registry.async_update_entity(moved.entity_id, new_entity_id=meter).id == record.id
    hass.states.async_set(meter, "20", ENERGY)

    async def open_source_form():
        if route == "options":
            mgr = hass.config_entries.options
            ident = (await options_sources(hass, entry.entry_id))["flow_id"]
        else:
            mgr = hass.config_entries.flow
            ident = (await mgr.async_init("eleconomy", context={"source": SOURCE_RECONFIGURE,
                                                              "entry_id": entry.entry_id}))["flow_id"]
            await mgr.async_configure(ident, {"mode": "local"})
        denied = await mgr.async_configure(ident, {"energy": meter, "confirm": False})
        assert denied["errors"] == {"base": "confirm"}
        assert (await mgr.async_configure(ident, {"energy": meter, "confirm": True}))["step_id"] == "tariffs"
        assert (await mgr.async_configure(ident, {}))["step_id"] == "advanced"
        return mgr, ident

    terms = {"supplier": "Fixture", "effective": "2030-01-01", "eur_base": "0,2900",
             "monthly_subscription": "25,00", "confirm_ttc": True}
    mgr, ident = await open_source_form()
    assert (await mgr.async_configure(ident, {"configure_finance": True}))["step_id"] == "finance_base"
    refused = await mgr.async_configure(ident, terms)
    assert refused["type"] is FlowResultType.FORM and refused["errors"] == {"base": "separate_finance_edit"}
    assert entry.runtime_data is runtime and entry.options["confirmation"] == old_confirmation
    assert not (await hass.async_add_executor_job(runtime.finance.revisions))["contracts"]
    mgr.async_abort(ident)
    hass, _ = await setup_ha(restart_from=hass)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    hass.states.async_set(meter, "20", ENERGY)
    assert entry.options["confirmation"] == old_confirmation and meter in entry.runtime_data.invalid
    for _ in range(2):
        opts, oid = await finance_options(hass, entry, {"energy": meter})
        assert (await opts.async_configure(oid, terms))["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert meter in entry.runtime_data.invalid and entry.options["confirmation"] == old_confirmation
    rows = (await hass.async_add_executor_job(entry.runtime_data.finance.revisions))["contracts"]
    assert len(rows) == 1 and rows[0]["prices"] == {"base": "0.2900"}
    mgr, ident = await open_source_form()
    await mgr.async_configure(ident, {"configure_finance": True})
    saved = await mgr.async_configure(ident, {**terms, "save_sources_only": True})
    if route == "reconfigure":
        assert saved["type"] is FlowResultType.ABORT and saved["reason"] == "reconfigure_successful"
    else:
        assert saved["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["confirmation"] != old_confirmation
    active = entry.runtime_data
    assert active.epochs["energy"] != old_epoch and meter not in active.invalid
    await report_delta(hass, meter, "20", "20.0002")
    async with asyncio.timeout(5):
        while True:
            active.tick = True
            active.wake.set()
            measured = await hass.async_add_executor_job(active.store.day, dt_util.utcnow().date(), active.scope)
            if measured and not measured["pending"] and len(measured["local"]) == 2:
                break
            await asyncio.sleep(.025)
    totals = {row["epoch"]: Decimal(row["value"]) for row in measured["local"]}
    assert totals == {old_epoch: Decimal("0.0001"), active.epochs["energy"]: Decimal("0.0002")}
    assert Decimal(measured["total"]["value"]) in totals.values()
    assert next(row for row in measured["local"] if row["epoch"] == old_epoch) == original["local"][0]
    hass, _ = await setup_ha(restart_from=hass)
    final = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
    assert meter not in final.invalid and final.epochs == active.epochs
    assert (await hass.async_add_executor_job(final.finance.revisions))["contracts"] == rows


@pytest.mark.parametrize("raw,expected", [("0,24", "0.24"), ("0.24", "0.24"), ("0,2400", "0.2400"),
                                           ("0.2400", "0.2400"), ("20,50", "20.50"), ("20.50", "20.50")])
async def test_strict_decimal_normalization_preserves_precision(raw, expected):
    assert money(raw) == expected


@pytest.mark.parametrize("raw", ["1,234.50", "1.234,50", "0,2,4", "20€", "NaN", "Infinity",
                                "1 000,20", "1e2", "+2", "−1", "1٢.4", "1,"])
async def test_decimal_normalization_rejects_ambiguous_values(raw):
    with pytest.raises(ValueError):
        money(raw)


async def test_native_hours_preserve_existing_calendar_semantics():
    rows = [{"start": "22:00:00", "end": "06:00:00"}, {"start": "13:00", "end": "15:00"},
            {"start": "15:00", "end": "16:00"}]
    assert hour_string(rows) == "22:00-06:00,13:00-15:00,15:00-16:00"
    intervals = ((0, 360), (780, 900), (900, 960), (1320, 1440))
    assert windows(hour_string(rows)) == intervals
    assert hour_rows(hour_string(rows)) == [
        {"start": "22:00:00", "end": "06:00:00"}, {"start": "13:00:00", "end": "15:00:00"},
        {"start": "15:00:00", "end": "16:00:00"},
    ]
    assert hour_rows(" 00:00-06:00 ,22:00-00:00 ") == [
        {"start": "00:00:00", "end": "06:00:00"}, {"start": "22:00:00", "end": "00:00:00"},
    ]
    assert windows(hour_string([{"start": "13:00", "end": "14:00"}])) == ((780, 840),)
    assert windows(hour_string([])) == ()
    for bad in ([*rows, {"start": "12:00", "end": "14:00"}], [{"start": "12:00:01", "end": "14:00"}],
                [{"start": "12:00", "end": "12:00"}], [{"start": "12:00"}]):
        with pytest.raises(ValueError):
            hour_string(bad)
    assert month_day("2027-10-28") == "10-28"
    with pytest.raises(ValueError):
        month_day("2028-02-29")


async def test_nested_payment_amounts_use_the_same_decimal_syntax():
    plan = {"monthly": "20,50", "payments": [{"date": "2026-07-01", "amount": "19,80", "status": "paid"}]}
    converted = object_field(to_legacy_form({"payment_plan": plan}, {})["payment_plan"])
    assert converted["monthly"] == "20.50" and converted["payments"][0]["amount"] == "19.80"
    plan["payments"][0]["amount"] = "0,2.4"
    with pytest.raises(ValueError):
        to_legacy_form({"payment_plan": plan}, {})


async def test_rate_save_preserves_the_unchanged_legacy_budget_representation(setup_ha):
    hass, _ = await setup_ha()
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": meter})
    hass.config_entries.async_update_entry(entry, options={**entry.data, "finance_plan_form": {"budget": "75e0"},
                                                         "finance_plan": {"budget": "75"}})
    await hass.config_entries.async_reload(entry.entry_id)
    expected = dict(entry.options)
    opts, ident = await finance_options(hass, entry, {"energy": meter})
    terms = {"effective": "2030-01-01", "supplier": "Fixture", "confirm_ttc": True, "eur_base": "0,24",
             "monthly_subscription": "20,50"}
    rejected = await opts.async_configure(ident, {**terms, "budget": "80e0"})
    assert rejected["errors"] == {"base": "invalid_finance"}
    assert (await opts.async_configure(ident, {**terms, "budget": "75e0"}))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert dict(entry.options) == expected
    rates = (await hass.async_add_executor_job(entry.runtime_data.finance.revisions))["contracts"]
    assert len(rates) == 1 and rates[0]["prices"] == {"base": "0.24"}


async def test_review_uses_safe_display_names_and_distinguishes_zero_from_unknown(setup_ha):
    hass, _ = await setup_ha()
    hass.states.async_set("sensor.fixture_main", "10", {**ENERGY, "friendly_name": "[Counter](https://example.test)"})
    hass.states.async_set("sensor.fixture_power", "20", {"friendly_name": 123})
    values = review_values(hass, {"energy": "sensor.fixture_main", "power": "sensor.fixture_power",
                                 "regime": "base", "budget": "0,00"}, {})
    assert values["energy_fr"].startswith(r"\[Counter\]\(")
    assert values["power_fr"] == r"sensor.fixture\_power"
    assert values["budget_fr"] == "0,00 €/mois"
    assert values["price_base_fr"] == "À compléter ultérieurement"


async def test_load_edit_remove_and_preserve_existing_native_hc(setup_ha):
    hass, _ = await setup_ha()
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    selected = {"energy": meter, "regime": "hphc"}
    entry = await complete(hass, await init(hass), selected)
    opts, ident = await finance_options(hass, entry, selected)
    terms = {"effective": "2026-01-04", "supplier": "Fixture", "confirm_ttc": True,
             "eur_hp": "0,2400", "eur_hc": ".15", "monthly_subscription": "20,50"}
    hours = [{"start": "22:00:00", "end": "06:00:00"}, {"start": "13:00:00", "end": "15:00:00"}]
    assert (await opts.async_configure(ident, {**terms, "hc": hours}))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    opts, ident = await finance_options(hass, entry, selected)
    loaded = await opts.async_configure(ident, {"effective": terms["effective"], "load_hours": True})
    hints = {key.schema: (key.description or {}).get("suggested_value")
             for key in loaded["data_schema"].schema}
    assert hints["hc"] == hours
    opts.async_abort(ident)
    before = (await hass.async_add_executor_job(entry.runtime_data.finance.revisions))["contracts"]
    assert len(before) == 1 and before[0]["hc"] == "22:00-06:00,13:00-15:00"
    opts, ident = await finance_options(hass, entry, selected)
    updated = {**terms, "correct_contract": True, "monthly_subscription": "20.60"}
    # An omitted schedule on a price correction is not a request to remove it.
    assert (await opts.async_configure(ident, updated))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    opts, ident = await finance_options(hass, entry, selected)
    assert (await opts.async_configure(ident, {**updated, "hc": [{"start": "23:00", "end": "06:00"}]}
                                       ))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    opts, ident = await finance_options(hass, entry, selected)
    assert (await opts.async_configure(ident, {**updated, "effective": "2026-02-04",
                                               "correct_contract": False, "allow_unknown": True}
                                       ))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    revisions = (await hass.async_add_executor_job(entry.runtime_data.finance.revisions))["contracts"]
    assert [row["hc"] for row in revisions] == [None, "23:00-06:00", before[0]["hc"], before[0]["hc"]]


async def test_seasonal_schedule_load_and_correction_preserves_unedited_windows(setup_ha):
    hass, _ = await setup_ha(zone="Europe/Paris")
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    selected = {"energy": meter, "regime": "hphc"}
    entry = await complete(hass, await init(hass), selected)
    terms = {"effective": "2026-01-05", "supplier": "Fixture", "confirm_ttc": True,
             "eur_hp": "0,2400", "eur_hc": ".15", "monthly_subscription": "20,50"}
    seasons = [
        {"day": "2026-10-25", "hours": [{"start": "22:00", "end": "06:00"}, {"start": "12:00", "end": "13:00"}]},
        {"day": "2026-03-29", "hours": [{"start": "01:00", "end": "07:00"}]},
    ]
    opts, ident = await finance_options(hass, entry, selected)
    bad = await opts.async_configure(ident, {**terms, "seasons": seasons + [{**seasons[0], "day": "2027-10-25"}]})
    assert bad["errors"] == {"base": "invalid_finance"}
    assert (await opts.async_configure(ident, {**terms, "seasons": seasons}))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    opts, ident = await finance_options(hass, entry, selected)
    loaded = await opts.async_configure(ident, {"effective": terms["effective"], "load_hours": True})
    fields = {key.schema: (key.description or {}).get("suggested_value") for key in loaded["data_schema"].schema}
    assert [row["day"] for row in fields["seasons"]] == ["2001-03-29", "2001-10-25"]
    # A same-value replay must not create a revision even if the native UI orders
    # values or formats seconds differently from the historical payload.
    assert (await opts.async_configure(ident, {**terms, "correct_contract": True, "seasons": fields["seasons"]})
            )["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    opts, ident = await finance_options(hass, entry, selected)
    assert (await opts.async_configure(ident, {**terms, "correct_contract": True, "allow_unknown": True,
                                             "clear_hours": True}))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    rows = (await hass.async_add_executor_job(entry.runtime_data.finance.revisions))["contracts"]
    assert [row["seasons"] for row in rows] == [{}, {"10-25": "22:00-06:00,12:00-13:00", "03-29": "01:00-07:00"}]


async def test_editing_loaded_hours_keeps_the_requested_contract_end(setup_ha):
    hass, _ = await setup_ha(zone="Europe/Paris")
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    selected = {"energy": meter, "regime": "hphc"}
    entry = await complete(hass, await init(hass), selected)
    terms = {"effective": "2030-01-01", "supplier": "Fixture", "confirm_ttc": True, "eur_hp": "0,24",
             "eur_hc": ".15", "monthly_subscription": "20,50"}
    start = [{"start": "22:00", "end": "06:00"}]
    stop = "2030-01-04T08:30:45+01:00"
    end = int(datetime.fromisoformat(stop).timestamp()) * 1_000_000
    opts, ident = await finance_options(hass, entry, selected)
    assert (await opts.async_configure(ident, {**terms, "contract_end": stop, "hc": start})
            )["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    opts, ident = await finance_options(hass, entry, selected)
    loaded = await opts.async_configure(ident, {"effective": terms["effective"], "load_hours": True})
    assert loaded["type"] is FlowResultType.FORM
    different_hours = [{"start": "23:00", "end": "06:00"}]
    correction = {**terms, "correct_contract": True, "hc": different_hours}
    assert (await opts.async_configure(ident, correction))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    def expiry(runtime):
        with runtime.store.transaction(write=False) as db:
            catalog = catalog_from(db, runtime.store.zone)
        contract = catalog.contract(end - 1)
        return contract and (contract.end, contract.monthly, contract.prices), catalog.contract(end)

    hass, _ = await setup_ha(restart_from=hass, zone="Europe/Paris")
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    runtime = entry.runtime_data
    rows = (await hass.async_add_executor_job(runtime.finance.revisions))["contracts"]
    assert [(row["requested_end"], row["hc"]) for row in rows] == [(end, "23:00-06:00"), (end, "22:00-06:00")]
    before, after = await hass.async_add_executor_job(expiry, runtime)
    assert before == (end, Decimal("20.50"), {"hp": Decimal(".24"), "hc": Decimal(".15")})
    assert after is None

    hass.states.async_set(meter, "10", ENERGY)
    opts, ident = await finance_options(hass, entry, selected)
    contradictory = await opts.async_configure(ident, {**correction, "remove_contract_end": True, "contract_end": stop})
    assert contradictory["errors"] == {"base": "invalid_finance"}
    assert (await opts.async_configure(ident, {**correction, "remove_contract_end": True})
            )["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    before, after = await hass.async_add_executor_job(expiry, entry.runtime_data)
    assert before[0] is None and after.monthly == Decimal("20.50")


async def test_correcting_base_to_hphc_keeps_the_requested_contract_end(setup_ha):
    hass, _ = await setup_ha(zone="Europe/Paris")
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": meter, "regime": "base"})
    terms = {"effective": "2030-01-01", "supplier": "Fixture", "confirm_ttc": True, "monthly_subscription": "20,50"}
    stop = "2030-01-04T08:30:45+01:00"
    end = int(datetime.fromisoformat(stop).timestamp()) * 1_000_000
    opts, ident = await finance_options(hass, entry, {"energy": meter})
    assert (await opts.async_configure(ident, {**terms, "contract_end": stop, "eur_base": ".22"})
            )["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    opts = hass.config_entries.options
    ident = (await options_sources(hass, entry.entry_id))["flow_id"]
    assert (await opts.async_configure(ident, {"energy": meter, "confirm": True, "regime": "hphc"})
            )["step_id"] == "tariffs"
    assert (await opts.async_configure(ident, {}))["step_id"] == "advanced"
    assert (await opts.async_configure(ident, {}))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    opts, ident = await finance_options(hass, entry, {"energy": meter, "regime": "hphc"})
    corrected = {**terms, "correct_contract": True, "eur_hp": ".24", "eur_hc": ".15",
                 "hc": [{"start": "22:00", "end": "06:00"}]}
    assert (await opts.async_configure(ident, corrected))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    hass, _ = await setup_ha(restart_from=hass, zone="Europe/Paris")
    runtime = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
    rows = (await hass.async_add_executor_job(runtime.finance.revisions))["contracts"]
    assert [(row["regime"], row["requested_end"]) for row in rows] == [("hphc", end), ("base", end)]
    assert rows[0]["contract_id"] == rows[1]["contract_id"]

    def expiry():
        with runtime.store.transaction(write=False) as db:
            catalog = catalog_from(db, runtime.store.zone)
        contract = catalog.contract(end - 1)
        return (contract.prices, contract.monthly, catalog.contract(end))

    assert await hass.async_add_executor_job(expiry) == (
        {"hp": Decimal(".24"), "hc": Decimal(".15")}, Decimal("20.50"), None,
    )


async def test_editing_legacy_payment_plan_normalizes_only_edited_amounts(setup_ha):
    hass, _ = await setup_ha()
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": meter})
    # The legacy fixture exercises decimal round-tripping, not a declaration
    # of a paid debit in the future (which both native editors now refuse).
    plan = {"start": "2025-01-01", "end": "2025-05-01", "monthly": "20e0", "payments": [
        {"date": "2025-01-15", "amount": "21e0", "status": "paid"},
        {"date": "2025-04-15", "amount": "20", "status": "planned"},
    ]}
    hass.config_entries.async_update_entry(entry, options={
        **entry.data, "finance_plan_form": {"payment_plan": json.dumps(plan)}, "finance_plan": plan_settings(plan),
    })
    await hass.config_entries.async_reload(entry.entry_id)
    opts, ident = await finance_options(hass, entry, {"energy": meter})
    edited = {**plan, "end": "2025-05-02", "payments": [
        plan["payments"][0], {**plan["payments"][1], "amount": "20,50"},
    ]}
    rejected = await opts.async_configure(ident, {"payment_plan": {**edited, "monthly": "22e0"}})
    assert rejected["errors"] == {"base": "invalid_finance"}
    saved = await opts.async_configure(ident, {"payment_plan": edited})
    assert saved["type"] is FlowResultType.CREATE_ENTRY, saved["errors"]
    await hass.async_block_till_done()
    final = json.loads(entry.options["finance_plan_form"]["payment_plan"])
    assert final["end"] == "2025-05-02" and final["monthly"] == "20e0"
    assert final["payments"][0]["amount"] == "21e0" and final["payments"][1]["amount"] == "20.50"
