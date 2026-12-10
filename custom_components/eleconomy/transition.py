"""One-way beta.4 catalogue recovery; the old energy database is never a source."""

from contextlib import closing, contextmanager
from datetime import timedelta
from hashlib import sha256
import hmac
import json
from os import SEEK_END
from pathlib import Path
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


def recover(path, config, meter, zone):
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
        if (command := config.get("finance_command")) and (command.get("contract") or command.get("colors")):
            if not old.execute("SELECT 1 FROM finance_commands WHERE id=?", (command["id"],)).fetchone():
                raise ValueError("A catalogue edit has not committed in beta.4")

        def setting(key):
            row = old.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else None

        if setting("maintenance_reset") or setting("maintenance_rebuild"):
            raise ValueError("Resolve the pending legacy maintenance first")
        if setting("zone") not in (None, zone):
            raise ValueError("The configured civil zone differs from beta.4")

        epochs = {role: (epoch, json.loads(src), suspended, opened)
                  for role, epoch, src, suspended, opened in old.execute(
                      "SELECT role,id,source,suspended,opened FROM epochs WHERE closed IS NULL")}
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
        for src in config["sources"]:
            role = src["role"]
            epoch, payload, suspended, _ = epochs.get(role, (None, None, None, None))
            proof = request.get("continuity", {}).get(role)
            if not proof:
                continue
            saved = setting(f"history_continuity:{epoch}:{request.get('id')}")
            if (payload == src and suspended is None and proof.get("epoch") == epoch
                    and saved and json.loads(saved) == proof):
                continuity[role] = {k: proof[k] for k in ("entity", "binding", "series", "since")}
            else:
                continuity_lost = True

        cooldown = {}
        for gateway in ("myelectricaldata", "conso_api"):
            state = json.loads(setting(f"remote_state:{gateway}") or "{}")
            cooldown[gateway] = {k: state[k] for k in ("next", "error") if k in state
                                 and (k == "next" or state[k] in ("reauth", "forbidden"))}
        bound = setting("remote_meter")
        if remote and bound is not None:
            salt = setting("remote_salt")
            if not salt or not meter or not hmac.compare_digest(
                hmac.digest(bytes.fromhex(salt), meter.encode(), "sha256").hex(), bound
            ):
                raise ValueError("Unverified gateway meter")
    return rows, restrictions, replacements, graph_ok, continuity, continuity_lost, cooldown, bound is not None


def initialize(store, path, config, meter, request):
    """Commit parameters and the receipt in the same initial SQLite transaction."""
    recovered = recover(path, config, meter, store.zone.key)
    rows, restrictions, replacements, graph_ok, continuity, lost, cooldown, bound = recovered
    receipt = sha256(dump([config, recovered]).encode()).hexdigest()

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
                            and store._get(db, "owner") == store.entry_id and saved.get("receipt") == receipt):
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
            if bound:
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
        if saved["receipt"] != receipt:
            raise ValueError("Recovered parameters differ from the pending reconstruction")
        # Check the copied values before activating the entry. No worker runs yet.
        for table, columns in CATALOG.items():
            if rows[table] != db.execute(f"SELECT {columns} FROM {table} ORDER BY 1,2").fetchall():
                raise ValueError("Recovered catalogue differs")
    return saved["request"], replacements, graph_ok, continuity, lost
