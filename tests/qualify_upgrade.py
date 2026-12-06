"""Opt-in package replacement from the published beta.1 tag in isolated Core.

Run this with Python 3.14 and tests/requirements-ha.txt in a loopback-only
network namespace. The first arguments are the GitHub tag ZIP and a new path.
Each Home Assistant start has its own process and imports its installed package.
"""

import asyncio
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
import logging
import os
from pathlib import Path, PurePosixPath
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
from threading import get_ident
from unittest.mock import patch
from zipfile import ZipFile

from homeassistant import bootstrap, core, loader
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("custom_components/eleconomy")
ENERGY = {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"}
CASES = {"base": ("local", "base"), "hphc": ("local", "hphc"), "tempo": ("local", "tempo"),
         "enedis": ("enedis", "base"), "hybrid": ("hybrid", "hphc")}
METER, BEARER = "00000000000001", "synthetic-gateway-test"


def version_check(package, version):
    assert json.loads((package / "manifest.json").read_text())["version"] == version


def extract_release(archive, package, version):
    package.mkdir(parents=True)
    with ZipFile(archive) as zipfile:
        files = set()
        for info in zipfile.infolist():
            path = PurePosixPath(info.filename)
            if info.is_dir() or path.parts[:3] != (f"home-assistant-eleconomy-{version}", *PACKAGE.parts):
                continue
            relative = path.parts[3:]
            assert relative and ".." not in relative and relative not in files
            files.add(relative)
            target = package.joinpath(*relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as file:
                file.write(zipfile.read(info))
        assert files and ("manifest.json",) in files
        if version == "0.1.0-beta.1":
            assert len(files) == 53
    version_check(package, version)


async def setup(config_dir, case):
    # Keep HA's native config entries, registry, auth, Recorder and shutdown.
    # The subprocess does not import candidate code before setting up the
    # config directory on sys.path.
    sys.path.insert(0, str(config_dir))
    hass = core.HomeAssistant(str(config_dir))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with patch.object(bootstrap, "DEFAULT_INTEGRATIONS", {"frontend", "network"}):
        assert await bootstrap.async_from_config_dict({
            "homeassistant": {"time_zone": "Europe/Paris", "name": f"Synthetic {case}"},
            "http": {"server_host": ["127.0.0.1"], "server_port": port},
            "config": {}, "recorder": {"commit_interval": 0, "auto_purge": False}, "sensor": [],
        }, hass) is hass
    assert {"http", "frontend", "recorder"} <= hass.config.components

    import custom_components.eleconomy as installed
    from custom_components.eleconomy.remote_port import HATransport

    assert Path(installed.__file__).parent == config_dir / PACKAGE

    async def gateway(_self, url, *, headers, params):
        assert url.startswith("https://www.v2.myelectricaldata.fr/") and headers["Authorization"] == f"Bearer {BEARER}"
        day = date.fromisoformat(params["end"]) - timedelta(days=1)
        return 200, None, {"success": True, "data": {
            "idPrm": METER, "pas": "P1D", "etapeMetier": "BEST", "typeValeur": "GLOBALE",
            "grandeur": [{"grandeurMetier": "CONS", "grandeurPhysique": "EA", "unite": "Wh",
                          "points": [{"d": str(day), "v": "11000"}]}],
        }}

    registry = er.async_get(hass)
    records = {key: registry.async_get_or_create("sensor", "fixture", f"upgrade_{key}").entity_id
               for key in ("main", "equipment", "signal")}
    for key in ("main", "equipment"):
        hass.states.async_set(records[key], "100", ENERGY)
    # Keep the tariff source identity but not a live Tempo observation that
    # could append a legitimate new revision during the replacement witness.
    hass.states.async_set(records["signal"], "unavailable")
    return hass, records, patch.object(HATransport, "get_json", gateway)


async def create_beta1(hass, sensors, case):
    from custom_components.eleconomy.engine.model import REGIMES

    mode, regime = CASES[case]
    mgr = hass.config_entries.flow
    flow = (await mgr.async_init("eleconomy", context={"source": SOURCE_USER}))["flow_id"]
    settings = {"mode": mode, "scope": "grid_import", "regime": regime,
                "equipment": [sensors["equipment"]], "confirm": True}
    if mode != "enedis":
        settings["energy"] = sensors["main"]
    assert (await mgr.async_configure(flow, settings))["step_id"] == "tariffs"
    tariffs = ({"period": sensors["signal"], "period_map": '{"A-CUSTOM": "hp", "B-CUSTOM": "hc"}'}
               if regime == "hphc" else {"period": sensors["signal"], "period_map": '{"A-CUSTOM":"blue_hp"}'}
               if regime == "tempo" else {})
    assert (await mgr.async_configure(flow, tariffs))["step_id"] == "advanced"
    advanced = {"raw_hours": 77, "half_days": 91, "history_days": 0, "energy_gap_minutes": 20,
                "absolute": 0.71, "relative": 9, "minimum": 0.28, "consecutive": 4}
    submitted = {**advanced, **({"configure_finance": True} if mode == "local" else {})}
    form = await mgr.async_configure(flow, submitted)
    now = dt_util.now().date()
    prices = {f"eur_{cat}": "0.20" for cat in REGIMES[regime].categories}
    finance = {"supplier": "Synthetic fixture", "effective": str(now - timedelta(days=4)),
               "confirm_ttc": True, "monthly_subscription": "25", **prices,
               "budget": "75", "equipment_graph": json.dumps({"devices": {
                   sensors["equipment"]: {"room": "Synthetic room", "category": "Synthetic group"},
               }})}
    if regime == "hphc":
        finance["hc"] = "22:00-06:00"
    if regime == "tempo":
        finance["colors"] = json.dumps({str(now): "blue"})
    if mode != "local":
        assert form["step_id"] == "remote"
        result = await mgr.async_configure(flow, {"meter": METER, "bearer": BEARER, "consent": True})
        entry = result["result"]
        await hass.async_block_till_done()
        opts = hass.config_entries.options
        ident = (await opts.async_init(entry.entry_id))["flow_id"]
        assert (await opts.async_configure(ident, settings))["step_id"] == "tariffs"
        assert (await opts.async_configure(ident, tariffs))["step_id"] == "advanced"
        assert (await opts.async_configure(ident, {**advanced, "configure_finance": True})
                )["step_id"] == f"finance_{regime}"
        assert (await opts.async_configure(ident, finance))["type"] == "create_entry"
    else:
        assert form["step_id"] == f"finance_{regime}"
        result = await mgr.async_configure(flow, finance)
        entry = result["result"]
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED, entry.reason
    return entry


async def create_beta2(hass, sensors, case):
    from custom_components.eleconomy.engine.model import REGIMES

    mode, regime = CASES[case]
    mgr = hass.config_entries.flow
    flow = (await mgr.async_init("eleconomy", context={"source": SOURCE_USER}))["flow_id"]
    steps = [{"mode": mode}]
    if mode != "enedis":
        steps.append({"energy": sensors["main"], "confirm": True})
    steps.extend([{"equipment": [sensors["equipment"]]}, {"regime": regime}])
    if regime != "base":
        steps.extend([{"period": sensors["signal"]},
                      {"state_hp" if regime == "hphc" else "state_blue_hp": "A-CUSTOM"}])
    prices = {"supplier": "Synthetic fixture", "effective": str(dt_util.now().date() - timedelta(days=4)),
              "confirm_ttc": True, "monthly_subscription": "25",
              **{f"eur_{cat}": "0.20" for cat in REGIMES[regime].categories}}
    if regime == "hphc":
        prices["hc"] = [{"start": "22:00:00", "end": "06:00:00"}]
    for form in (*steps, prices, {"budget": "75"}):
        response = await mgr.async_configure(flow, form)
        assert not response.get("errors"), response
    result = await mgr.async_configure(flow, {"next": "create"})
    if mode != "local":
        assert result["step_id"] == "remote"
        result = await mgr.async_configure(flow, {"meter": METER, "bearer": BEARER, "consent": True})
    entry = result["result"]
    await hass.async_block_till_done()
    if mode != "local":
        runtime = entry.runtime_data
        today = dt_util.utcnow().astimezone(runtime.store.zone).date()
        await collect(hass, runtime, today-timedelta(days=1), runtime.scope, 11)
    opts = hass.config_entries.options
    flow = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(flow, {"next_step_id": "advanced_only"})
    assert (await opts.async_configure(flow, {"raw_hours": 77, "half_days": 91, "history_days": 0,
                                             "consecutive": 4}))["type"] == "create_entry"
    await hass.async_block_till_done()
    flow = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(flow, {"next_step_id": "finance_only"})
    if regime == "tempo":
        # A command writing Tempo revisions is deliberately separate from
        # group settings in beta.2.
        finance = {"colors": [{"date": str(dt_util.now().date()-timedelta(days=1)), "color": "white"}]}
        assert (await opts.async_configure(flow, finance))["type"] == "create_entry"
        await hass.async_block_till_done()
        flow = (await opts.async_init(entry.entry_id))["flow_id"]
        await opts.async_configure(flow, {"next_step_id": "finance_only"})
    assert (await opts.async_configure(flow, {"equipment_graph": {"devices": [
        {"entity": sensors["equipment"], "room": "Synthetic room", "category": "Synthetic group", "include": True},
    ]}}))["type"] == "create_entry"
    await hass.async_block_till_done()
    return entry


async def collect(hass, runtime, now, scope, expected):
    async with asyncio.timeout(12):
        while True:
            row = await hass.async_add_executor_job(runtime.store.day, now, scope)
            if row and row.get("total") and not row["pending"] and Decimal(row["total"]["value"]) == expected:
                return row
            await asyncio.sleep(.035)


def persisted(path, *, history=False):
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (10,)
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        if history:
            return {name: db.execute(f"SELECT * FROM {name} ORDER BY 1,2,3").fetchall()
                    for name in ("profiles", "daily", "finance_evidence", "official_origins")}
        return {name: db.execute(f"SELECT * FROM {name} ORDER BY 1,2").fetchall()
                for name in ("contracts", "contract_revisions", "tempo_revisions")}


async def stage(config_dir, case, creating, source_version, target_version):
    version_check(config_dir / PACKAGE, source_version if creating else target_version)
    hass, sensors, gateway = await setup(config_dir, case)
    proof = config_dir.parent / f"{case}.json"
    with gateway:
        await hass.async_start()
        try:
            if creating:
                create = create_beta2 if source_version.endswith("beta.2") else create_beta1
                entry = await create(hass, sensors, case)
            else:
                entry, = hass.config_entries.async_entries("eleconomy")
            runtime = entry.runtime_data
            zone = runtime.store.zone
            now = dt_util.utcnow().astimezone(zone).date()
            remote = runtime.remote is not None
            mode, _ = CASES[case]
            config = dict(entry.options or entry.data)
            assert remote == (mode != "local")
            assert config["raw_hours"] == 77 and config["half_days"] == 91 and config["consecutive"] == 4
            assert runtime.finance_plan["budget"] == "75"
            assert runtime.equipment_graph["devices"]
            original = None if creating else json.loads(proof.read_text())
            if original:
                assert entry.entry_id == original["id"]
                assert config == original["entry"]
                assert runtime.epochs == original["epochs"]
                assert json.loads(json.dumps(persisted(runtime.store.path))) == original["revisions"]
                restored = json.loads(json.dumps(persisted(runtime.store.path, history=True)))
                for table, rows in original["history"].items():
                    assert all(row in restored[table] for row in rows), table
            if remote:
                assert runtime.remote.credentials.meter == METER
                assert not runtime.invalid
                await collect(hass, runtime, now - timedelta(days=1), runtime.scope, 11)

            def sample(entity, value):
                hass.states.async_set(entity, str(value), ENERGY)

            reported = []
            for key, delta in (("equipment", Decimal(".1")), ("main", Decimal(".2"))):
                if mode == "enedis":
                    continue
                entity = sensors[key]
                sample(entity, 100)
                reported.append((entity, delta))
            if reported:
                await asyncio.sleep(8.0)  # 0.2 kWh is plausible over 8 seconds with the fixture's 100 kW bound
            for entity, delta in reported:
                sample(entity, 100 + delta)
            await hass.async_block_till_done()
            runtime.tick = True
            runtime.wake.set()
            for entity, delta in reported:
                expected = delta * (1 if creating else 2)
                await collect(hass, runtime, now, runtime.sources[entity].scope, expected)
            if mode != "enedis":
                main = await collect(hass, runtime, now, runtime.scope, Decimal(".2" if creating else ".4"))
                assert main["total"]["origin"] != "myelectricaldata"
            if not creating:
                mgr = hass.config_entries.options
                flow = (await mgr.async_init(entry.entry_id))["flow_id"]
                assert (await mgr.async_configure(flow, {"next_step_id": "advanced_only"}))["step_id"] == "advanced"
                keep = {key: config[key] for key in ("tempo_auto",) if key in config}
                result = await mgr.async_configure(flow, {"relative": 8, **keep})
                assert result["type"] == "create_entry", result["type"]
                await hass.async_block_till_done()
                assert entry.runtime_data is not runtime
                assert entry.runtime_data.epochs == original["epochs"]
                assert dict(entry.options) == {**config, "relative": 8}
                assert json.loads(json.dumps(persisted(runtime.store.path))) == original["revisions"]
        finally:
            await hass.async_stop()
        if creating:
            proof.write_text(json.dumps({"id": entry.entry_id, "entry": config, "epochs": runtime.epochs,
                                         "revisions": persisted(runtime.store.path),
                                         "history": persisted(runtime.store.path, history=True)}))
        print(f"{case}: {'source arrêt normal et conservation des preuves' if creating else 'candidat conservation et collecte, option modifiée'}",
              flush=True)


async def finance_crash_stage(config_dir, phase):
    assert config_dir.name == "finance-crash-fixture"
    assert (config_dir / "synthetic-crash-test").read_text() == "disposable"
    version_check(config_dir / PACKAGE, json.loads((ROOT / PACKAGE / "manifest.json").read_text())["version"])
    hass, _, gateway = await setup(config_dir, "finance recovery")
    with gateway:
        await hass.async_start()
        try:
            entry, = hass.config_entries.async_entries("eleconomy")
            runtime = entry.runtime_data
            assert runtime.finance_plan["budget"] == "75"
            original_command = dict(entry.options)["finance_command"]
            assert original_command == entry.data["finance_command"]
            history = await hass.async_add_executor_job(runtime.finance.revisions)
            contracts = history["contracts"]
            mgr = hass.config_entries.options
            ident = (await mgr.async_init(entry.entry_id))["flow_id"]
            assert (await mgr.async_configure(ident, {"next_step_id": "finance_only"}))["step_id"] == "finance_base"
            rates = {"supplier": "Synthetic fixture", "effective": "2030-01-01", "eur_base": "0.31",
                     "monthly_subscription": "25", "confirm_ttc": True}
            if phase == "recover":
                assert len(contracts) == 2 and contracts[0]["prices"] == {"base": "0.31"}
                assert contracts[1]["prices"] == {"base": "0.20"}
                assert (await mgr.async_configure(ident, rates))["type"] == "create_entry"
                await hass.async_block_till_done()
                assert await hass.async_add_executor_job(entry.runtime_data.finance.revisions) == history
                assert dict(entry.options)["finance_command"] == original_command
                assert entry.runtime_data.finance_plan["budget"] == "75"
                print("Finance recovery: exactly one new rate after resubmission; budget and HA command unchanged.",
                      flush=True)
                return
            assert len(contracts) == 1 and contracts[0]["prices"] == {"base": "0.20"}
            result = await mgr.async_configure(ident, {**rates, "budget": "85"})
            assert result["errors"] == {"base": "separate_finance_edit"}
            assert await hass.async_add_executor_job(runtime.finance.revisions) == history
            assert runtime.finance_plan["budget"] == "75"
            apply = runtime.finance.apply

            def commit_and_crash(*args):
                if phase == "kill-after":
                    apply(*args)
                    assert runtime.finance.revisions()["contracts"][0]["prices"] == {"base": "0.31"}
                    print("Finance recovery: stopping disposable Core immediately after SQLite commit.", flush=True)
                    os.kill(os.getpid(), signal.SIGKILL)
                else:
                    assert phase == "kill-before" and runtime.finance.revisions() == history
                    transaction = runtime.store.transaction
                    owner = get_ident()

                    @contextmanager
                    def interrupt_commit(**kwargs):
                        with transaction(**kwargs) as db:
                            yield db
                            if get_ident() == owner:
                                assert db.in_transaction
                                assert db.execute("SELECT COUNT(*) FROM contract_revisions").fetchone() == (2,)
                                print("Finance recovery: stopping disposable Core after writes, before SQLite commit.",
                                      flush=True)
                                os.kill(os.getpid(), signal.SIGKILL)

                    with patch.object(runtime.store, "transaction", interrupt_commit):
                        apply(*args)

            with patch.object(runtime.finance, "apply", commit_and_crash):
                await mgr.async_configure(ident, rates)
            raise AssertionError("The crash barrier was not reached")
        finally:
            await hass.async_stop()


def main():
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise SystemExit("Run in a dedicated loopback-only namespace.")
    if sys.argv[1] == "--stage":
        asyncio.run(stage(Path(sys.argv[2]), sys.argv[3], sys.argv[4] == "before", *sys.argv[5:7]))
        return
    if sys.argv[1] == "--crash-stage":
        asyncio.run(finance_crash_stage(Path(sys.argv[2]), sys.argv[3]))
        return
    archive, root = (Path(arg).resolve() for arg in sys.argv[1:3])
    crash = "--finance-crash" in sys.argv[3:]
    source_version = "0.1.0-beta.2" if "--beta2" in sys.argv[3:] else "0.1.0-beta.1"
    target_version = json.loads((ROOT / PACKAGE / "manifest.json").read_text())["version"]
    cases = [arg for arg in sys.argv[3:] if arg not in ("--finance-crash", "--beta2")] or CASES
    assert not crash or "base" in cases
    root.mkdir(mode=0o700)
    print(f"{source_version} source ZIP SHA-256: {sha256(archive.read_bytes()).hexdigest()}", flush=True)
    for case in cases:
        config = root / case
        extract_release(archive, config / PACKAGE, source_version)
        launch = [sys.executable, __file__, "--stage", str(config), case]
        subprocess.run([*launch, "before", source_version, target_version], cwd=root, check=True, timeout=90)
        # Only the installed component is replaced. Keep it alongside the
        # fixture, not in the HA config directory; never touch `.storage`.
        (config / PACKAGE).rename(root / f"{case}-source-package")
        shutil.copytree(ROOT / PACKAGE, config / PACKAGE, ignore=shutil.ignore_patterns("__pycache__"))
        subprocess.run([*launch, "after", source_version, target_version], cwd=root, check=True, timeout=90)
    if crash:
        target = root / "finance-crash-fixture"
        shutil.copytree(root / "base", target)
        (target / "synthetic-crash-test").write_text("disposable")
        launch = [sys.executable, __file__, "--crash-stage", str(target)]
        for phase in ("before", "after"):
            killed = subprocess.run([*launch, f"kill-{phase}"], cwd=root, capture_output=True, timeout=30)
            assert killed.returncode == -signal.SIGKILL and f"{phase} SQLite commit.".encode() in killed.stdout, (
                killed.returncode, killed.stdout.decode(), killed.stderr.decode(),
            )
            print(killed.stdout.decode().strip(), flush=True)
        subprocess.run([*launch, "recover"], cwd=root, check=True, timeout=30)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    os.umask(0o077)
    main()
