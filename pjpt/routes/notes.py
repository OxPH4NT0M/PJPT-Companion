"""Notes library: import, search, read, and link notes to checklist items."""
from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from pjpt.config import save_prefs
from pjpt.engagement import Engagement
from pjpt.notes import NotesError, auto_link, import_notes, notes_root, safe_path, search, section_text
from pjpt.routes import require
from pjpt.state import get_eng

router = APIRouter(prefix="/api")

IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}


class ImportIn(BaseModel):
    notes_dir: str | None = None


class LinkIn(BaseModel):
    section_id: int | None = None
    auto: bool = False


@router.get("/notes")
def list_notes(eng: Engagement = Depends(get_eng)) -> dict:
    root = notes_root(eng)
    notes = eng.db.all("SELECT id, path, title, folder, tags FROM note ORDER BY folder, path")
    return {
        "notes_dir": str(root) if root else "",
        "imported_at": eng.settings().get("notes_imported_at", ""),
        "found": bool(root and root.is_dir()),
        "search": "full-text" if eng.db.has_fts else "headings only",
        "notes": notes,
    }


@router.post("/notes/import")
def run_import(body: ImportIn, eng: Engagement = Depends(get_eng)) -> dict:
    folder = (body.notes_dir or "").strip()
    root = Path(folder).expanduser() if folder else notes_root(eng)
    if root is None:
        raise HTTPException(422, "Enter the folder that holds your notes first")
    try:
        summary = import_notes(eng, root)
    except NotesError as exc:
        raise HTTPException(422, str(exc)) from None
    save_prefs(notes_dir=summary["folder"])
    return summary


@router.get("/notes/search")
def search_notes(q: str = "", eng: Engagement = Depends(get_eng)) -> list[dict]:
    return search(eng, q)


@router.get("/notes/sections")
def all_sections(eng: Engagement = Depends(get_eng)) -> list[dict]:
    return eng.db.all(
        """SELECT s.id, s.heading, s.level, s.note_id, n.title AS note_title FROM note_section s
           JOIN note n ON n.id = s.note_id WHERE s.level BETWEEN 2 AND 3 ORDER BY n.folder, n.path, s.ord"""
    )


@router.get("/notes/{note_id}")
def read_note(note_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    note = require(eng, "note", note_id, "Note")
    assert note is not None
    root = notes_root(eng)
    path = safe_path(root, note["path"]) if root else None
    if path is None or not path.is_file():
        raise HTTPException(404, "The note file is missing. Check the notes folder in Settings and import again.")
    note["markdown"] = path.read_text("utf-8", errors="replace")
    note["sections"] = eng.db.all("SELECT id, level, heading, anchor, line_start FROM note_section WHERE note_id = ? ORDER BY ord", (note_id,))
    note["linked_items"] = eng.db.all(
        """SELECT i.id, i.title, i.section_id, i.status, p.ord AS phase_ord FROM checklist_item i JOIN phase p ON p.id = i.phase_id
           WHERE i.section_id IN (SELECT id FROM note_section WHERE note_id = ?)""",
        (note_id,),
    )
    return note


def _find_asset(root: Path, base: Path, src: str) -> Path | None:
    src = src.split("#")[0].split("?")[0].strip()
    if not src or "://" in src:
        return None
    direct = (base / src).resolve()
    if direct.is_relative_to(root) and direct.is_file():
        return direct
    # Obsidian ![[name.png]] embeds resolve by file name anywhere in the vault.
    name = Path(src).name
    for hit in root.rglob(name):
        if hit.is_file() and not any(part.startswith(".") for part in hit.relative_to(root).parts):
            return hit
    return None


@router.get("/notes/{note_id}/asset")
def note_asset(note_id: int, src: str, eng: Engagement = Depends(get_eng)) -> FileResponse:
    note = require(eng, "note", note_id, "Note")
    assert note is not None
    root = notes_root(eng)
    if root is None:
        raise HTTPException(404, "No notes folder")
    root = root.resolve()
    note_path = safe_path(root, note["path"])
    if note_path is None:
        raise HTTPException(404, "Note not found")
    asset = _find_asset(root, note_path.parent, src)
    if asset is None or asset.suffix.lower() not in IMAGE_TYPES:
        raise HTTPException(404, "Image not found")
    media = mimetypes.guess_type(asset.name)[0] or "application/octet-stream"
    response = FileResponse(asset, media_type=media)
    if asset.suffix.lower() == ".svg":
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    return response


@router.get("/sections/{section_id}")
def get_section(section_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    row = section_text(eng, section_id)
    if row is None:
        raise HTTPException(404, "Section not found")
    return row


@router.put("/items/{item_id}/note")
def link_item(item_id: int, body: LinkIn, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "checklist_item", item_id, "Checklist item")
    if body.auto:
        eng.db.update("checklist_item", item_id, {"section_manual": 0})

        auto_link(eng)
    else:
        require(eng, "note_section", body.section_id, "Note section")
        eng.db.update("checklist_item", item_id, {"section_id": body.section_id, "section_manual": 1})
    eng.changed("phases")
    return {"ok": True}


@router.put("/phases/{phase_id}/strategy")
def link_strategy(phase_id: int, body: LinkIn, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "phase", phase_id, "Phase")
    if body.auto:
        eng.db.update("phase", phase_id, {"strategy_manual": 0})

        auto_link(eng)
    else:
        require(eng, "note_section", body.section_id, "Note section")
        eng.db.update("phase", phase_id, {"strategy_section_id": body.section_id, "strategy_manual": 1})
    eng.changed("phases")
    return {"ok": True}
