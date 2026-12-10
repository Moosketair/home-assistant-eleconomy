"""Financial and Home Assistant regression tests for beta.4.R1."""

import asyncio
from datetime import date, timedelta
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil

import pytest

pytest.importorskip("homeassistant")

from custom_components.eleconomy.engine.forecast import plan_settings, settlement
from custom_components.eleconomy.finance_flow import payment_plan_field
from custom_components.eleconomy.finance_selectors import payment_changes, to_legacy_form
from tests.test_ha import setup_ha

pytestmark = pytest.mark.ha

TODAY = date(2026, 3, 1)
COST = Fraction(1800)
INITIAL = {
    "billing_start": "2026-03-01", "billing_last_day": "2027-02-28",
    "confirm_billing_link": True,
    "schedule": {"first": "2026-03-05", "day": 5, "count": 11, "amount": "150"},
}
EXTRA = {"date": "2027-03-05", "status": "planned", "amount": "150"}


def test_extra_instalment_must_not_reuse_confirmation():
    original = payment_changes(INITIAL, {}, TODAY)
    assert settlement(COST, original["finance_plan"], TODAY)["settlement"] == 150
    modified = payment_changes({"payments": [EXTRA]}, original, TODAY)
    result = settlement(COST, modified["finance_plan"], TODAY)
    assert result.get("cycle_not_linked") and result["settlement"] is None and result["replacement"] is None, result
    assert result["future_planned"] == 1800


SKIP = {"date": "2026-03-05", "status": "skipped"}


@pytest.mark.parametrize(("change", "expected"), [
    ({"monthly": "149.999999"}, 150),
    ({"payments": [{**SKIP, "status": "planned", "amount": "149.876543"}]}, Fraction("150.123457")),
    ({"payments": [SKIP]}, 300),
    ({"payments": [EXTRA]}, None),
    ({"payments": [SKIP, {**EXTRA, "date": "2026-03-04"}]}, None),
    ({"payments": [SKIP, {**EXTRA, "date": "2026-03-06"}]}, None),
    ({"payments": [SKIP, EXTRA]}, None),  # same count and amount; different dates
    ({"schedule": {**INITIAL["schedule"], "first": "2026-03-04"}}, None),
    ({"schedule": {**INITIAL["schedule"], "balance_date": "2027-02-05"}}, None),
    ({"schedule": {**INITIAL["schedule"], "amount": "140"}}, 260),
    ({"schedule": {**INITIAL["schedule"], "count": 10}}, 300),
    ({"billing_start": "2026-03-02"}, None),
    ({"billing_last_day": "2027-02-27"}, None),
    ({"clear_billing": True}, None),
])
def test_effective_calendar_matrix(change, expected):
    original = payment_changes(INITIAL, {}, TODAY)
    edited = payment_changes(change, original, TODAY)["finance_plan"]
    result = settlement(COST, edited, TODAY)
    assert result["settlement"] == expected
    assert bool(result.get("cycle_not_linked")) == (expected is None)
    if expected is None:
        assert result["status"] == "insufficient_data" and result["replacement"] is None


@pytest.mark.parametrize("balance", [None, "2027-02-05"])
def test_outside_debit_is_legitimate_when_explicitly_confirmed(balance):
    original = payment_changes({**INITIAL, "schedule": {**INITIAL["schedule"], "balance_date": balance}}, {}, TODAY)
    change = {"payments": [EXTRA]}
    pending = payment_changes(change, original, TODAY)
    assert settlement(COST, pending["finance_plan"], TODAY)["cycle_not_linked"]
    confirmed = payment_changes({"confirm_billing_link": True}, pending, TODAY)
    assert settlement(COST, confirmed["finance_plan"], TODAY)["status"] == "balanced"
    restored_raw = payment_plan_field(confirmed["finance_plan_form"]["payment_plan"])
    restored_plan = plan_settings(restored_raw)
    assert restored_plan == confirmed["finance_plan"]
    assert settlement(COST, restored_plan, TODAY)["settlement"] == 0
    # Even outside all form paths, the engine refuses a mutated calendar.
    restored_plan["payments"][-1] = {**restored_plan["payments"][-1], "date": "2027-04-05"}
    assert settlement(COST, restored_plan, TODAY)["cycle_not_linked"]


