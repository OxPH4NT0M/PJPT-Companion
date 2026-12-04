"""Engagements: one folder per engagement holding the database and evidence."""
from __future__ import annotations

import json
import sqlite3
from importlib import resources
from pathlib import Path
from typing import Any

from pjpt.crypto import Vault, WrongPassphrase
from pjpt.db import Database
from pjpt.hub import Hub
from pjpt.scope import Scope, Verdict, clean_entries
from pjpt.util import add_hours, loads, now_iso, parse_iso, slugify

DB_NAME = "engagement.db"

DEFAULT_SETTINGS: dict[str, Any] = {
    "exam_hours": 48,
    "report_hours": 48,
    "iface": "tun0",
    "own_ips": [],
    "wordlist": "/usr/share/wordlists/rockyou.txt",
    "domain": "",
    "break_every_min": 90,
    "sleep_at": "23:30",
    "notes_dir": "",
    "notes_imported_at": "",
}

RECHECK_PHASES = (1, 3)


def load_seed(name: str) -> dict:
    return json.loads(resources.files("pjpt").joinpath(f"data/{name}").read_text("utf-8"))


class Engagement:
    def __init__(self, folder: Path, db: Database, vault: Vault, hub: Hub):
        self.folder = folder
        self.db = db
        self.vault = vault
        self.hub = hub
        self.evidence_dir = folder / "evidence"
        self.runs_dir = folder / "runs"
        self.exports_dir = folder / "exports"
        for d in (self.evidence_dir, self.runs_dir, self.exports_dir):
            d.mkdir(exist_ok=True)

    # --- paths ---------------------------------------------------------
    def rel(self, path: Path) -> str:
        return str(path.relative_to(self.folder))

    def abs(self, rel: str) -> Path:
        path = (self.folder / rel).resolve()
        if not path.is_relative_to(self.folder.resolve()):
            raise ValueError("Path escapes the engagement folder")
        return path

    # --- engagement row --------------------------------------------------
    def row(self) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM engagement WHERE id = 1")
        assert r is not None
        r.pop("kdf_salt", None)
        r.pop("key_check", None)
        for key in ("scope", "exclusions", "checkpoints"):
            r[key] = loads(r[key], [])
        r["settings"] = {**DEFAULT_SETTINGS, **loads(r["settings"], {})}
        r["practice"] = bool(r["practice"])
        r["exam_end"] = r["end_time"] or add_hours(r["start_time"], float(r["settings"]["exam_hours"]))
        r["report_deadline"] = add_hours(r["exam_end"], float(r["settings"]["report_hours"]))
        r["folder"] = str(self.folder)
        return r

    def settings(self) -> dict[str, Any]:
        return self.row()["settings"]

    def scope(self) -> Scope:
        r = self.row()
        return Scope(r["scope"], r["exclusions"], r["settings"].get("own_ips") or [])

    def resolve_hostname(self, name: str) -> str | None:
        row = self.db.one("SELECT ip FROM host WHERE lower(hostname) = lower(?)", (name.strip(),))
        return row["ip"] if row else None

    def check_target(self, target: str) -> list[Verdict]:
        return self.scope().check_target(target, self.resolve_hostname)

    def context(self) -> dict[str, int | None]:
        r = self.db.one("SELECT current_host_id, current_phase_id, current_item_id FROM engagement WHERE id = 1")
        assert r is not None
        return {"host_id": r["current_host_id"], "phase_id": r["current_phase_id"], "item_id": r["current_item_id"]}

    # --- events ----------------------------------------------------------
    def log(
        self,
        type_: str,
        summary: str,
        *,
        ref_table: str | None = None,
        ref_id: int | None = None,
        host_id: int | None = None,
        phase_id: int | None = None,
        item_id: int | None = None,
    ) -> dict[str, Any]:
        event = {
            "time": now_iso(),
            "type": type_,
            "summary": summary[:500],
            "ref_table": ref_table,
            "ref_id": ref_id,
            "host_id": host_id,
            "phase_id": phase_id,
            "item_id": item_id,
        }
        event["id"] = self.db.insert("timeline_event", event)
        self.hub.publish({"type": "timeline", "event": event})
        return event

    def changed(self, *what: str) -> None:
        self.hub.publish({"type": "changed", "what": list(what)})

    def flag_recheck(self, reason: str) -> None:
        """New access usually opens up more to enumerate, so phases 1 and 3 go back to re-check."""
        ids = [p["id"] for p in self.db.all(
            f"SELECT id FROM phase WHERE ord IN ({','.join('?' * len(RECHECK_PHASES))})", RECHECK_PHASES
        )]
        if not ids:
            return
        self.db.run(
            f"UPDATE checklist_item SET recheck = 1 WHERE phase_id IN ({','.join('?' * len(ids))})"
            " AND status != 'not_applicable'",
            ids,
        )
        self.log("recheck", f"New access ({reason}): phases 1 and 3 flagged for re-check")
        self.changed("phases")

    def close(self) -> None:
        self.db.close()


