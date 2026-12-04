"""Engagement lifecycle, clock settings, current context and the dashboard."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from pjpt.config import load_prefs, save_prefs
from pjpt.crypto import WrongPassphrase
from pjpt.engagement import DEFAULT_SETTINGS, Engagement, create_engagement, list_engagements, open_engagement
from pjpt.notes import NotesError, import_notes
from pjpt.routes import require
from pjpt.scope import clean_entries
from pjpt.state import AppState, get_eng, get_state
from pjpt.util import loads, now_iso, parse_iso

router = APIRouter(prefix="/api")


class CreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    start_time: str
    scope: list[str] = []
    exclusions: list[str] = []
    passphrase: str
    practice: bool = False


class OpenBody(BaseModel):
    folder: str
    passphrase: str


class EngagementPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    start_time: str | None = None
    scope: list[str] | None = None
    exclusions: list[str] | None = None
    settings: dict[str, Any] | None = None
    checkpoints: list[dict[str, Any]] | None = None


class ContextBody(BaseModel):
    host_id: int | None = None
    phase_id: int | None = None
    item_id: int | None = None


@router.get("/status")
def status(state: AppState = Depends(get_state)) -> dict:
    eng = state.engagement
    return {
        "open": eng is not None,
        "engagement": eng.row() if eng else None,
        "engagements": list_engagements(state.home),
        "home": str(state.home),
        "last_folder": load_prefs().get("last_folder"),
        "server_time": now_iso(),
    }


@router.post("/engagements")
def create(body: CreateBody, state: AppState = Depends(get_state)) -> dict:
    with state.lock:
        if state.engagement is not None:
            raise HTTPException(409, "Close the open engagement first")
        try:
            eng = create_engagement(
                state.home,
                name=body.name,
                start_time=body.start_time,
                scope=body.scope,
                exclusions=body.exclusions,
                passphrase=body.passphrase,
                practice=body.practice,
                hub=state.hub,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        state.engagement = eng
    save_prefs(last_folder=str(eng.folder))
    _refresh_notes(eng, load_prefs().get("notes_dir"))
    return {"engagement": eng.row()}


def _refresh_notes(eng: Engagement, folder: str | None) -> None:
    """Re-index the notes folder so search and links match the files on disk."""
    if not folder or not Path(folder).expanduser().is_dir():
        return
    try:
        import_notes(eng, Path(folder))
    except NotesError:
        pass


@router.post("/engagements/open")
def open_(body: OpenBody, state: AppState = Depends(get_state)) -> dict:
    folder = Path(body.folder).expanduser().resolve()
    with state.lock:
        if state.engagement is not None:
            if state.engagement.folder.resolve() == folder:
                return {"engagement": state.engagement.row()}
            raise HTTPException(409, "Close the open engagement first")
        try:
            eng = open_engagement(folder, body.passphrase, state.hub)
        except WrongPassphrase:
            raise HTTPException(403, "Wrong passphrase") from None
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from None
        state.engagement = eng
    save_prefs(last_folder=str(folder))
    eng.log("engagement", "Engagement opened")
    _refresh_notes(eng, eng.settings().get("notes_dir"))
    return {"engagement": eng.row()}


@router.post("/engagements/close")
def close(state: AppState = Depends(get_state)) -> dict:
    with state.lock:
        if state.runner.procs:
            raise HTTPException(409, "Stop the running tools before closing the engagement")
        if state.engagement is not None:
            state.engagement.close()
            state.engagement = None
    return {"ok": True}


@router.get("/engagement")
def engagement(eng: Engagement = Depends(get_eng)) -> dict:
    return eng.row()


def _clean_settings(changes: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in changes.items():
        if key not in DEFAULT_SETTINGS:
            raise HTTPException(422, f"Unknown setting: {key}")
        if key in ("exam_hours", "report_hours"):
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise HTTPException(422, f"{key} must be a number") from None
            if not 1 <= value <= 240:
                raise HTTPException(422, f"{key} must be between 1 and 240")
        elif key == "break_every_min":
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise HTTPException(422, "break_every_min must be a whole number") from None
            if not 0 <= value <= 600:
                raise HTTPException(422, "break_every_min must be between 0 and 600")
        elif key == "own_ips":
            if isinstance(value, str):
                value = [v for v in re.split(r"[\s,]+", value) if v]
            if not isinstance(value, list):
                raise HTTPException(422, "own_ips must be a list")
            value = [str(v).strip() for v in value if str(v).strip()]
        elif key == "sleep_at":
            value = str(value or "").strip()
            if value and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
                raise HTTPException(422, "sleep_at must look like 23:30")
        else:
            value = str(value or "").strip()
        out[key] = value
    return out


def _clean_checkpoints(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for i, cp in enumerate(items):
        label = str(cp.get("label", "")).strip()
        if not label:
            raise HTTPException(422, "Every checkpoint needs a label")
        try:
            hour = float(cp.get("hour"))
        except (TypeError, ValueError):
            raise HTTPException(422, f"Checkpoint '{label}' needs an hour offset") from None
        cleaned.append({
            "id": str(cp.get("id") or f"cp{i}-{int(hour * 60)}"),
            "label": label[:120],
            "hour": hour,
            "done": bool(cp.get("done", False)),
        })
    cleaned.sort(key=lambda c: c["hour"])
    return cleaned


@router.patch("/engagement")
def update_engagement(body: EngagementPatch, eng: Engagement = Depends(get_eng)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    values: dict[str, Any] = {}
    notes = []
    if "name" in changes and changes["name"]:
        values["name"] = changes["name"].strip()
    if changes.get("start_time"):
        try:
            values["start_time"] = parse_iso(changes["start_time"]).isoformat(timespec="seconds")
        except ValueError:
            raise HTTPException(422, "start_time must be an ISO date and time") from None
        notes.append("start time changed")
    for key in ("scope", "exclusions"):
        if changes.get(key) is not None:
            try:
                values[key] = json.dumps(clean_entries(changes[key]))
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            notes.append(f"{key} updated")
    if changes.get("settings") is not None:
        current = loads(eng.db.scalar("SELECT settings FROM engagement WHERE id = 1"), {})
        current.update(_clean_settings(changes["settings"]))
        values["settings"] = json.dumps(current)
    if changes.get("checkpoints") is not None:
        values["checkpoints"] = json.dumps(_clean_checkpoints(changes["checkpoints"]))
    eng.db.update("engagement", 1, values)
    if notes:
        eng.log("engagement", "Engagement " + ", ".join(notes))
    eng.changed("engagement")
    return eng.row()


@router.put("/context")
def set_context(body: ContextBody, eng: Engagement = Depends(get_eng)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    values: dict[str, Any] = {}
    if "host_id" in changes:
        require(eng, "host", changes["host_id"], "Host")
        values["current_host_id"] = changes["host_id"]
    if "phase_id" in changes:
        require(eng, "phase", changes["phase_id"], "Phase")
        values["current_phase_id"] = changes["phase_id"]
    if "item_id" in changes:
        item = require(eng, "checklist_item", changes["item_id"], "Checklist item")
        values["current_item_id"] = changes["item_id"]
        if item and "phase_id" not in changes:
            values["current_phase_id"] = item["phase_id"]
    if "phase_id" in changes and "item_id" not in changes:
        current_item = eng.context()["item_id"]
        if current_item:
            item = eng.db.one("SELECT phase_id FROM checklist_item WHERE id = ?", (current_item,))
            if item and item["phase_id"] != changes["phase_id"]:
                values["current_item_id"] = None
    before = eng.context()["phase_id"]
    eng.db.update("engagement", 1, values)
    new_phase = values.get("current_phase_id")
    if new_phase and new_phase != before:
        # Phase switches drive the time-per-phase numbers in the review.
        phase = eng.db.one("SELECT ord, name FROM phase WHERE id = ?", (new_phase,))
        if phase:
            eng.log("phase", f"Now working on phase {phase['ord']} ({phase['name']})", ref_table="phase", ref_id=new_phase, phase_id=new_phase)
    eng.changed("context")
    return eng.context()


@router.get("/dashboard")
def dashboard(eng: Engagement = Depends(get_eng)) -> dict:
    db = eng.db
    phases = db.all("SELECT * FROM phase ORDER BY ord")
    counts = db.all(
        "SELECT phase_id, status, COUNT(*) AS n, SUM(recheck) AS recheck FROM checklist_item GROUP BY phase_id, status"
    )
    for phase in phases:
        rows = [c for c in counts if c["phase_id"] == phase["id"]]
        phase["counts"] = {r["status"]: r["n"] for r in rows}
        phase["total"] = sum(r["n"] for r in rows)
        phase["recheck"] = sum(r["recheck"] or 0 for r in rows)
    host_counts = {r["status"]: r["n"] for r in db.all("SELECT status, COUNT(*) AS n FROM host GROUP BY status")}
    dcs = db.all("SELECT id, ip, hostname, status FROM host WHERE role = 'dc' ORDER BY ip")
    return {
        "phases": phases,
        "hosts": host_counts,
        "host_total": sum(host_counts.values()),
        "dcs": dcs,
        "pass_condition": any(dc["status"] == "fully_compromised" for dc in dcs),
        "accounts": db.scalar("SELECT COUNT(*) FROM account"),
        "access_records": db.scalar("SELECT COUNT(*) FROM access_record"),
        "evidence": db.scalar("SELECT COUNT(*) FROM evidence"),
        "runs": db.scalar("SELECT COUNT(*) FROM tool_run"),
        "running": db.scalar("SELECT COUNT(*) FROM tool_run WHERE status = 'running'"),
        "events": db.all("SELECT * FROM timeline_event ORDER BY id DESC LIMIT 12"),
    }


@router.get("/hotkeys")
def hotkeys() -> dict:
    """Commands for binding the global capture hotkeys in the desktop environment."""
    from pjpt.cli import capture_command, xfce_bindings

    return {"screenshot": capture_command(), "clipboard": capture_command(clipboard=True), "xfce": xfce_bindings()}
