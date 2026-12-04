"""Notes library: imports a Markdown/Obsidian folder, splits notes into heading
sections, indexes them for search and links them to checklist items.

Your notes stay where they are. The app stores only an index; the reader always
shows the current file from disk.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from pjpt.engagement import Engagement, load_seed
from pjpt.util import loads, now_iso

FENCE_RE = re.compile(r"^\s*(```|~~~)")
HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")
LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
WIKI_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
MATCH_THRESHOLD = 0.5
STRATEGY_THRESHOLD = 0.6
STOPWORDS = {
    "the", "a", "an", "and", "or", "with", "vs", "of", "to", "on", "for", "in", "via", "using", "by",
    "attack", "attacks", "ad", "domain", "enumerating", "enumeration", "my", "your",
}


class NotesError(Exception):
    pass


def clean_heading(text: str) -> str:
    text = LINK_RE.sub(r"\1", text)
    text = WIKI_RE.sub(lambda m: m.group(2) or m.group(1), text)
    text = re.sub(r"[*_`~]", "", text)
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] in "LNPZ" or ch in "-./&+")
    return re.sub(r"\s+", " ", text).strip()


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "section"


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", clean_heading(text).lower())
    return [w for w in words if w not in STOPWORDS]


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 4 and long_.startswith(short)


def similarity(a: str, b: str) -> float:
    """Dice-style overlap of meaningful words, treating 'scan' ~ 'scanning'."""
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 0.0
    hits_a = sum(1 for x in ta if any(_same(x, y) for y in tb))
    hits_b = sum(1 for y in tb if any(_same(x, y) for x in ta))
    return (hits_a + hits_b) / (len(ta) + len(tb))


def parse_sections(text: str) -> list[dict[str, Any]]:
    """Headings (levels 1-3) outside code blocks, each with the line range it covers."""
    lines = text.splitlines()
    heads = []
    in_fence = False
    for i, line in enumerate(lines):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = HEADING_RE.match(line)
        if m:
            heading = clean_heading(m.group(2))
            if heading:
                heads.append({"level": len(m.group(1)), "heading": heading, "line_start": i})
    used: dict[str, int] = {}
    for idx, h in enumerate(heads):
        end = len(lines)
        for nxt in heads[idx + 1:]:
            if nxt["level"] <= h["level"]:
                end = nxt["line_start"]
                break
        h["line_end"] = end
        base = slug(h["heading"])
        used[base] = used.get(base, 0) + 1
        h["anchor"] = base if used[base] == 1 else f"{base}-{used[base]}"
        h["ord"] = idx
    return heads


def front_matter_tags(text: str) -> list[str]:
    if not text.startswith("---\n"):
        return []
    end = text.find("\n---", 4)
    if end == -1:
        return []
    block = text[4:end]
    m = re.search(r"^tags:\s*\[(.*?)\]\s*$", block, re.M)
    if m:
        return [t.strip().strip("'\"#") for t in m.group(1).split(",") if t.strip()]
    m = re.search(r"^tags:\s*\n((?:\s*-\s*.+\n?)+)", block, re.M)
    if m:
        return [t.strip().lstrip("-").strip().strip("'\"#") for t in m.group(1).splitlines() if t.strip()]
    return []


def _note_files(root: Path) -> list[Path]:
    files = []
    for path in root.rglob("*.md"):
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        files.append(path)
    return sorted(files, key=lambda p: str(p.relative_to(root)).lower())


def notes_root(eng: Engagement) -> Path | None:
    value = (eng.settings().get("notes_dir") or "").strip()
    return Path(value).expanduser() if value else None


def import_notes(eng: Engagement, root: Path) -> dict[str, Any]:
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise NotesError(f"Notes folder not found: {root}")
    files = _note_files(root)
    if not files:
        raise NotesError(f"No Markdown (.md) files in {root}")
    db = eng.db
    seen_notes = []
    section_count = 0
    with db.tx():
        for path in files:
            rel = str(path.relative_to(root))
            text = path.read_text("utf-8", errors="replace")
            folder = str(Path(rel).parent) if str(Path(rel).parent) != "." else ""
            values = {"title": path.stem, "folder": folder, "tags": json.dumps(front_matter_tags(text)), "mtime": path.stat().st_mtime}
            row = db.one("SELECT id FROM note WHERE path = ?", (rel,))
            if row:
                note_id = row["id"]
                db.update("note", note_id, values)
            else:
                note_id = db.insert("note", {"path": rel, **values})
            seen_notes.append(note_id)

            sections = parse_sections(text)
            keep = []
            for s in sections:
                existing = db.one("SELECT id FROM note_section WHERE note_id = ? AND anchor = ?", (note_id, s["anchor"]))
                data = {k: s[k] for k in ("ord", "level", "heading", "line_start", "line_end")}
                if existing:
                    db.update("note_section", existing["id"], data)
                    keep.append(existing["id"])
                else:
                    keep.append(db.insert("note_section", {"note_id": note_id, "anchor": s["anchor"], **data}))
            marks = ",".join("?" * len(keep)) or "NULL"
            db.run(f"DELETE FROM note_section WHERE note_id = ? AND id NOT IN ({marks})", (note_id, *keep))
            section_count += len(sections)

        marks = ",".join("?" * len(seen_notes))
        db.run(f"DELETE FROM note WHERE id NOT IN ({marks})", seen_notes)
        _rebuild_index(eng, root)

    linked = auto_link(eng)
    settings = {"notes_dir": str(root), "notes_imported_at": now_iso()}
    current = loads(db.scalar("SELECT settings FROM engagement WHERE id = 1"), {})
    current.update(settings)
    db.update("engagement", 1, {"settings": json.dumps(current)})
    summary = {"notes": len(files), "sections": section_count, **linked, "folder": str(root)}
    eng.log("notes", f"Imported {len(files)} notes ({section_count} sections); linked {linked['items_linked']} checklist items")
    eng.changed("notes", "phases", "engagement")
    return summary


def _rebuild_index(eng: Engagement, root: Path) -> None:
    db = eng.db
    if not db.has_fts:
        return
    db.run("DELETE FROM note_fts")
    rows = db.all(
        """SELECT s.id, s.level, s.heading, s.line_start, s.line_end, n.path, n.title
           FROM note_section s JOIN note n ON n.id = s.note_id WHERE s.level <= 2 ORDER BY n.path, s.ord"""
    )
    cache: dict[str, list[str]] = {}
    for r in rows:
        if r["path"] not in cache:
            cache[r["path"]] = (root / r["path"]).read_text("utf-8", errors="replace").splitlines()
        lines = cache[r["path"]]
        if r["level"] == 1:
            # A note's title section indexes only its intro, before the first lesson heading.
            nxt = db.scalar(
                "SELECT MIN(line_start) FROM note_section WHERE note_id = (SELECT note_id FROM note_section WHERE id = ?) AND line_start > ? AND level = 2",
                (r["id"], r["line_start"]),
            )
            end = nxt if nxt is not None else r["line_end"]
        else:
            end = r["line_end"]
        body = "\n".join(lines[r["line_start"] + 1:end])
        db.insert("note_fts", {"heading": f"{r['title']} › {r['heading']}" if r["level"] > 1 else r["heading"], "body": body, "section_id": r["id"]})


def _seed_aliases() -> tuple[dict[str, list[str]], dict[int, list[str]]]:
    data = load_seed("methodology.json")
    items: dict[str, list[str]] = {}
    phases: dict[int, list[str]] = {}
    for phase in data["phases"]:
        phases[phase["ord"]] = phase.get("strategy_aliases", [])
        for item in phase["items"]:
            items[item["title"].lower()] = item.get("aliases", [])
    return items, phases


def best_section(names: list[str], sections: list[dict]) -> tuple[dict | None, float]:
    best, best_score = None, 0.0
    for s in sections:
        score = max(similarity(n, s["heading"]) for n in names if n)
        # Prefer lesson-level headings (##) when scores tie.
        key = (score, -abs(s["level"] - 2))
        if best is None or key > (best_score, -abs(best["level"] - 2)):
            best, best_score = s, score
    return (best, best_score) if best_score >= MATCH_THRESHOLD else (None, best_score)


def auto_link(eng: Engagement) -> dict[str, int]:
    """Link checklist items and phase strategy notes to the best-matching heading.

    Links you set by hand are never changed.
    """
    db = eng.db
    sections = db.all("SELECT id, heading, level FROM note_section")
    item_alias, strategy_alias = _seed_aliases()
    linked = 0
    with db.tx():
        for item in db.all("SELECT id, title, lesson FROM checklist_item WHERE section_manual = 0"):
            names = [item["title"], item["lesson"], *item_alias.get(item["title"].lower(), [])]
            match, _ = best_section(names, sections)
            db.update("checklist_item", item["id"], {"section_id": match["id"] if match else None})
            linked += 1 if match else 0

        # Each strategy heading belongs to one phase: assign the strongest matches first.
        candidates = []
        taken = {r["strategy_section_id"] for r in db.all("SELECT strategy_section_id FROM phase WHERE strategy_manual = 1") if r["strategy_section_id"]}
        for phase in db.all("SELECT id, ord, strategy_note FROM phase WHERE strategy_manual = 0"):
            names = [n for n in [phase["strategy_note"], *strategy_alias.get(phase["ord"], [])] if n]
            db.update("phase", phase["id"], {"strategy_section_id": None})
            if not names:
                continue
            for s in sections:
                if s["level"] < 2:
                    continue  # a strategy is a section of a note, not a whole note
                score = max(similarity(n, s["heading"]) for n in names)
                if score >= STRATEGY_THRESHOLD:
                    candidates.append((score, phase["id"], s["id"]))
        done_phases: set[int] = set()
        strategies = 0
        for score, phase_id, section_id in sorted(candidates, reverse=True):
            if phase_id in done_phases or section_id in taken:
                continue
            db.update("phase", phase_id, {"strategy_section_id": section_id})
            done_phases.add(phase_id)
            taken.add(section_id)
            strategies += 1
    return {"items_linked": linked, "strategies_linked": strategies}


def section_text(eng: Engagement, section_id: int) -> dict[str, Any] | None:
    """A section's Markdown, read fresh from disk."""
    row = eng.db.one(
        """SELECT s.*, n.path, n.title AS note_title FROM note_section s JOIN note n ON n.id = s.note_id WHERE s.id = ?""",
        (section_id,),
    )
    if row is None:
        return None
    root = notes_root(eng)
    text = ""
    if root:
        path = safe_path(root, row["path"])
        if path and path.is_file():
            lines = path.read_text("utf-8", errors="replace").splitlines()
            text = "\n".join(lines[row["line_start"]:row["line_end"]])
    row["markdown"] = text
    return row


