"""SQLite tariff journal and idempotent catalogue commands."""

CATALOG_DDL = (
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
        """CREATE TABLE tempo_revisions (
            day TEXT NOT NULL, revision INTEGER NOT NULL, color TEXT, origin TEXT NOT NULL,
            PRIMARY KEY(day,revision)
        ) WITHOUT ROWID""",
        """CREATE TABLE finance_commands (id TEXT PRIMARY KEY) WITHOUT ROWID""",
)
