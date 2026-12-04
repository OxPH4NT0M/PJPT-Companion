"""Methodology board: phases, checklist items and their statuses."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from pjpt.db import ITEM_STATUSES
from pjpt.engagement import Engagement
from pjpt.notes import section_text
from pjpt.routes import require
from pjpt.state import get_eng
from pjpt.util import now_iso

router = APIRouter(prefix="/api")

STATUS_LABELS = {
    "not_tried": "Not tried",
    "tried_no_result": "Tried, no result",
    "worked": "Worked",
    "not_applicable": "Not applicable",
}


class ItemPatch(BaseModel):
    status: str | None = None
    note: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    section: str | None = None
    lesson: str | None = None
    mitigation: str | None = None
    recheck: bool | None = None


class ItemCreate(BaseModel):
    phase_id: int
    title: str = Field(min_length=1, max_length=200)
    section: str = ""
    lesson: str = ""
    mitigation: str = ""


@router.get("/phases")
def phases(eng: Engagement = Depends(get_eng)) -> list[dict]:
    db = eng.db
    phase_rows = db.all(
        """SELECT p.*, s.heading AS strategy_heading, n.title AS strategy_note_title FROM phase p
           LEFT JOIN note_section s ON s.id = p.strategy_section_id LEFT JOIN note n ON n.id = s.note_id
           ORDER BY p.ord"""
    )
    items = db.all(
        """SELECT i.*, (SELECT COUNT(*) FROM evidence e WHERE e.item_id = i.id) AS evidence_count,
             s.heading AS section_heading, s.note_id AS section_note_id
           FROM checklist_item i LEFT JOIN note_section s ON s.id = i.section_id ORDER BY i.ord, i.id"""
    )
    for phase in phase_rows:
        phase["items"] = [i for i in items if i["phase_id"] == phase["id"]]
        phase["recheck"] = sum(1 for i in phase["items"] if i["recheck"])
        phase["done"] = sum(1 for i in phase["items"] if i["status"] != "not_tried")
    return phase_rows


@router.get("/items/{item_id}")
def item_detail(item_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    item = require(eng, "checklist_item", item_id, "Checklist item")
    assert item is not None
    item["phase"] = eng.db.one("SELECT * FROM phase WHERE id = ?", (item["phase_id"],))
    item["note_section"] = section_text(eng, item["section_id"]) if item["section_id"] else None
    strategy = item["phase"]["strategy_section_id"] if item["phase"] else None
    item["strategy_section"] = eng.db.one(
        "SELECT s.id, s.heading, s.note_id, n.title AS note_title FROM note_section s JOIN note n ON n.id = s.note_id WHERE s.id = ?",
        (strategy,),
    ) if strategy else None
    item["evidence"] = eng.db.all("SELECT * FROM evidence WHERE item_id = ? ORDER BY time DESC", (item_id,))
    item["runs"] = eng.db.all(
        "SELECT id, profile_name, command, target, status, exit_code, start_time FROM tool_run"
        " WHERE item_id = ? ORDER BY id DESC",
        (item_id,),
    )
    item["access"] = eng.db.all(
        """SELECT a.*, h.ip, h.hostname, acc.username, acc.domain FROM access_record a
           JOIN host h ON h.id = a.host_id LEFT JOIN account acc ON acc.id = a.account_id
           WHERE a.item_id = ? ORDER BY a.time DESC""",
        (item_id,),
    )
    return item


@router.patch("/items/{item_id}")
def update_item(item_id: int, body: ItemPatch, eng: Engagement = Depends(get_eng)) -> dict:
    item = require(eng, "checklist_item", item_id, "Checklist item")
    assert item is not None
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, exclude_none=True)
    if "status" in changes:
        if changes["status"] not in ITEM_STATUSES:
            raise HTTPException(422, f"Status must be one of {', '.join(ITEM_STATUSES)}")
        if "recheck" not in changes and changes["status"] != item["status"]:
            changes["recheck"] = False
    if "recheck" in changes:
        changes["recheck"] = int(changes["recheck"])
    if not changes:
        return item
    changes["updated_at"] = now_iso()
    eng.db.update("checklist_item", item_id, changes)
    if "status" in changes and changes["status"] != item["status"]:
        eng.log(
            "status",
            f"{item['title']}: {STATUS_LABELS[item['status']]} → {STATUS_LABELS[changes['status']]}",
            ref_table="checklist_item",
            ref_id=item_id,
            phase_id=item["phase_id"],
            item_id=item_id,
            host_id=eng.context()["host_id"],
        )
    eng.changed("phases")
    return eng.db.one("SELECT * FROM checklist_item WHERE id = ?", (item_id,)) or {}


@router.post("/items")
def create_item(body: ItemCreate, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "phase", body.phase_id, "Phase")
    order = eng.db.scalar("SELECT COALESCE(MAX(ord), -1) + 1 FROM checklist_item WHERE phase_id = ?", (body.phase_id,))
    item_id = eng.db.insert("checklist_item", {
        "phase_id": body.phase_id,
        "ord": order,
        "title": body.title.strip(),
        "section": body.section.strip(),
        "lesson": body.lesson.strip() or body.title.strip(),
        "mitigation": body.mitigation.strip(),
        "updated_at": now_iso(),
    })
    eng.changed("phases")
    return eng.db.one("SELECT * FROM checklist_item WHERE id = ?", (item_id,)) or {}


@router.delete("/items/{item_id}")
def delete_item(item_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "checklist_item", item_id, "Checklist item")
    eng.db.run("UPDATE engagement SET current_item_id = NULL WHERE current_item_id = ?", (item_id,))
    eng.db.run("DELETE FROM checklist_item WHERE id = ?", (item_id,))
    eng.changed("phases", "context")
    return {"ok": True}


@router.post("/phases/{phase_id}/rechecked")
def mark_rechecked(phase_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    phase = require(eng, "phase", phase_id, "Phase")
    assert phase is not None
    eng.db.run("UPDATE checklist_item SET recheck = 0 WHERE phase_id = ?", (phase_id,))
    eng.log("recheck", f"Phase {phase['ord']} ({phase['name']}) re-checked", phase_id=phase_id)
    eng.changed("phases")
    return {"ok": True}
