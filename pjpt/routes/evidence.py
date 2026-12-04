"""Evidence capture, the timeline and the evidence export."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from pjpt.db import EVIDENCE_KINDS
from pjpt.engagement import Engagement
from pjpt.evidence import MAX_UPLOAD, save_file, save_text, sniff_image
from pjpt.export import export_evidence
from pjpt.routes import require
from pjpt.state import get_eng

router = APIRouter(prefix="/api")


class TextIn(BaseModel):
    text: str
    caption: str = ""
    host_id: int | None = None
    phase_id: int | None = None
    item_id: int | None = None
    use_context: bool = True
    source: str = ""


class EvidencePatch(BaseModel):
    caption: str | None = None
    host_id: int | None = None
    phase_id: int | None = None
    item_id: int | None = None


class ExportIn(BaseModel):
    include_secrets: bool = False


def _filters(host_id: int | None, phase_id: int | None, item_id: int | None) -> tuple[list[str], list[Any]]:
    where, args = [], []
    for col, val in (("host_id", host_id), ("phase_id", phase_id), ("item_id", item_id)):
        if val is not None:
            where.append(f"{col} = ?")
            args.append(val)
    return where, args


@router.get("/evidence")
def list_evidence(
    host_id: int | None = None,
    phase_id: int | None = None,
    item_id: int | None = None,
    kind: str | None = None,
    limit: int = 500,
    eng: Engagement = Depends(get_eng),
) -> list[dict]:
    where, args = _filters(host_id, phase_id, item_id)
    if kind:
        where.append("kind = ?")
        args.append(kind)
    sql = "SELECT * FROM evidence" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY time DESC, id DESC LIMIT ?"
    return eng.db.all(sql, (*args, max(1, min(limit, 5000))))


def _check_tags(eng: Engagement, host_id: int | None, phase_id: int | None, item_id: int | None) -> None:
    require(eng, "host", host_id, "Host")
    require(eng, "phase", phase_id, "Phase")
    require(eng, "checklist_item", item_id, "Checklist item")


@router.post("/evidence/text")
def add_text(body: TextIn, eng: Engagement = Depends(get_eng)) -> dict:
    if not body.text.strip():
        raise HTTPException(422, "Nothing to save: the text is empty")
    _check_tags(eng, body.host_id, body.phase_id, body.item_id)
    return save_text(
        eng, body.text, caption=body.caption, host_id=body.host_id, phase_id=body.phase_id,
        item_id=body.item_id, use_context=body.use_context, source=body.source,
    )


@router.post("/evidence/raw")
async def add_raw(
    request: Request,
    kind: str = "screenshot",
    ext: str = "",
    caption: str = "",
    host_id: int | None = None,
    phase_id: int | None = None,
    item_id: int | None = None,
    use_context: bool = True,
    source: str = "",
    eng: Engagement = Depends(get_eng),
) -> dict:
    if kind not in ("screenshot", "file"):
        raise HTTPException(422, "kind must be screenshot or file")
    data = await request.body()
    if not data:
        raise HTTPException(422, "The upload is empty")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Uploads are limited to 25 MB")
    if kind == "screenshot":
        detected = sniff_image(data)
        if detected is None:
            raise HTTPException(422, "That doesn't look like a PNG, JPEG, GIF or WebP image")
        ext = detected
    _check_tags(eng, host_id, phase_id, item_id)
    return save_file(
        eng, data, kind=kind, ext=ext or "bin", caption=caption, host_id=host_id, phase_id=phase_id,
        item_id=item_id, use_context=use_context, source=source,
    )


@router.patch("/evidence/{evidence_id}")
def update_evidence(evidence_id: int, body: EvidencePatch, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "evidence", evidence_id, "Evidence")
    changes = body.model_dump(exclude_unset=True)
    _check_tags(eng, changes.get("host_id"), changes.get("phase_id"), changes.get("item_id"))
    eng.db.update("evidence", evidence_id, changes)
    eng.changed("evidence")
    return eng.db.one("SELECT * FROM evidence WHERE id = ?", (evidence_id,)) or {}


@router.delete("/evidence/{evidence_id}")
def delete_evidence(evidence_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    ev = require(eng, "evidence", evidence_id, "Evidence")
    assert ev is not None
    eng.db.run("DELETE FROM evidence WHERE id = ?", (evidence_id,))
    # Tool output stays with its run; captured files are removed with their record.
    if ev["file"] and ev["kind"] in ("screenshot", "file"):
        try:
            eng.abs(ev["file"]).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
    eng.changed("evidence")
    return {"ok": True}


@router.get("/evidence/{evidence_id}/file")
def evidence_file(evidence_id: int, eng: Engagement = Depends(get_eng)) -> FileResponse:
    ev = require(eng, "evidence", evidence_id, "Evidence")
    assert ev is not None
    if not ev["file"]:
        raise HTTPException(404, "This evidence has no file")
    try:
        path = eng.abs(ev["file"])
    except ValueError:
        raise HTTPException(404, "File not found") from None
    if not path.is_file():
        raise HTTPException(404, "File not found")
    media = "text/plain; charset=utf-8" if ev["kind"] == "tool_output" else None
    return FileResponse(path, media_type=media)


@router.get("/timeline")
def timeline(
    host_id: int | None = None,
    phase_id: int | None = None,
    type: str | None = None,
    before_id: int | None = None,
    limit: int = 300,
    eng: Engagement = Depends(get_eng),
) -> list[dict]:
    where, args = _filters(host_id, phase_id, None)
    if type:
        where.append("type = ?")
        args.append(type)
    if before_id:
        where.append("id < ?")
        args.append(before_id)
    sql = "SELECT * FROM timeline_event" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    return eng.db.all(sql, (*args, max(1, min(limit, 5000))))


@router.post("/export")
def export(body: ExportIn, eng: Engagement = Depends(get_eng)) -> dict:
    out = export_evidence(eng, include_secrets=body.include_secrets)
    eng.log("export", f"Evidence exported to {out}" + (" (with secrets)" if body.include_secrets else ""))
    return {"path": str(out), "files": sum(1 for p in out.rglob("*") if p.is_file())}


__all__ = ["router", "EVIDENCE_KINDS"]
