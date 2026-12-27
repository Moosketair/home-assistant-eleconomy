"""Cold beta.4 package replacement with real isolated Core and Recorder."""

import asyncio
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
from threading import Event
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.engine.model import HOUR, Span, bounds, day_at
from tests.test_beta4_ha import _fixture_cards
from tests.test_ha import ENERGY, POWER, finance_options, init, prepare_initial, setup_ha, token

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]
ROOT = Path(__file__).resolve().parents[1]
BETA4 = "96f61e2749015afca1fc9154e83fc4b16a0140b9"
CARDS = [{"type": "custom:eleconomy-card", "preset": "history", "title": "Historique synthétique",
          "compact": True, "padding": 10, "gap": 6, "third_party_extension": {"marker": "retained"}}]
HANDOFF = "ELECONOMY_N4_CHILD"


async def _seed(setup_ha, lab):
    hass, url = await setup_ha(fixture_dir=lab / "ha", recorder=True, browser=True, zone="Europe/Paris")
    assert str((await async_get_integration(hass, "eleconomy")).version) == "0.1.0-beta.4"
    first = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=95)
    stats = get_instance(hass)
    registry = er.async_get(hass)
    names = []
    for i in range(22):
        record = registry.async_get_or_create("sensor", "fixture", f"transition_energy_{i}")
        for field in ("created_at", "modified_at"):
            object.__setattr__(record, field, first-timedelta(days=1))
        names.append(record.entity_id)
        hass.states.async_set(record.entity_id, "1000", ENERGY)
        if i == 21:
            continue  # configured, but no admissible historical proof
        meta = {"has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
                "statistic_id": record.entity_id, "unit_of_measurement": "kWh", "unit_class": "energy"}
        rows = []
        for h in range(94*24+1):
            days, tail = divmod(h, 24)
            peak = 16*days + max(0, min(16, tail-6))
            absolute = (peak if i == 1 else h-peak if i == 2 else h)/4
            rows.append({"start": first + timedelta(hours=h-1), "sum": absolute, "state": 1+absolute})
        async_import_statistics(hass, meta, rows)
        await stats.async_block_till_done()
    power, period, outside = [registry.async_get_or_create("sensor", "fixture", f"transition_{name}").entity_id
                              for name in ("power", "period", "outdoor")]
    hass.states.async_set(power, "1200", POWER)
    hass.states.async_set(period, "HP")
    hass.states.async_set(outside, "4", {"unit_of_measurement": "°C", "device_class": "temperature",
                                         "state_class": "measurement"})
    settings = {"energy": names[0], "power": power, "regime": "hphc", "equipment": names[3:],
                "temperature": outside}
    tariffs = {"hp": names[1], "hc": names[2], "period": period, "state_hp": "HP", "state_hc": "HC"}
    prices = {"effective": str(first.date()+timedelta(days=2)), "supplier": "Barème synthétique",
              "confirm_ttc": True, "monthly_subscription": "23.39", "eur_hp": "0.20", "eur_hc": "0.10",
              "hc": [{"start": "22:00", "end": "06:00"}]}
    mgr = hass.config_entries.flow
    flow = await prepare_initial(hass, await init(hass), settings, tariffs=tariffs, prices=prices)
    entry = (await mgr.async_configure(flow["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    options, ident = await finance_options(hass, entry, settings, tariffs)
    assert (await options.async_configure(ident, {
        "budget": "123", "confirm_graph": True,
        "equipment_graph": {"disjoint": True, "devices": [
            {"entity": name, "room": "Atelier de test", "category": "Équipement synthétique"}
            for name in names[3:6]
        ]},
    }))["type"] == "create_entry"
    await hass.async_block_till_done()
    options = hass.config_entries.options
    ident = (await options.async_init(entry.entry_id))["flow_id"]
    await options.async_configure(ident, {"next_step_id": "payments_only"})
    assert (await options.async_configure(ident, {
        "billing_start": "2026-03-01", "billing_last_day": "2027-02-28",
        "schedule": {"first": "2026-03-05", "day": 5, "count": 11, "amount": "150"},
        "payments": [{"date": "2026-04-05", "status": "skipped"}],
        "confirm_billing_link": True,
    }))["type"] == "create_entry"
    await hass.async_block_till_done()
    await _fixture_cards(hass, url, CARDS, create=True)
    runtime = entry.runtime_data
    local_day = first.date() + timedelta(days=4)
    a, _ = bounds(local_day, runtime.store.zone)
    assert await hass.async_add_executor_job(partial(
        runtime.store.import_day, runtime.epochs["energy"], local_day, "statistics",
        [Span(a, a+HOUR, Decimal(99), "recorder_unverified")], bootstrap_since=a))
    await hass.async_add_executor_job(runtime.store.maintain, runtime.now())
    assert runtime.finance_plan["billing_binding"]
    (lab / "expected.json").write_text(json.dumps({
        "id": entry.entry_id, "options": dict(entry.options), "day": str(local_day),
        "unpriced": str(first.date()+timedelta(days=1)), "plan": runtime.finance_plan,
        "catalogue": runtime.finance.revisions()["contracts"],
    }))


async def _restore(setup_ha, lab):
    hass, url = await setup_ha(fixture_dir=lab / "rollback", recorder=True, browser=True, zone="Europe/Paris")
    expected = json.loads((lab/"expected.json").read_text())
    entry = hass.config_entries.async_get_entry(expected["id"])
    assert str((await async_get_integration(hass, "eleconomy")).version) == "0.1.0-beta.4"
    assert entry.state is ConfigEntryState.LOADED and dict(entry.options) == expected["options"]
    runtime = entry.runtime_data
    old = await hass.async_add_executor_job(runtime.store.day, date.fromisoformat(expected["day"]), runtime.scope)
    assert Decimal(old["total"]["value"]) == 99
    await _fixture_cards(hass, url, CARDS)
    meter = next(source.entity for source in runtime.sources.values() if source.role == "energy")
    hass.states.async_set(meter, "1110", ENERGY)
    await asyncio.sleep(.035)
    hass.states.async_set(meter, "1110.000001", ENERGY)
    await hass.async_block_till_done()
    assert await runtime.stop()  # flush live samples before the fixture finishes
    today = day_at(runtime.now(), runtime.store.zone)
    live = await hass.async_add_executor_job(runtime.store.day, today, runtime.scope)
    assert Decimal(live["total"]["value"]) == Decimal(".000001")


async def _no_recorder(setup_ha, lab, expected):
    copy = lab/"no-recorder"
    shutil.copytree(lab/"rollback", copy)
    installed = copy/"custom_components"/"eleconomy"
    installed.rename(lab/"no-recorder-old-package")
    shutil.copytree(ROOT/"custom_components"/"eleconomy", installed, ignore=shutil.ignore_patterns("__pycache__"))
    hass, url = await setup_ha(fixture_dir=copy, zone="Europe/Paris")
    entry = hass.config_entries.async_get_entry(expected["id"])
    assert "recorder" not in hass.config.components and entry.state is ConfigEntryState.SETUP_ERROR
    runtime = await _approve(hass, url, entry)
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 15)
    assert runtime.history_status["status"] == "partial" and runtime.history_status["still_published"] == 0
    assert runtime.finance_plan == expected["plan"]
    await hass.async_stop(force=True)


async def _approve(hass, url, entry):
    key = await token(hass, "Reprise synthétique", GROUP_ID_ADMIN)
    api = f"{url}/api/repairs/issues/fix"
    async with ClientSession(headers={"Authorization": f"Bearer {key}"}) as session:
        async with session.post(api, json={"handler": "eleconomy", "issue_id": f"reconstruct_v10_{entry.entry_id}"}) as res:
            form = await res.json()
        async with session.post(f"{api}/{form['flow_id']}", json={"confirm": True}) as res:
            assert (await res.json())["type"] == "create_entry"
    async with asyncio.timeout(10):
        while entry.state is not ConfigEntryState.LOADED:
            await asyncio.sleep(.025)
    return entry.runtime_data


async def _activate_without_native_save(setup_ha, lab, *, factory=False):
    """Crash the disposable Core after SQLite commits but before the HA marker."""
    hass, url = await setup_ha(fixture_dir=lab/"before-save", recorder=True, zone="Europe/Paris")
    expected = json.loads((lab/"expected.json").read_text())
    entry = hass.config_entries.async_get_entry(expected["id"])
    assert not entry.data.get("v10_transition")
    entry_storage = hass.config_entries._store
    entry_storage._async_cleanup_delay_listener()
    entry_storage.async_delay_save = lambda *_args, **_kwargs: None
    runtime = await _approve(hass, url, entry)
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 30)
    assert runtime.history_status["phase"] == "final"
    if factory:
        from unittest.mock import patch

        from custom_components.eleconomy import maintenance_api
        from tests.test_beta5_ha import auth

        assert entry.data.get("v10_transition") is True
        access = await token(hass, "Effacement en laboratoire", GROUP_ID_ADMIN)

        async def crash_after_commit(_hass, _entry):
            assert _entry is entry and _hass is hass
            assert runtime.history_reset["operation"] == "factory"
            os._exit(0)

        # Pin the last snapshot so the reset is committed in the WAL only.
        with closing(sqlite3.connect(runtime.store.path)) as pin, patch.object(
            maintenance_api, "finish_factory_reset", crash_after_commit,
        ):
            pin.execute("BEGIN")
            assert pin.execute("SELECT payload FROM state WHERE key='factory'").fetchone() is None
            async with ClientSession() as session, session.ws_connect(f"{url}/api/websocket") as ws:
                await auth(ws, access)
                base = {"type": "eleconomy/maintenance", "entry_id": entry.entry_id}
                await ws.send_json({"id": 1, **base, "action": "prepare", "operation": "factory"})
                confirmation = (await ws.receive_json())["result"]["confirmation"]
                await ws.send_json({"id": 2, **base, "action": "factory", "confirmation": confirmation})
                await ws.receive()
        pytest.fail("The process did not stop at the committed factory boundary")
    await hass.async_add_executor_job(runtime.finance.apply, {
        "id": "test-edit-before-native-save", "contract": {
            "effective": bounds(date.fromisoformat(expected["day"]), runtime.store.zone)[0], "regime": "base",
            "payload": {"supplier": "Barème après activation", "monthly": "12", "prices": {"base": ".30"}},
        },
    })
    assert entry.data.get("v10_transition") is True
    (lab/"crash-request.json").write_text(json.dumps(runtime.history_request))
    os._exit(0)  # deliberate power-loss surrogate, only in the synthetic child process


async def _stage_crash(lab, *, factory=False):
    stage = lab/"before-save"
    shutil.copytree(lab/"rollback", stage)
    installed = stage/"custom_components"/"eleconomy"
    installed.rename(lab/"before-save-old-package")
    shutil.copytree(ROOT/"custom_components"/"eleconomy", installed, ignore=shutil.ignore_patterns("__pycache__"))
    await _child(ROOT, lab, "factory" if factory else "activated")
    return stage


async def _export_and_seed(lab):
    package = lab/"public"
    package.mkdir()
    archive = subprocess.check_output(["git", "-c", f"safe.directory={ROOT}", "archive", BETA4], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(package, filter="data")
    shutil.copyfile(__file__, package/"tests"/Path(__file__).name)
    await _child(package, lab, "seed")
    shutil.copytree(lab/"ha", lab/"rollback")
    return package


async def _recover_after_crash(setup_ha, lab, expected):
    stage = await _stage_crash(lab)
    entry_id = expected["id"]
    from custom_components.eleconomy.nucleus_ha import HAStore

    db_path = HAStore.database_path(stage/".storage"/"eleconomy"/f"{entry_id}.nucleus.sqlite")
    request = json.loads((lab/"crash-request.json").read_text())
    with closing(sqlite3.connect(db_path.as_uri()+"?mode=ro", uri=True)) as db:
        before = db.execute("SELECT id,progress FROM jobs").fetchall()
    hass, url = await setup_ha(fixture_dir=stage, recorder=True, zone="Europe/Paris")
    entry = hass.config_entries.async_get_entry(entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR and not entry.data.get("v10_transition")
    runtime = await _approve(hass, url, entry)
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 8)
    assert runtime.history_request == request and runtime.finance_plan == expected["plan"]
    with runtime.store.transaction(write=False) as db:
        assert db.execute("SELECT id,progress FROM jobs").fetchall() == before
    assert runtime.finance.revisions()["contracts"][0]["supplier"] == "Barème après activation"


async def _child(cwd, lab, phase):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short",
        f"tests/{Path(__file__).name}::test_beta4_exact_transition_and_rollback",
        cwd=cwd, env={**os.environ, HANDOFF: phase, "ELECONOMY_N4_LAB": str(lab)}, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), 90)
        assert proc.returncode == 0, output.decode()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def _captures(hass, url, phase):
    if not (captures := os.environ.get("ELECONOMY_N4_CAPTURES")):
        return
    from tests.test_ui import browser_tokens

    tokens = await browser_tokens(hass, url, "Transition synthétique", GROUP_ID_ADMIN)
    proc = await asyncio.create_subprocess_exec(
        "node", str(ROOT/"frontend/tools/qualify-n4.mjs"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(json.dumps({
            "url": url, "tokens": tokens, "captures": captures, "phase": phase,
        }).encode()), 60)
        assert proc.returncode == 0, output.decode()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def test_beta4_exact_transition_and_rollback(setup_ha, tmp_path, monkeypatch):
    assert {name for _, name in socket.if_nameindex()} == {"lo"}, "Use a dedicated loopback-only namespace"
    if phase := os.environ.get(HANDOFF):
        await {"seed": _seed, "restore": _restore, "activated": _activate_without_native_save,
               "factory": partial(_activate_without_native_save, factory=True)}[phase](
            setup_ha, Path(os.environ["ELECONOMY_N4_LAB"]),
        )
        return
    lab = tmp_path
    package = await _export_and_seed(lab)
    component = lab/"ha"/"custom_components"/"eleconomy"
    component.rename(lab/"retired-package")
    shutil.copytree(ROOT/"custom_components"/"eleconomy", component, ignore=shutil.ignore_patterns("__pycache__"))

    expected = json.loads((lab/"expected.json").read_text())
    entry_id = expected["id"]
    old = lab/"ha"/".storage"/"eleconomy"/f"{entry_id}.sqlite"
    before = sha256(old.read_bytes()).digest()
    new = old.with_suffix(".nucleus.sqlite")
    hass, url = await setup_ha(fixture_dir=lab/"ha", recorder=True, browser=True, zone="Europe/Paris")
    entry = hass.config_entries.async_get_entry(entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR and not new.exists()
    expected_version = json.loads((ROOT / "custom_components/eleconomy/manifest.json").read_text())["version"]
    assert str((await async_get_integration(hass, "eleconomy")).version) == expected_version
    await _captures(hass, url, "before")

    from custom_components.eleconomy import nucleus_recorder
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.nucleus_ha import HAStore

    fetches, paused, release = 0, asyncio.Event(), Event()
    fetch = nucleus_recorder.fetch

    def pause_mid_import(*args, **kwargs):
        nonlocal fetches
        fetches += 1
        if fetches == 55:
            hass.loop.call_soon_threadsafe(paused.set)
            assert release.wait(50)
        return fetch(*args, **kwargs)

    monkeypatch.setattr(nucleus_recorder, "fetch", pause_mid_import)

    admin = await token(hass, "Transition administrator", GROUP_ID_ADMIN)
    member = await token(hass, "Transition member", GROUP_ID_USER)
    api = f"{url}/api/repairs/issues/fix"
    issue = {"handler": "eleconomy", "issue_id": f"reconstruct_v10_{entry_id}"}
    async with ClientSession() as session:
        async def open_form(key):
            return await session.post(api, headers={"Authorization": f"Bearer {key}"}, json=issue)

        async def submit(form, answer):
            async with session.post(f"{api}/{form['flow_id']}", headers={"Authorization": f"Bearer {admin}"},
                                    json={"confirm": answer}) as response:
                assert response.status == 200, await response.text()
                return await response.json()

        async with await open_form(member) as denied:
            assert denied.status in (401, 403)
        async with await open_form(admin) as response:
            assert response.status == 200, await response.text()
            form = await response.json()
        assert form["step_id"] == "confirm"
        assert (await submit(form, False))["reason"] == "cancelled"
        assert not new.exists() and dict(entry.options) == expected["options"]
        async with await open_form(admin) as response:
            form = await response.json()
        update = hass.config_entries.async_update_entry

        def fail_before_activation(target, **changes):
            if target is entry and (changes.get("data") or {}).get("v10_transition"):
                raise OSError("injected interruption before saving the native marker")
            return update(target, **changes)

        with monkeypatch.context() as interrupted:
            interrupted.setattr(hass.config_entries, "async_update_entry", fail_before_activation)
            pending = await submit(form, True)
            assert pending["errors"]["base"] == "parameters_unavailable"
            assert new.exists() and entry.state is ConfigEntryState.SETUP_ERROR
            assert not entry.data.get("v10_transition") and sha256(old.read_bytes()).digest() == before
        confirmed = await submit(form, True)
        assert confirmed["type"] == "create_entry", confirmed

    async with asyncio.timeout(30):
        while entry.state is not ConfigEntryState.LOADED:
            await asyncio.sleep(.025)
    runtime = entry.runtime_data
    try:
        await asyncio.wait_for(paused.wait(), 12)
        request = runtime.history_request
        progress = await hass.async_add_executor_job(Imports(runtime.store).status, request["id"])
        assert 0 < progress["cursor"] < progress["total"] and progress["percent"] < 100
        await _captures(hass, url, "during")
        # Stop while Recorder is preparing the next batch; the captured result
        # cannot commit under the stopped runtime.
        interrupted = asyncio.create_task(setup_ha(restart_from=hass, recorder=True, browser=True, zone="Europe/Paris"))
        await asyncio.wait_for(runtime.stopping.wait(), 8)
    finally:
        release.set()
    hass, url = await interrupted
    runtime = hass.config_entries.async_get_entry(entry_id).runtime_data
    assert runtime.history_request == request
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 45)
    assert runtime.history_status["status"] == "partial" and runtime.history_status["percent"] == 100
    assert runtime.history_status["source_count"] == 22 and runtime.history_status["days_with_cost"] > 0
    assert runtime.finance_plan == expected["plan"] and runtime.finance_plan["schedule"]["count"] == 11
    assert runtime.finance.revisions()["contracts"] == expected["catalogue"]
    for key in ("sources", "equipment", "equipment_graph", "period", "period_map", "temperature", "scope"):
        assert entry.options[key] == expected["options"][key]
    assert runtime.graph_epochs
    rebuilt = date.fromisoformat(expected["day"])
    row, = runtime.finance.history(runtime.scope, rebuilt, rebuilt+timedelta(days=1))["days"]
    assert row["kwh"] == 6 and row["justified_energy"] is None
    assert row["estimated_energy"] == 1
    unpriced = date.fromisoformat(expected["unpriced"])
    row, = runtime.finance.history(runtime.scope, unpriced, unpriced+timedelta(days=1))["days"]
    assert row["kwh"] == 6 and row["energy"] is None
    assert old.is_file() and sha256(old.read_bytes()).digest() == before and HAStore.database_path(new).is_file()
    await _fixture_cards(hass, url, CARDS)
    await _captures(hass, url, "after")
    request = runtime.history_request
    hass, _ = await setup_ha(restart_from=hass, recorder=True, browser=True, zone="Europe/Paris")
    runtime = hass.config_entries.async_get_entry(entry_id).runtime_data
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 8)
    assert runtime.history_request == request and runtime.history_status["status"] == "partial"
    assert runtime.finance_plan == expected["plan"]
    assert sha256(old.read_bytes()).digest() == before
    await hass.async_stop(force=True)
    await _child(package, lab, "restore")
    await _no_recorder(setup_ha, lab, expected)
    await _recover_after_crash(setup_ha, lab, expected)


