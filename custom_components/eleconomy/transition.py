"""One-way beta.4 catalogue recovery; the old energy database is never a source."""

from contextlib import closing, contextmanager
from datetime import timedelta
from hashlib import sha256
import hmac
import json
from os import SEEK_END
from pathlib import Path
import re
from secrets import token_hex
from shutil import copyfile
import sqlite3
from stat import S_ISREG
from tempfile import TemporaryDirectory

from .engine.tariffs import COLORS, Contract, date_value
from .engine.gateways import ConsoAPI
from .nucleus.imports import Imports
from .nucleus.store import dump

V10 = 0x454C4543
SIDECARS = ("-wal", "-shm", "-journal")
CATALOG = {
    "contracts": "id,started_at",
    "contract_revisions": "effective,revision,contract_id,contract_start,kind,action,regime,requested_end,ceiling,payload",
    "tempo_revisions": "day,revision,color,origin",
}
REQUIRED_V10_TABLES = {*CATALOG, "settings", "epochs", "finance_commands"}
LEGACY_DIGEST = re.compile(r"[a-f0-9]{64}")
NATIVE_ID = re.compile(r"[a-f0-9]{32}")


def paths(hass, entry):
    root = Path(hass.config.path(".storage", "eleconomy"))
    return root / f"{entry.entry_id}.sqlite", root / f"{entry.entry_id}.nucleus.sqlite"


