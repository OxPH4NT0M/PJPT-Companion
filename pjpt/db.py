"""SQLite storage: one database file per engagement."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 2

ITEM_STATUSES = ("not_tried", "tried_no_result", "worked", "not_applicable")
HOST_STATUSES = ("unexplored", "enumerated", "access_gained", "fully_compromised")
HOST_ROLES = ("", "dc", "server", "workstation", "other")
ACCOUNT_TYPES = ("password", "ntlm_hash", "net_ntlm_hash", "kerberos_ticket", "other")
ACCESS_LEVELS = ("user", "local_admin", "domain_admin", "system", "other")
EVIDENCE_KINDS = ("screenshot", "text", "tool_output", "file")
RUN_STATUSES = ("running", "finished", "failed", "stopped", "interrupted")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS engagement (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT,
    scope TEXT NOT NULL DEFAULT '[]',
    exclusions TEXT NOT NULL DEFAULT '[]',
    practice INTEGER NOT NULL DEFAULT 0,
    checkpoints TEXT NOT NULL DEFAULT '[]',
    settings TEXT NOT NULL DEFAULT '{{}}',
    kdf_salt BLOB NOT NULL,
    key_check TEXT NOT NULL,
    current_host_id INTEGER,
    current_phase_id INTEGER,
    current_item_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS phase (
    id INTEGER PRIMARY KEY,
    ord INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL,
    sections TEXT NOT NULL DEFAULT '',
    screen TEXT NOT NULL DEFAULT '',
    strategy_note TEXT
);

CREATE TABLE IF NOT EXISTS note (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT '',
    lesson TEXT,
    tags TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS checklist_item (
    id INTEGER PRIMARY KEY,
    phase_id INTEGER NOT NULL REFERENCES phase(id) ON DELETE CASCADE,
    ord INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    section TEXT NOT NULL DEFAULT '',
    lesson TEXT NOT NULL DEFAULT '',
    mitigation TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'not_tried' CHECK (status IN ({_in(ITEM_STATUSES)})),
    recheck INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    note_id INTEGER REFERENCES note(id) ON DELETE SET NULL,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS host (
    id INTEGER PRIMARY KEY,
    ip TEXT NOT NULL UNIQUE,
    hostname TEXT NOT NULL DEFAULT '',
    os TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '' CHECK (role IN ({_in(HOST_ROLES)})),
    status TEXT NOT NULL DEFAULT 'unexplored' CHECK (status IN ({_in(HOST_STATUSES)})),
    notes TEXT NOT NULL DEFAULT '',
    scope_status TEXT NOT NULL DEFAULT 'in',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS service (
    id INTEGER PRIMARY KEY,
    host_id INTEGER NOT NULL REFERENCES host(id) ON DELETE CASCADE,
    port INTEGER NOT NULL,
    protocol TEXT NOT NULL DEFAULT 'tcp',
    name TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    UNIQUE (host_id, port, protocol)
);

CREATE TABLE IF NOT EXISTS account (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL,
    domain TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL DEFAULT 'password' CHECK (type IN ({_in(ACCOUNT_TYPES)})),
    secret_enc TEXT,
    where_found TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS access_record (
    id INTEGER PRIMARY KEY,
    account_id INTEGER REFERENCES account(id) ON DELETE SET NULL,
    host_id INTEGER NOT NULL REFERENCES host(id) ON DELETE CASCADE,
    item_id INTEGER REFERENCES checklist_item(id) ON DELETE SET NULL,
    level TEXT NOT NULL DEFAULT 'user' CHECK (level IN ({_in(ACCESS_LEVELS)})),
    method TEXT NOT NULL DEFAULT '',
    time TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS tool_profile (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    command_template TEXT NOT NULL,
    parser TEXT NOT NULL DEFAULT 'none',
    default_args TEXT NOT NULL DEFAULT '{{}}',
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS tool_run (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER REFERENCES tool_profile(id) ON DELETE SET NULL,
    profile_name TEXT NOT NULL DEFAULT '',
    command TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    host_id INTEGER REFERENCES host(id) ON DELETE SET NULL,
    phase_id INTEGER REFERENCES phase(id) ON DELETE SET NULL,
    item_id INTEGER REFERENCES checklist_item(id) ON DELETE SET NULL,
    run_dir TEXT NOT NULL DEFAULT '',
    output_file TEXT NOT NULL DEFAULT '',
    start_time TEXT NOT NULL,
    end_time TEXT,
    exit_code INTEGER,
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ({_in(RUN_STATUSES)})),
    parse_summary TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ({_in(EVIDENCE_KINDS)})),
    file TEXT,
    text TEXT,
    caption TEXT NOT NULL DEFAULT '',
    time TEXT NOT NULL,
    host_id INTEGER REFERENCES host(id) ON DELETE SET NULL,
    phase_id INTEGER REFERENCES phase(id) ON DELETE SET NULL,
    item_id INTEGER REFERENCES checklist_item(id) ON DELETE SET NULL,
    run_id INTEGER REFERENCES tool_run(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS timeline_event (
    id INTEGER PRIMARY KEY,
    time TEXT NOT NULL,
    type TEXT NOT NULL,
    summary TEXT NOT NULL,
    ref_table TEXT,
    ref_id INTEGER,
    host_id INTEGER REFERENCES host(id) ON DELETE SET NULL,
    phase_id INTEGER REFERENCES phase(id) ON DELETE SET NULL,
    item_id INTEGER REFERENCES checklist_item(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_item_phase ON checklist_item(phase_id, ord);
CREATE INDEX IF NOT EXISTS idx_service_host ON service(host_id);
CREATE INDEX IF NOT EXISTS idx_access_host ON access_record(host_id);
CREATE INDEX IF NOT EXISTS idx_evidence_time ON evidence(time);
CREATE INDEX IF NOT EXISTS idx_timeline_time ON timeline_event(time);
"""