def test_confirmed_cancellation_and_removing_an_exception():
    original = payment_changes(INITIAL, {}, TODAY)
    cancelled = payment_changes({"payments": [SKIP]}, original, TODAY)
    restored = payment_changes({"payments": []}, cancelled, TODAY)
    assert settlement(COST, restored["finance_plan"], TODAY)["settlement"] == 150
    narrowed = payment_changes({"confirm_billing_link": True}, cancelled, TODAY)
    restored = payment_changes({"payments": []}, narrowed, TODAY)
    assert settlement(COST, restored["finance_plan"], TODAY)["cycle_not_linked"]
    # Reversing an ambiguous saved edit is not an implicit re-confirmation.
    cancelled = payment_changes({"payments": [SKIP]}, restored, TODAY)
    assert settlement(COST, cancelled["finance_plan"], TODAY)["cycle_not_linked"]


@pytest.mark.parametrize("first", ["cycle", "calendar", "exception"])
def test_mutations_in_sequence_do_not_recreate_confirmation(first):
    changes = {
        "cycle": {"billing_last_day": "2027-02-27"},
        "calendar": {"schedule": {**INITIAL["schedule"], "day": 7}},
        "exception": {"payments": [EXTRA]},
    }
    plan = payment_changes(INITIAL, {}, TODAY)
    for key in [first, *(key for key in changes if key != first)]:
        plan = payment_changes(changes[key], plan, TODAY)
        assert settlement(COST, plan["finance_plan"], TODAY)["cycle_not_linked"]
    plan = payment_changes({"confirm_billing_link": True, **changes["exception"]}, plan, TODAY)
    assert settlement(COST, plan["finance_plan"], TODAY)["settlement"] == 0


@pytest.mark.parametrize("legacy_link", [False, True])
def test_previous_itemized_and_beta4_links_take_distinct_compatibility_paths(legacy_link):
    raw = {"start": "2026-03-01", "end": "2027-03-01", "payments": [
        {"date": "2026-03-05", "status": "planned", "amount": "150"},
    ]}
    if legacy_link:
        raw["billing_link"] = [raw["start"], raw["end"]]
    original = {"finance_plan_form": {"payment_plan": json.dumps(raw)}}
    old_out = settlement(COST, plan_settings(raw), TODAY)
    assert old_out["settlement"] == (None if legacy_link else 1650)
    payload = {k: v for k, v in raw.items() if k != "billing_link"}
    payload["payments"] += [{"date": "2026-04-05", "status": "planned", "amount": "150"}]
    edited = to_legacy_form({"payment_plan": payload}, original)
    edited_plan = plan_settings(payment_plan_field(edited["payment_plan"]))
    assert settlement(COST, edited_plan, TODAY)["cycle_not_linked"]  # even inside the cycle


def test_confirmed_debit_only_counts_on_or_after_its_date():
    initial = payment_changes(INITIAL, {}, TODAY)
    paid = {"payments": [{"date": "2026-03-05", "status": "paid", "amount": "150"}]}
    with pytest.raises(ValueError):
        payment_changes(paid, initial, TODAY)
    payment_day = date(2026, 3, 5)
    plan = payment_changes(paid, initial, payment_day)["finance_plan"]
    result = settlement(COST, plan, payment_day)
    assert (result["paid"], result["planned"], result["settlement"]) == (150, 1500, 150)
    assert settlement(COST, plan, TODAY)["paid"] is None