def safe_path(root: Path, rel: str) -> Path | None:
    root = root.resolve()
    path = (root / rel).resolve()
    return path if path.is_relative_to(root) else None


def search(eng: Engagement, query: str, limit: int = 40) -> list[dict[str, Any]]:
    words = re.findall(r"[\w.-]+", query.lower())
    if not words:
        return []
    db = eng.db
    if db.has_fts:
        match = " ".join('"' + w.replace('"', "") + '"*' for w in words)
        try:
            rows = db.all(
                """SELECT f.section_id, snippet(note_fts, 1, '[[[', ']]]', ' … ', 14) AS snippet, bm25(note_fts, 4.0, 1.0) AS rank
                   FROM note_fts f WHERE note_fts MATCH ? ORDER BY rank LIMIT ?""",
                (match, limit),
            )
        except Exception:
            rows = []
    else:
        like = f"%{words[0]}%"
        rows = [{"section_id": r["id"], "snippet": "", "rank": 0} for r in db.all(
            "SELECT id FROM note_section WHERE level <= 2 AND lower(heading) LIKE ? LIMIT ?", (like, limit))]
    out = []
    for r in rows:
        s = db.one(
            "SELECT s.id, s.heading, s.level, s.note_id, n.title AS note_title, n.path FROM note_section s JOIN note n ON n.id = s.note_id WHERE s.id = ?",
            (r["section_id"],),
        )
        if s:
            out.append({**s, "snippet": r["snippet"]})
    return out