def _signature(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Aliased legacy storage")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def legacy_kind(path):
    """Distinguish a missing, recognized or incompatible file without opening SQLite."""
    try:
        if not _signature(path):
            return "incompatible" if any(_signature(path.with_name(path.name + s)) for s in SIDECARS) else "missing"
        with path.open("rb") as stream:
            header = stream.read(100)
        if (len(header) == 100 and header[:16] == b"SQLite format 3\0"
                and int.from_bytes(header[60:64]) == 10 and int.from_bytes(header[68:72]) == V10):
            return "v10"
    except (OSError, ValueError):
        pass
    return "incompatible"


def pending_factory_removal(path, entry_id):
    """Recognize only a committed removal for this entry, including in its WAL."""
    from .nucleus_ha import HAStore

    try:
        if not _signature(path):
            return False
        with path.open("rb") as stream:
            header = stream.read(100)
        if header[:16] != b"SQLite format 3\0" or int.from_bytes(header[68:72]) != HAStore.application_id:
            return False
        for suffix in SIDECARS:
            _signature(path.with_name(path.name + suffix))
        uri = path.absolute().as_uri() + "?mode=ro"
        # The owner is planted at initial file publication, before WAL mode.
        # Do not touch the live sidecars of another entry's database.
        with closing(sqlite3.connect(uri + "&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if HAStore._get(db, "owner") != entry_id:
                return False
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            reset = HAStore._get(db, "ha_reset")
            return (HAStore._get(db, "owner") == entry_id and HAStore._get(db, "factory") is True
                    and isinstance(reset, dict) and reset.get("operation") == "factory"
                    and HAStore._get(db, "era") == reset.get("era"))
    except (OSError, sqlite3.Error, ValueError):
        return False


@contextmanager
def catalogue_snapshot(path):
    """Read immutable storage, or recover WAL/hot journal on a disposable private copy."""
    if legacy_kind(path) != "v10":
        raise ValueError("Expected beta.4 SQLite v10")
    files = [path, *(path.with_name(path.name + s) for s in SIDECARS)]
    before = [_signature(part) for part in files]
    with TemporaryDirectory(prefix="eleconomy-v10-") as directory:
        target = path
        uri = "?mode=ro&immutable=1"
        if any(before[1:]):
            target = Path(directory) / path.name
            for idx in (0, 1, 3):  # SQLite rebuilds its shared memory on the copy.
                if before[idx]:
                    copyfile(files[idx], Path(directory) / files[idx].name)
            if before[3] and before[3][2] >= 8:
                # Never let journal recovery on a copy refer to other files.
                with target.with_name(target.name + "-journal").open("rb") as stream:
                    stream.seek(-8, SEEK_END)
                    if stream.read() == bytes.fromhex("d9d505f920a163d7"):
                        raise ValueError("Unsupported SQLite super-journal")
            uri = "?mode=rw"
        with closing(sqlite3.connect(target.absolute().as_uri() + uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            if (db.execute("PRAGMA application_id").fetchone()[0] != V10
                    or db.execute("PRAGMA user_version").fetchone()[0] != 10):
                raise ValueError("Expected beta.4 SQLite v10")
            tables = {name for schema, name, kind, *_ in db.execute("PRAGMA table_list")
                      if schema == "main" and kind == "table"}
            if not REQUIRED_V10_TABLES <= tables:
                raise ValueError("Expected beta.4 catalogue and source tables")
            yield db
        if before != [_signature(part) for part in files]:
            raise ValueError("Legacy storage changed; stop beta.4 before retrying")


def recover(path, config, meter, zone, *, latest_only=False):
    """Extract editable business data and read only the metadata needed to check guards."""
    remote = config.get("remote") if config.get("mode") != "local" else None
    with catalogue_snapshot(path) as old:
        rows = {table: old.execute(f"SELECT {columns} FROM {table} ORDER BY 1,2").fetchall()
                for table, columns in CATALOG.items()}
        # Source/feed colors can be obtained anew. Preserve dated manual inputs
        # including explicit withdrawals and their journal order.
        rows["tempo_revisions"] = [row for row in rows["tempo_revisions"] if row[3] == "manual"]
        for day, rev, color, _ in rows["tempo_revisions"]:
            date_value(day)
            if rev <= 0 or color is not None and color not in COLORS:
                raise ValueError("Invalid manual Tempo calendar")
        for at, rev, _, _, _, _, regime, end, _, payload in rows["contract_revisions"]:
            Contract.parse(at, rev, regime, {**json.loads(payload), "end": end})
        command = config.get("finance_command") or {}
        command_id = command.get("id", "")
        committed_command = bool(NATIVE_ID.fullmatch(command_id) and
                                 old.execute("SELECT 1 FROM finance_commands WHERE id=?", (command_id,)).fetchone())
        if not committed_command and (command.get("contract") or command.get("colors")):
            raise ValueError("A catalogue edit has not committed in beta.4")

        def setting(key):
            row = old.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else None

        if setting("maintenance_reset") or setting("maintenance_rebuild"):
            raise ValueError("Resolve the pending legacy maintenance first")
        if setting("zone") not in (None, zone):
            raise ValueError("The configured civil zone differs from beta.4")

        epochs = {}
        same_confirmation = False
        confirmation = config.get("confirmation", "")
        configured = {src["role"]: src for src in config["sources"]}
        for role, epoch, raw, suspended, opened, approved in old.execute(
                "SELECT role,id,source,suspended,opened,confirmation FROM epochs WHERE closed IS NULL"):
            src = json.loads(raw)
            epochs[role] = (epoch, src, suspended, opened)
            if NATIVE_ID.fullmatch(confirmation) and approved == confirmation and configured.get(role) == src:
                same_confirmation = True
        restrictions = {src["entity"]: until for _, src, until, _ in epochs.values() if until is not None}
        replacements = dict(config.get("history_replacements", {}))
        request = config.get("history_request") or {}
        closed_roles = {role for role, in old.execute("SELECT DISTINCT role FROM epochs WHERE closed IS NOT NULL")}
        for src in config["sources"]:
            role, identity = src["role"], src["identity"]
            if role in request.get("roles", ()) and request.get("replacement_since"):
                replacements[identity] = max(replacements.get(identity, 0), request["replacement_since"])
            if role in epochs and role in closed_roles:
                # The last assignment was not the first. Preserve the limit
                # of the role, not the old epoch id or its acquisition state.
                replacements[identity] = max(replacements.get(identity, 0), epochs[role][3])

        graph = config.get("equipment_graph") or {}
        graph_ok = not graph.get("attestation")
        if attestation := graph.get("attestation"):
            mapping = {}
            for src in config["sources"]:
                if src["scope"] in graph["devices"] or (
                    src["scope"] == graph["reference"] and src["role"] in ("energy", "power")
                ):
                    epoch, payload, _, _ = epochs.get(src["role"], (None, None, None, None))
                    if (payload != src or src["identity"].startswith("unregistered:")
                            or src["entity"] in restrictions):
                        break
                    mapping.setdefault(src["scope"], []).append(epoch)
            else:
                binding = setting(f"finance_graph_binding:{attestation}")
                graph_ok = bool(mapping and binding and
                                {scope: sorted(ids) for scope, ids in mapping.items()} == json.loads(binding))

        continuity, continuity_lost = {}, False
        admitted = {} if latest_only else _admitted_history(old)
        for src in config["sources"]:
            role = src["role"]
            epoch, payload, suspended, _ = epochs.get(role, (None, None, None, None))
            proof = request.get("continuity", {}).get(role)
            if proof:
                saved = setting(f"history_continuity:{epoch}:{request.get('id')}")
                if (payload == src and suspended is None and proof.get("epoch") == epoch
                        and saved and json.loads(saved) == proof):
                    continuity[role] = {k: proof[k] for k in ("entity", "binding", "series", "since")}
                else:
                    continuity_lost = True
            if latest_only or payload != src or suspended is not None or src["kind"] != "energy":
                continue
            candidates = [p for p in admitted.get(epoch, ()) if _admitted_continuity(p, src, epoch)]
            if role in continuity:
                # Another request can extend the *same* attested interval, not
                # supply authority for a different registry revision or series.
                current = continuity[role]
                candidates = [p for p in candidates if all(p[k] == current[k] for k in ("binding", "series"))]
            elif candidates and any((p["binding"], p["series"]) !=
                                    (candidates[0]["binding"], candidates[0]["series"]) for p in candidates):
                continuity_lost = True
                continue
            if candidates:
                accepted = min(candidates, key=lambda p: p["since"])
                continuity[role] = {k: accepted[k] for k in ("entity", "binding", "series", "since")}

        cooldown = {}
        same_gateway = False
        bound = setting("remote_meter")
        salt = setting("remote_salt")
        if bound is not None and (not LEGACY_DIGEST.fullmatch(bound) or not salt or not LEGACY_DIGEST.fullmatch(salt)):
            raise ValueError("Invalid legacy meter restriction")
        digest = (hmac.digest(bytes.fromhex(salt), meter.encode(), "sha256").hex()
                  if salt and LEGACY_DIGEST.fullmatch(salt) and meter else None)
        if remote and bound is not None and (digest is None or not hmac.compare_digest(digest, bound)):
            raise ValueError("Unverified gateway meter")
        for gateway in ("myelectricaldata", "conso_api"):
            state = json.loads(setting(f"remote_state:{gateway}") or "{}")
            if remote and remote["gateway"] == gateway:
                credential = remote.get("credential_id", "")
                same_gateway = (bool(NATIVE_ID.fullmatch(credential)) and state.get("credential_id") == credential
                                and digest is not None and hmac.compare_digest(state.get("identity", ""), digest))
            cooldown[gateway] = {k: state[k] for k in ("next", "error") if k in state
                                 and (k == "next" or state[k] in ("reauth", "forbidden"))}
        # v10 has no owner field. A filename and a zone alone are not evidence
        # that these dated tariffs belong to this Home Assistant entry.
        if not (same_confirmation or committed_command or same_gateway):
            raise ValueError("Cannot establish that this v10 catalogue belongs to this entry")
    binding = (salt, bound) if bound is not None else None
    return rows, restrictions, replacements, graph_ok, continuity, continuity_lost, cooldown, binding


def _admitted_continuity(proof, src, epoch):
    if not isinstance(proof, dict) or proof.get("epoch") != epoch or proof.get("entity") != src["entity"]:
        return False
    binding, series, since = (proof.get(k) for k in ("binding", "series", "since"))
    return (isinstance(binding, list) and len(binding) == 3 and binding[0] == src["identity"]
            and all(type(t) is int for t in (*binding[1:], since)) and 0 < binding[1] <= since < binding[2]
            and isinstance(series, list) and len(series) == 2 and type(series[0]) is int and series[0] > 0
            and series[1] in ("Wh", "kWh", "MWh"))


def _admitted_history(old):
    admitted = {}
    for key, raw in old.execute("SELECT key,value FROM settings WHERE key GLOB 'history_continuity:[0-9]*:*'"):
        _, epoch, job = key.split(":", 2)
        if epoch.isdecimal() and job:
            admitted.setdefault(int(epoch), []).append(json.loads(raw))
    return admitted


def admitted_after_transition(path, candidates):
    """Read only attestations on matching active v10 roles, never old energy."""
    with catalogue_snapshot(path) as old:
        admitted = _admitted_history(old)
        result = {}
        for role, epoch, raw in old.execute("SELECT role,id,source FROM epochs WHERE closed IS NULL "
                                            "AND suspended IS NULL"):
            if (candidate := candidates.get(role)) is None:
                continue
            src, binding, signature = candidate
            if json.loads(raw) != src:
                continue
            matches = [p for p in admitted.get(epoch, ()) if _admitted_continuity(p, src, epoch)
                       and p["binding"] == list(binding) and p["series"] == signature]
            if matches:
                result[role] = min(p["since"] for p in matches)
    return result


def initialize(store, path, config, meter, request):
    """Commit parameters and the receipt in the same initial SQLite transaction."""
    recovered = recover(path, config, meter, store.zone.key)
    rows, restrictions, replacements, graph_ok, continuity, lost, cooldown, binding = recovered
    receipt = sha256(dump([config, recovered]).encode()).hexdigest()

    def matching_receipt(saved):
        if saved == receipt:
            return True
        # A beta.5 activation may already have published SQLite (and its
        # Recorder plan) before HA persisted the config entry marker.
        legacy = recover(path, config, meter, store.zone.key, latest_only=True)
        return saved == sha256(dump([config, legacy]).encode()).hexdigest()

    # Store publishes a complete file by linking it before unlinking the
    # staging name. A stopped process can leave both names to the same inode.
    # Only release that private staging alias, never an old or foreign file.
    new = store.pending_path
    try:
        info = new.lstat()
    except FileNotFoundError:
        pass
    else:
        if S_ISREG(info.st_mode) and info.st_nlink == 2:
            for candidate in new.parent.glob(".nucleus-init-*"):
                alias = candidate.lstat()
                if (alias.st_dev, alias.st_ino) != (info.st_dev, info.st_ino):
                    continue
                with store._owner_connection() as db:
                    saved = store._get(db, "v10_reconstruction") or {}
                    if (db.execute("PRAGMA application_id").fetchone()[0] == store.application_id
                            and store._get(db, "owner") == store.entry_id and matching_receipt(saved.get("receipt"))):
                        candidate.unlink()
                break

    def seed(db):
        for table, columns in CATALOG.items():
            params = ",".join("?" for _ in columns.split(","))
            db.executemany(f"INSERT INTO {table} ({columns}) VALUES ({params})", rows[table])
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Invalid catalogue reference")
        store._catalog(db)
        store._set(db, "v10_reconstruction", {"receipt": receipt, "request": request})
        if restrictions:
            store._set(db, "v10_source_restrictions", restrictions)
        if meter:
            salt = token_hex(32)
            identity = hmac.digest(bytes.fromhex(salt), meter.encode(), "sha256").hex()
            remote = config["remote"]
            cooldown[remote["gateway"]] = {
                **cooldown[remote["gateway"]], "identity": identity, "credential_id": remote["credential_id"],
            }
            store._set(db, "remote_salt", salt)
            if binding:
                store._set(db, "remote_meter", identity)
            job = f"{request['id']}:enedis"
            end = date_value(request["end"])
            depth = remote["history"] or 1095
            if remote["gateway"] == ConsoAPI.name:
                depth = min(depth, ConsoAPI.max_days)
            jobs = Imports(store)
            jobs.start(job, {"kind": "enedis", "reconstruction": True, "gateway": remote["gateway"]},
                       era=0, _db=db)
            jobs.plan(job, [(end-timedelta(days=i+1), "grid", remote["gateway"]) for i in range(depth)],
                      era=0, newest=True, _db=db)
            store._set(db, "v10_enedis_job", job)
        elif binding:
            # Local mode has no PRM to rekey. Retain only the equality guard
            # proved to belong to this v10 file, never a gateway reservation.
            store._set(db, "remote_salt", binding[0])
            store._set(db, "remote_meter", binding[1])
        for gateway, guard in cooldown.items():
            if guard:
                store._set(db, f"remote_state:{gateway}", dump(guard))

    store.transition_seed = seed
    try:
        store.initialize()
    finally:
        store.transition_seed = None
    with store.transaction(write=False) as db:
        saved = store._get(db, "v10_reconstruction")
        if not matching_receipt(saved["receipt"]):
            raise ValueError("Recovered parameters differ from the pending reconstruction")
        prior = db.execute("SELECT progress FROM jobs WHERE id=?", (saved["request"]["id"],)).fetchone()
        if prior:
            # Do not replace the authority of an already started job. Existing
            # progress, cursor and parameters must agree exactly on resumption.
            continuity = json.loads(prior[0])["parameters"]["request"]["v10_continuity"]
        # Some runtime data may have committed before HA persisted its entry
        # marker. Keep it; the recovered catalogue rows must still all exist.
        for table, columns in CATALOG.items():
            saved_rows = set(db.execute(f"SELECT {columns} FROM {table}"))
            if not set(rows[table]) <= saved_rows:
                raise ValueError("Recovered catalogue differs")
    return saved["request"], replacements, graph_ok, continuity, lost
