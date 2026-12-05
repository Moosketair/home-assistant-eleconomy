"""Eleconomy reference schema. Versions 1–9 were undistributed prototypes."""

SCHEMA = 10
APPLICATION_ID = 0x454C4543  # ELEC

CREATE_SCHEMA = (
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE epochs (
            id INTEGER PRIMARY KEY, source TEXT NOT NULL, role TEXT NOT NULL,
            opened INTEGER NOT NULL, closed INTEGER,
            confirmation TEXT NOT NULL DEFAULT '', suspended INTEGER,
            CHECK (closed IS NULL OR closed >= opened)
        )""",
        "CREATE UNIQUE INDEX active_role ON epochs (role) WHERE closed IS NULL",
        """CREATE TABLE checkpoint (
            epoch INTEGER PRIMARY KEY REFERENCES epochs(id), at INTEGER NOT NULL,
            value TEXT, reset TEXT
        )""",
        """CREATE TABLE profiles (
            day TEXT NOT NULL, grain TEXT NOT NULL CHECK (grain IN ('day','half','tariff')),
            epoch INTEGER NOT NULL REFERENCES epochs(id),
            origin TEXT NOT NULL CHECK (origin IN ('live','recorder','statistics')),
            bucket INTEGER NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (day, grain, epoch, origin, bucket)
        ) WITHOUT ROWID""",
        "CREATE INDEX profiles_epoch ON profiles(epoch, day, grain)",
        """CREATE TABLE revisions (
            day TEXT NOT NULL, scope TEXT NOT NULL, revision INTEGER NOT NULL,
            kwh TEXT, complete INTEGER NOT NULL, withdrawn INTEGER NOT NULL,
            PRIMARY KEY (day, scope, revision)
        ) WITHOUT ROWID""",
        """CREATE TABLE work (
            day TEXT PRIMARY KEY, generation INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0
        )""",
        """CREATE TABLE daily (
            day TEXT NOT NULL REFERENCES work(day), scope TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (day, scope)
        ) WITHOUT ROWID""",
        """CREATE TABLE differences (
            day TEXT NOT NULL REFERENCES work(day), scope TEXT NOT NULL,
            pair TEXT NOT NULL, payload TEXT NOT NULL, divergent INTEGER NOT NULL,
            PRIMARY KEY (day, scope, pair)
        ) WITHOUT ROWID""",
        """CREATE TABLE contracts (
            id INTEGER PRIMARY KEY, started_at INTEGER NOT NULL,
            UNIQUE (id, started_at)
        ) STRICT""",
        """CREATE TABLE contract_revisions (
            effective INTEGER NOT NULL, revision INTEGER NOT NULL CHECK (revision > 0),
            contract_id INTEGER NOT NULL, contract_start INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('contract','price')),
            action TEXT CHECK (action IN ('contract','prices','correct','reschedule','cancel','automatic')),
            regime TEXT NOT NULL CHECK (regime IN ('base','hphc','tempo')),
            requested_end INTEGER, ceiling INTEGER,
            payload TEXT NOT NULL CHECK (json_valid(payload) AND json_type(payload)='object'),
            PRIMARY KEY (effective,revision),
            FOREIGN KEY (contract_id,contract_start) REFERENCES contracts(id,started_at),
            CHECK ((kind='contract' AND effective=contract_start AND ceiling IS NULL
                    AND (action IS NULL OR action NOT IN ('prices','automatic')))
                OR (kind='price' AND effective>contract_start AND action IS NOT NULL AND action<>'contract')),
            CHECK (requested_end IS NULL OR requested_end>effective),
            CHECK (ceiling IS NULL OR (ceiling>effective AND (requested_end IS NULL OR ceiling<=requested_end))),
            CHECK (action IS NOT 'automatic' OR requested_end IS NOT NULL)
        ) WITHOUT ROWID, STRICT""",
        "CREATE INDEX tariff_heads ON contract_revisions (effective,contract_id,revision DESC)",
        """CREATE TABLE health (
            reason TEXT PRIMARY KEY, count INTEGER NOT NULL CHECK (count > 0)
        )""",
        """CREATE TABLE bucket_quality (
            day TEXT NOT NULL, epoch INTEGER NOT NULL REFERENCES epochs(id), reason TEXT NOT NULL,
            count INTEGER NOT NULL, PRIMARY KEY (day, epoch, reason)
        ) WITHOUT ROWID""",
        """CREATE TABLE tariff_periods (
            day TEXT NOT NULL, epoch INTEGER NOT NULL REFERENCES epochs(id),
            category TEXT NOT NULL, duration INTEGER NOT NULL,
            PRIMARY KEY (day, epoch, category)
        ) WITHOUT ROWID""",
        "CREATE INDEX half_by_day ON profiles(day) WHERE grain='half'",
        """CREATE TABLE historical_changes (
            id INTEGER PRIMARY KEY, day TEXT NOT NULL, epoch INTEGER NOT NULL REFERENCES epochs(id),
            origin TEXT NOT NULL, previous TEXT NOT NULL, updated TEXT NOT NULL,
            grain TEXT NOT NULL DEFAULT 'day'
        )""",
        "CREATE INDEX historical_changes_lookup ON historical_changes(day,epoch,id)",
        """CREATE TABLE unallocated (
            epoch INTEGER NOT NULL REFERENCES epochs(id), civil_left TEXT NOT NULL, civil_right TEXT NOT NULL,
            start INTEGER NOT NULL, end INTEGER NOT NULL, measured_kwh TEXT NOT NULL,
            PRIMARY KEY (civil_left,epoch,start)
        ) WITHOUT ROWID""",
        "CREATE INDEX unallocated_right ON unallocated(civil_right)",
        """CREATE TABLE tempo_revisions (
            day TEXT NOT NULL, revision INTEGER NOT NULL, color TEXT, origin TEXT NOT NULL,
            PRIMARY KEY(day,revision)
        ) WITHOUT ROWID""",
        """CREATE TABLE finance_commands (id TEXT PRIMARY KEY) WITHOUT ROWID""",
        """CREATE TABLE finance_evidence (
            day TEXT NOT NULL, epoch INTEGER NOT NULL REFERENCES epochs(id), origin TEXT NOT NULL,
            basis TEXT NOT NULL CHECK(basis IN ('spans','halves')), payload TEXT NOT NULL,
            PRIMARY KEY(day,epoch,origin,basis)
        ) WITHOUT ROWID""",
        """CREATE TABLE official_origins (
            day TEXT NOT NULL, scope TEXT NOT NULL, revision INTEGER NOT NULL,
            origin TEXT NOT NULL CHECK(origin IN ('myelectricaldata','conso_api')),
            PRIMARY KEY(day,scope,revision),
            FOREIGN KEY(day,scope,revision) REFERENCES revisions(day,scope,revision)
        ) WITHOUT ROWID""",
        """CREATE TABLE curve_days (
            day TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN ('myelectricaldata','conso_api','file')),
            revision INTEGER NOT NULL, digest TEXT NOT NULL, quality TEXT NOT NULL,
            kwh TEXT NOT NULL, exact_kwh TEXT NOT NULL, coverage INTEGER NOT NULL CHECK(coverage > 0),
            complete INTEGER NOT NULL CHECK(complete IN (0,1)), resolution_min INTEGER NOT NULL,
            resolution_max INTEGER NOT NULL, points INTEGER NOT NULL, received INTEGER NOT NULL,
            evidence TEXT NOT NULL, native_expiry_evidence TEXT NOT NULL DEFAULT '[]',
            half_evidence TEXT NOT NULL DEFAULT '[]',
            file_identity TEXT CHECK(file_identity IN ('file_prm_matches','user_attestation')),
            CHECK ((origin='file') = (file_identity IS NOT NULL)),
            PRIMARY KEY(day,origin,revision)
        ) WITHOUT ROWID""",
        """CREATE TABLE curve_detail (
            day TEXT NOT NULL, origin TEXT NOT NULL, revision INTEGER NOT NULL,
            payload TEXT NOT NULL, compacted INTEGER NOT NULL CHECK(compacted IN (0,1)),
            PRIMARY KEY(day,origin,revision),
            FOREIGN KEY(day,origin,revision) REFERENCES curve_days(day,origin,revision)
        ) WITHOUT ROWID""",
        """CREATE TABLE file_days (
            day TEXT PRIMARY KEY, kwh TEXT NOT NULL, received INTEGER NOT NULL,
            identity TEXT NOT NULL CHECK(identity IN ('file_prm_matches','user_attestation'))
        ) WITHOUT ROWID""",
        """CREATE TABLE index_readings (
            at INTEGER NOT NULL, kind TEXT NOT NULL, calendar TEXT NOT NULL, dial TEXT NOT NULL,
            kwh TEXT NOT NULL, stage TEXT NOT NULL, context TEXT NOT NULL, reading TEXT NOT NULL,
            quality INTEGER NOT NULL,
            PRIMARY KEY(at,kind,calendar,dial,stage,context,reading,kwh,quality)
        ) WITHOUT ROWID""",
)

TABLES = frozenset(sql.split()[2] for sql in CREATE_SCHEMA if sql.startswith("CREATE TABLE "))

CURVE_COLUMNS = frozenset({
    "day", "origin", "revision", "digest", "quality", "kwh", "exact_kwh", "coverage", "complete",
    "resolution_min", "resolution_max", "points", "received", "evidence", "native_expiry_evidence",
    "half_evidence", "file_identity",
})