ACCESS_CHECK_RESULTS = ("no_access", "skipped")

# Version 2: notes split into heading sections, links from checklist items and
# phases to sections, where an account was found, and tried-without-access pairs.
MIGRATION_2 = [
    """CREATE TABLE IF NOT EXISTS note_section (
        id INTEGER PRIMARY KEY,
        note_id INTEGER NOT NULL REFERENCES note(id) ON DELETE CASCADE,
        ord INTEGER NOT NULL,
        level INTEGER NOT NULL,
        heading TEXT NOT NULL,
        anchor TEXT NOT NULL,
        line_start INTEGER NOT NULL,
        line_end INTEGER NOT NULL,
        UNIQUE (note_id, anchor)
    )""",
    "ALTER TABLE note ADD COLUMN folder TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE note ADD COLUMN mtime REAL NOT NULL DEFAULT 0",
    "ALTER TABLE checklist_item ADD COLUMN section_id INTEGER REFERENCES note_section(id) ON DELETE SET NULL",
    "ALTER TABLE checklist_item ADD COLUMN section_manual INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE phase ADD COLUMN strategy_section_id INTEGER REFERENCES note_section(id) ON DELETE SET NULL",
    "ALTER TABLE phase ADD COLUMN strategy_manual INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE account ADD COLUMN found_host_id INTEGER REFERENCES host(id) ON DELETE SET NULL",
    f"""CREATE TABLE IF NOT EXISTS access_check (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES account(id) ON DELETE CASCADE,
        host_id INTEGER NOT NULL REFERENCES host(id) ON DELETE CASCADE,
        result TEXT NOT NULL CHECK (result IN ({_in(ACCESS_CHECK_RESULTS)})),
        time TEXT NOT NULL,
        UNIQUE (account_id, host_id)
    )""",
]

FTS_SCHEMA = "CREATE VIRTUAL TABLE IF NOT EXISTS note_fts USING fts5(heading, body, section_id UNINDEXED, tokenize='unicode61')"


class Database:
    """A thread-safe wrapper around one SQLite connection."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._depth = 0
        self.has_fts = False
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA busy_timeout = 5000")

    def init_schema(self) -> None:
        """Create tables for a new database, or bring an older one up to date."""
        with self._lock:
            version = self.conn.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                self.conn.executescript(SCHEMA)
                self.conn.execute("PRAGMA user_version = 1")
            if version < 2:
                with self.tx():
                    for statement in MIGRATION_2:
                        self.conn.execute(statement)
                    self.conn.execute("PRAGMA user_version = 2")
            try:
                self.conn.execute(FTS_SCHEMA)
                self.has_fts = True
            except sqlite3.OperationalError:
                # Python built without FTS5: search falls back to LIKE.
                self.has_fts = False

    def all(self, sql: str, args: tuple | list = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, tuple(args)).fetchall()]

    def one(self, sql: str, args: tuple | list = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(sql, tuple(args)).fetchone()
            return dict(row) if row else None

    def scalar(self, sql: str, args: tuple | list = ()) -> Any:
        with self._lock:
            row = self.conn.execute(sql, tuple(args)).fetchone()
            return row[0] if row else None

    def run(self, sql: str, args: tuple | list = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, tuple(args))

    def insert(self, table: str, values: dict[str, Any]) -> int:
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        cur = self.run(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values()))
        return int(cur.lastrowid)

    def update(self, table: str, row_id: int, values: dict[str, Any]) -> None:
        if not values:
            return
        sets = ", ".join(f"{k} = ?" for k in values)
        self.run(f"UPDATE {table} SET {sets} WHERE id = ?", (*values.values(), row_id))

    @contextmanager
    def tx(self) -> Iterator["Database"]:
        """Run a block in one transaction (nested calls join the outer one)."""
        with self._lock:
            outer = self._depth == 0
            if outer:
                self.conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self
            except BaseException:
                self._depth -= 1
                if outer:
                    self.conn.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outer:
                self.conn.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self.conn.close()