def seed(db: Database) -> None:
    methodology = load_seed("methodology.json")
    profiles = load_seed("profiles.json")
    with db.tx():
        for phase in methodology["phases"]:
            phase_id = db.insert("phase", {
                "ord": phase["ord"],
                "name": phase["name"],
                "sections": phase.get("sections", ""),
                "screen": phase.get("screen", ""),
                "strategy_note": phase.get("strategy_note"),
            })
            for i, item in enumerate(phase["items"]):
                db.insert("checklist_item", {
                    "phase_id": phase_id,
                    "ord": i,
                    "title": item["title"],
                    "section": item.get("section", ""),
                    "lesson": item.get("lesson", item["title"]),
                    "mitigation": item.get("mitigation", ""),
                })
        for prof in profiles["profiles"]:
            db.insert("tool_profile", {
                "name": prof["name"],
                "command_template": prof["command_template"],
                "parser": prof.get("parser", "none"),
                "default_args": json.dumps(prof.get("default_args", {})),
                "description": prof.get("description", ""),
            })


def list_engagements(root: Path) -> list[dict[str, Any]]:
    found = []
    if not root.is_dir():
        return found
    for child in root.iterdir():
        db_file = child / DB_NAME
        if not db_file.is_file():
            continue
        try:
            conn = sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                row = conn.execute("SELECT name, start_time, practice FROM engagement WHERE id = 1").fetchone()
            finally:
                conn.close()
        except sqlite3.Error:
            continue
        if row:
            found.append({"folder": str(child), "name": row[0], "start_time": row[1], "practice": bool(row[2])})
    found.sort(key=lambda e: e["start_time"], reverse=True)
    return found


def create_engagement(
    root: Path,
    *,
    name: str,
    start_time: str,
    scope: list[str],
    exclusions: list[str],
    passphrase: str,
    practice: bool,
    hub: Hub,
) -> Engagement:
    name = name.strip()
    if not name:
        raise ValueError("Give the engagement a name")
    start = parse_iso(start_time).isoformat(timespec="seconds")
    scope = clean_entries(scope)
    exclusions = clean_entries(exclusions)
    vault, salt, check = Vault.create(passphrase)

    root.mkdir(parents=True, exist_ok=True)
    base = slugify(name)
    folder = root / base
    n = 2
    while folder.exists():
        folder = root / f"{base}-{n}"
        n += 1
    folder.mkdir(mode=0o700)

    db = Database(folder / DB_NAME)
    db.init_schema()
    seed(db)
    first_phase = db.scalar("SELECT id FROM phase ORDER BY ord LIMIT 1")
    db.insert("engagement", {
        "id": 1,
        "name": name,
        "start_time": start,
        "scope": json.dumps(scope),
        "exclusions": json.dumps(exclusions),
        "practice": int(practice),
        "kdf_salt": salt,
        "key_check": check,
        "current_phase_id": first_phase,
        "created_at": now_iso(),
    })
    eng = Engagement(folder, db, vault, hub)
    eng.log("engagement", f"Engagement '{name}' created" + (" (practice)" if practice else ""))
    return eng


def open_engagement(folder: Path, passphrase: str, hub: Hub) -> Engagement:
    db_file = folder / DB_NAME
    if not db_file.is_file():
        raise FileNotFoundError(f"No engagement database in {folder}")
    db = Database(db_file)
    try:
        row = db.one("SELECT kdf_salt, key_check FROM engagement WHERE id = 1")
        if row is None:
            raise FileNotFoundError(f"{db_file} has no engagement record")
        vault = Vault.unlock(passphrase, row["kdf_salt"], row["key_check"])
    except (WrongPassphrase, FileNotFoundError):
        db.close()
        raise
    db.init_schema()
    db.run(
        "UPDATE tool_run SET status = 'interrupted', end_time = COALESCE(end_time, ?) WHERE status = 'running'",
        (now_iso(),),
    )
    return Engagement(folder, db, vault, hub)