def test_internal_binding_is_never_an_editable_form_field():
    original = payment_changes(INITIAL, {}, TODAY)
    from custom_components.eleconomy.finance_selectors import payment_suggestions, saved_fields

    assert "billing_binding" not in payment_suggestions(original)
    assert "billing_binding" not in saved_fields(original)["payment_plan"]
    proposed = {"start": "2026-03-01", "end": "2027-03-01", "payments": [EXTRA],
                "billing_binding": {"cycle": ["2026-03-01", "2027-03-01"], "balance": None, "dates": [EXTRA["date"]]}}
    parsed = to_legacy_form({"payment_plan": proposed}, {})
    assert settlement(COST, plan_settings(payment_plan_field(parsed["payment_plan"])), TODAY)["cycle_not_linked"]


def test_maximum_generated_and_exception_calendar_round_trips():
    first = date(2028, 3, 5)
    rows = [{"date": str(first+timedelta(days=i)), "status": "planned", "keep": False,
             "amount": "999999.12345678"} for i in range(366)]
    current = payment_changes({**INITIAL, "schedule": {**INITIAL["schedule"], "count": 24},
                               "payments": rows}, {}, TODAY)
    raw = current["finance_plan_form"]["payment_plan"]
    plan = plan_settings(payment_plan_field(raw))
    assert len(plan["billing_binding"]["dates"]) == 390
    assert plan == current["finance_plan"] and 24000 < len(raw) < 64000
    with pytest.raises(ValueError):
        payment_changes({"payments": [*rows, EXTRA]}, current, TODAY)