async def test_beta4_factory_crash_precedes_native_transition_marker(setup_ha, tmp_path, monkeypatch):
    assert {name for _, name in socket.if_nameindex()} == {"lo"}, "Use a dedicated loopback-only namespace"
    from homeassistant.helpers import issue_registry as ir

    from custom_components.eleconomy.runtime import Runtime

    lab = tmp_path
    await _export_and_seed(lab)
    entry_id = json.loads((lab/"expected.json").read_text())["id"]
    backup = lab/"rollback"/".storage"/"eleconomy"
    before = {path.name: sha256(path.read_bytes()).digest() for path in backup.glob(f"{entry_id}.sqlite*")}
    assert before
    stage = await _stage_crash(lab, factory=True)
    native = json.loads((stage/".storage"/"core.config_entries").read_text())["data"]["entries"]
    saved = next(entry for entry in native if entry["entry_id"] == entry_id)
    assert not saved["data"].get("v10_transition") and saved["data"].get("nucleus") != 3
    root = stage/".storage"/"eleconomy"
    from custom_components.eleconomy.nucleus_ha import HAStore

    path = HAStore.database_path(root/f"{entry_id}.nucleus.sqlite")
    assert path.with_name(path.name+"-wal").exists()
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("SELECT payload FROM state WHERE key='factory'").fetchone() is None
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        assert db.execute("SELECT payload FROM state WHERE key='factory'").fetchone() == ("true",)

    starts = []

    async def unexpected_start(runtime):
        starts.append(runtime.entry.entry_id)
        pytest.fail("A tombstoned beta.4 entry attempted to start collection")

    monkeypatch.setattr(Runtime, "start", unexpected_start)
    hass, _ = await setup_ha(fixture_dir=stage, recorder=True, zone="Europe/Paris")
    async with asyncio.timeout(5):
        while hass.config_entries.async_get_entry(entry_id) is not None:
            await asyncio.sleep(.025)
    assert not starts and ir.async_get(hass).async_get_issue("eleconomy", f"reconstruct_v10_{entry_id}") is None
    assert {path.name: sha256(path.read_bytes()).digest() for path in root.glob(f"{entry_id}.sqlite*")} == before
    from custom_components.eleconomy.transition import pending_factory_removal

    assert not pending_factory_removal(path, "another-entry")


async def test_enedis_retry_verification_without_another_request(setup_ha, tmp_path, monkeypatch):
    from custom_components.eleconomy.engine.gateways import DailyMeasurement
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.nucleus_ha import HAFinance
    from custom_components.eleconomy.remote_port import RemoteSync
    from custom_components.eleconomy.runtime import Runtime
    from custom_components.eleconomy.transition import initialize
    from tests.nucleus_fixture import store_at
    from tests.test_completion import METER, TOKEN
    from tests.test_nucleus_n4 import DAY, REFERENCE, REQUEST, local_config, old_db

    hass, _ = await setup_ha(zone="Europe/Paris")
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite", mode="hybrid")
    store.transitioned = True
    old_db(old, store.zone)
    remote = {"gateway": "myelectricaldata", "history": 1, "credential_id": REFERENCE}
    initialize(store, old, {**local_config(), "mode": "hybrid", "remote": remote}, METER, REQUEST)
    now = bounds(DAY, store.zone)[0]
    store.close(now, era=0)
    runtime = SimpleNamespace(hass=hass, store=store, stopping=asyncio.Event(), now=lambda: now, notify=lambda _: None)
    runtime.refresh_imports = partial(Runtime.refresh_imports, runtime)
    sync = RemoteSync(runtime, {**remote, "meter": METER, "bearer": TOKEN})
    await sync.start()
    reads = []
    async def transport(kind, start, end, *, historical):
        reads.append((kind, start, end, historical))
        return (DailyMeasurement(DAY-timedelta(days=1), Decimal(10)),)
    monkeypatch.setattr(sync.provider, "read", transport)

    original = store._catalog_stamp
    stamps = []
    def competing_edit(db):
        stamp = original(db)
        if not stamps:
            HAFinance(store).apply({"id": "synthetic-edit", "contract": {
                "effective": bounds(DAY-timedelta(days=2), store.zone)[0], "regime": "base",
                "payload": {"supplier": "Fixture", "monthly": "31", "prices": {"base": ".30"}},
            }})
        stamps.append(stamp)
        return stamp
    monkeypatch.setattr(store, "_catalog_stamp", competing_edit)
    await sync.sync()
    job = REQUEST["id"]+":enedis"
    assert Imports(store).status(job)["phase"] == "costs" and Imports(store).status(job)["percent"] == 99
    await sync.sync()
    assert len(reads) == 1 and Imports(store).status(job)["status"] == "success"
    row, = HAFinance(store).history("grid_import", DAY-timedelta(days=1), DAY)["days"]
    assert row["justified_energy"] == 3