@pytest.mark.asyncio
async def test_payment_binding_survives_reload_and_renders_in_ha(setup_ha, monkeypatch, tmp_path):
    from aiohttp import ClientSession
    from homeassistant.auth.const import GROUP_ID_ADMIN

    from custom_components.eleconomy.engine.model import bounds
    from custom_components.eleconomy.runtime import Runtime
    from custom_components.eleconomy.ui_data import simulation
    from tests.test_beta4_ha import _install
    from tests.test_finance import import_day
    from tests.test_ha import ENERGY, command
    from tests.test_ui import browser_tokens

    before = os.environ.get("ELECONOMY_R1_OLD") == "1"
    browser = bool(os.environ.get("CHROMIUM"))
    hass, url = await setup_ha(browser=browser)
    monkeypatch.setattr(Runtime, "now", staticmethod(lambda: int((TODAY-date(1970, 1, 1)).days * 86400e6)))
    meter = "sensor.r1_synthetic_meter"
    hass.states.async_set(meter, "100", ENERGY)
    entry = await _install(hass, {"energy": meter}, prices={
        "effective": "2025-01-01", "supplier": "Laboratoire synthétique", "confirm_ttc": True,
        "eur_base": "0.135828", "subscription_amount": "150",
    })
    runtime = entry.runtime_data

    def seed():
        start = TODAY-timedelta(days=14)
        epoch = runtime.epochs["energy"]
        if not hasattr(runtime.store, "application_id"):
            with runtime.store.transaction() as db:
                db.execute("UPDATE epochs SET opened=? WHERE id=?", (bounds(start, runtime.store.zone)[0], epoch))
        for i in range(14):
            assert import_day(runtime.store, epoch, start+timedelta(days=i), [(None, None, "0")])
        runtime.store.maintain(runtime.now())

    await hass.async_add_executor_job(seed)
    opts = hass.config_entries.options

    async def save(form):
        ident = (await opts.async_init(entry.entry_id))["flow_id"]
        assert (await opts.async_configure(ident, {"next_step_id": "payments_only"}))["type"] == "form"
        values = form if before else grouped_payments(form)
        assert (await opts.async_configure(ident, values))["type"] == "create_entry"

    await save(INITIAL)
    def trial():
        r = entry.runtime_data
        return simulation(r.finance, "grid_import", TODAY, r.finance_plan, "150")

    assert (await hass.async_add_executor_job(trial))["unchanged"]["settlement"] == 150
    await save({"payments": [EXTRA]})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.async_add_executor_job(trial)
    for data in (result["unchanged"], result["trial"]):
        if before:
            assert data["status"] == "balanced" and data["settlement"] == 0
        else:
            assert data["cycle_not_linked"] and data["settlement"] is None and data["replacement"] is None

    if browser:
        admin = await browser_tokens(hass, url, "Recette financière synthétique", GROUP_ID_ADMIN)
        async with ClientSession() as session:
            async def ws(data):
                result = await command(session, url, admin["access_token"], data)
                assert result["success"], result
            await ws({"type": "http/config/promote"})
            await ws({"type": "lovelace/dashboards/create", "url_path": "electro-recette-r1",
                      "title": "Recette synthétique", "show_in_sidebar": False, "require_admin": True})
            await ws({"type": "lovelace/config/save", "url_path": "electro-recette-r1",
                      "config": {"views": [{"path": "budget", "title": "Budget", "cards": [
                          {"type": "custom:eleconomy-card", "preset": "budget", "blocks": ["settlement"]},
                      ]}]}})

        async def see(case):
            script = os.environ.get("ELECONOMY_R1_BROWSER") or str(
                Path(__file__).resolve().parents[1]/"frontend/test/ha-r1.mjs")
            proc = await asyncio.create_subprocess_exec("node", script, stdin=asyncio.subprocess.PIPE,
                                                       stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            try:
                out, _ = await asyncio.wait_for(proc.communicate(json.dumps({
                    "url": url, "admin": admin, "case": case,
                    "captures": os.environ.get("ELECONOMY_R1_FINANCE_CAPTURES", str(tmp_path)),
                }).encode()), 24)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            assert proc.returncode == 0, out.decode()

        await see("avant" if before else "suspendue")

    if before:
        return
    await save({"confirm_billing_link": True})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.async_add_executor_job(trial)
    assert result["unchanged"]["settlement"] == result["trial"]["settlement"] == 0
    assert result["unchanged"]["planned"] == 1800
    if browser:
        await see("confirmee")
    confirmed_plan = entry.runtime_data.finance_plan
    directory = Path(hass.config.config_dir)
    await hass.async_stop(force=True)
    restored_at = tmp_path/"cold-copy"
    await asyncio.to_thread(shutil.copytree, directory, restored_at)
    restored, _ = await setup_ha(fixture_dir=restored_at)
    other, = restored.config_entries.async_entries("eleconomy")
    assert other.entry_id == entry.entry_id and other.options == entry.options
    assert other.runtime_data.finance_plan == confirmed_plan
    result = await restored.async_add_executor_job(
        simulation, other.runtime_data.finance, "grid_import", TODAY, other.runtime_data.finance_plan, "150")
    assert result["unchanged"]["status"] == "balanced"


@pytest.mark.asyncio
async def test_isolated_options_and_annual_preview_preserve_other_settings(setup_ha):
    from tests.test_beta4_ha import _install
    from tests.test_ha import ENERGY

    hass, _ = await setup_ha()
    meter, compare, temp = "sensor.r1_meter", "sensor.r1_compare", "sensor.r1_temp"
    hass.states.async_set(meter, "100", ENERGY)
    hass.states.async_set(compare, "21", ENERGY)
    hass.states.async_set(temp, "3", {"device_class": "temperature", "state_class": "measurement",
                                      "unit_of_measurement": "°C"})
    entry = await _install(hass, {"energy": meter, "budget": "123"})
    opts = hass.config_entries.options

    async def open_step(name):
        ident = (await opts.async_init(entry.entry_id))["flow_id"]
        return ident, await opts.async_configure(ident, {"next_step_id": name})

    runtime = entry.runtime_data
    epoch = runtime.epochs["energy"]
    _, reopened = await open_step("payments_only")
    ident = reopened["flow_id"]
    previous = entry.options
    preview = await opts.async_configure(ident, {"billing_period": {"billing_start": "2024-02-29", "preview_annual": True}})
    marker = next(key for key in preview["data_schema"].schema["billing_period"].schema.schema
                  if key.schema == "billing_last_day")
    assert marker.description["suggested_value"] == "2025-02-28"
    assert entry.options is previous and entry.runtime_data is runtime
    opts.async_abort(ident)
    ident, _ = await open_step("budget_only")
    assert (await opts.async_configure(ident, {"budget": "132,50"}))["type"] == "create_entry"
    assert entry.runtime_data is runtime and runtime.epochs["energy"] == epoch
    assert runtime.finance_plan["budget"] == "132.50"
    for step, values in (("comparisons_only", {"comparisons": [compare]}), ("temperature_only", {"temperature": temp})):
        ident, _ = await open_step(step)
        result = await opts.async_configure(ident, values)
        assert result["type"] == "create_entry", (step, result.get("errors"))
        await hass.async_block_till_done()
        assert entry.runtime_data.epochs["energy"] == epoch and entry.runtime_data.finance_plan["budget"] == "132.50"
    assert entry.options["comparisons"] == [compare] and entry.options["temperature"] == temp


@pytest.mark.asyncio
async def test_recorder_can_suggest_exact_complement_without_guessing_an_index(setup_ha):
    from homeassistant.helpers import entity_registry as er

    from tests.test_beta4_ha import _flush_recorder
    from tests.test_ha import ENERGY, init

    hass, _ = await setup_ha(recorder=True)
    meter = "sensor.r1_meter"
    period = er.async_get(hass).async_get_or_create("sensor", "fixture", "r1_period").entity_id
    hass.states.async_set(meter, "100", ENERGY)
    for state in ("3", " HEURE CREUSE ", "HEURE PLEINE"):
        hass.states.async_set(period, state)
        await _flush_recorder(hass)
    flow = hass.config_entries.flow
    ident = (await init(hass))["flow_id"]
    for fields in ({"mode": "local"}, {"energy": meter, "confirm": True}, {}, {"regime": "hphc"}):
        await flow.async_configure(ident, fields)
    answer = await flow.async_configure(ident, {"period": period, "offpeak_method": "auto"})
    assert answer["step_id"] == "period_states"
    assert not hass.config_entries.async_entries("eleconomy")
    markers = {key.schema: key for key in answer["data_schema"].schema}
    assert markers["state_hp"].description["suggested_value"] == "HEURE PLEINE"
    assert markers["state_hc"].description["suggested_value"] == " HEURE CREUSE "
    assert "CREUSE" in answer["description_placeholders"]["recorded"]
    assert "3" not in answer["description_placeholders"]["recorded"]


def grouped_payments(form):
    groups = {}
    for key, value in form.items():
        name = "payment_exceptions" if key == "payments" else (
            "schedule_settings" if key in ("schedule", "monthly") else "billing_period")
        groups.setdefault(name, {})[key] = value
    return groups


async def _submit_options(hass, entry, step, values):
    options = hass.config_entries.options
    ident = (await options.async_init(entry.entry_id))["flow_id"]
    opened = await options.async_configure(ident, {"next_step_id": step})
    assert opened["type"] == "form", opened
    return await options.async_configure(ident, grouped_payments(values) if step == "payments_only" else values)


@pytest.mark.asyncio
async def test_budget_does_not_restore_retired_link_after_failed_unload(setup_ha, monkeypatch):
    from custom_components.eleconomy.engine.forecast import overview
    from custom_components.eleconomy.ui_data import dashboard, simulation
    from tests.test_beta4_ha import _install
    from tests.test_ha import ENERGY

    hass, _ = await setup_ha()
    meter = "sensor.r1_meter"
    hass.states.async_set(meter, "100", ENERGY)
    entry = await _install(hass, {"energy": meter})
    runtime = entry.runtime_data
    rows = [{"date": "2027-01-05", "status": "planned", "amount": "150"}]
    reply = await _submit_options(hass, entry, "payments_only", {
        "billing_start": "2026-03-01", "billing_last_day": "2027-02-28",
        "payments": rows, "confirm_billing_link": True,
    })
    assert reply["type"] == "create_entry", reply.get("errors")
    assert runtime.finance_plan["billing_binding"]

    stop = runtime.stop
    refused = asyncio.Event()

    async def fail_once():
        monkeypatch.setattr(runtime, "stop", stop)
        assert await stop()
        refused.set()
        return False

    monkeypatch.setattr(runtime, "stop", fail_once)
    changed = {**rows[0], "date": "2027-02-05"}
    reply = await _submit_options(hass, entry, "finance_only", {"payment_plan": {
        "start": "2026-03-01", "end": "2027-03-01", "payments": [*rows, changed],
    }})
    assert reply["type"] == "create_entry", reply.get("errors")
    await asyncio.wait_for(refused.wait(), 10)
    await hass.async_block_till_done()
    assert entry.runtime_data is runtime
    assert entry.options["finance_plan"]["billing_binding"] is None
    assert runtime.finance_plan == entry.options["finance_plan"]

    reply = await _submit_options(hass, entry, "budget_only", {"budget": "149,90"})
    assert reply["type"] == "create_entry", reply.get("errors")
    stored = entry.options["finance_plan"]
    editable = plan_settings({**payment_plan_field(entry.options["finance_plan_form"]["payment_plan"]), "budget": "149.90"})
    assert stored == editable and stored["billing_binding"] is None
    resumed, _ = await setup_ha(restart_from=hass)
    new_entry = resumed.config_entries.async_get_entry(entry.entry_id)
    r = new_entry.runtime_data
    assert r.finance_plan == editable
    scope = "grid_import"
    for fn, args, key in (
        (dashboard, (r.finance_plan, r.now()), "settlement"),
        (overview, (r.finance_plan,), "settlement"),
        (simulation, (r.finance_plan, "150"), "trial"),
    ):
        outcome = (await resumed.async_add_executor_job(fn, r.finance, scope, TODAY, *args))[key]
        assert outcome["cycle_not_linked"] and outcome["settlement"] is None and outcome["replacement"] is None


@pytest.mark.asyncio
async def test_both_native_payment_forms_refuse_a_future_paid_declaration(setup_ha, monkeypatch):
    from homeassistant.util import dt as dt_util
    from custom_components.eleconomy.engine.model import stamp
    from custom_components.eleconomy.runtime import Runtime
    from tests.test_beta4_ha import _install
    from tests.test_ha import ENERGY

    now = dt_util.utcnow()
    clock = [now]
    monkeypatch.setattr(Runtime, "now", staticmethod(lambda: stamp(clock[0])))
    hass, _ = await setup_ha()
    meter = "sensor.r1_meter"
    hass.states.async_set(meter, "100", ENERGY)
    entry = await _install(hass, {"energy": meter})
    today = now.date()
    tomorrow = today+timedelta(days=1)
    last = tomorrow+timedelta(days=10)
    row = {"date": str(tomorrow), "status": "planned", "amount": "150"}
    ready = await _submit_options(hass, entry, "payments_only", {
        "billing_start": str(today), "billing_last_day": str(last), "payments": [row], "confirm_billing_link": True,
    })
    assert ready["type"] == "create_entry"
    original = entry.options
    paid = [{**row, "status": "paid"}]
    for step, values in (
        ("payments_only", {"payments": paid}),
        ("finance_only", {"payment_plan": {"start": str(today), "end": str(last+timedelta(days=1)),
                                         "payments": paid}}),
    ):
        reply = await _submit_options(hass, entry, step, values)
        assert reply["type"] == "form" and reply.get("errors") == {"base": "invalid_finance"}, step
        assert entry.options is original
    clock[0] += timedelta(days=1)
    payment_day = clock[0].date()
    r = entry.runtime_data
    assert r.finance_plan["payments"][0]["status"] == "planned"
    assert settlement(COST, r.finance_plan, payment_day)["paid"] == 0
    confirmed = await _submit_options(hass, entry, "finance_only", {"payment_plan": {
        "start": str(today), "end": str(last+timedelta(days=1)), "payments": paid,
    }})
    assert confirmed["type"] == "create_entry"
    await hass.async_block_till_done()
    assert settlement(COST, entry.runtime_data.finance_plan, payment_day)["paid"] == 150
