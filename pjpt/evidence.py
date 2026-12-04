"""Saving captured evidence into the engagement folder."""
from __future__ import annotations

import re
import secrets

from pjpt.engagement import Engagement
from pjpt.util import now_iso, utcnow

MAX_UPLOAD = 25 * 1024 * 1024
IMAGE_MAGIC = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg", b"GIF8": "gif", b"RIFF": "webp"}


def sniff_image(data: bytes) -> str | None:
    for magic, ext in IMAGE_MAGIC.items():
        if data.startswith(magic):
            return ext
    return None


def _tags(eng: Engagement, host_id: int | None, phase_id: int | None, item_id: int | None, use_context: bool) -> dict:
    tags = {"host_id": host_id, "phase_id": phase_id, "item_id": item_id}
    if use_context:
        ctx = eng.context()
        for key in tags:
            if tags[key] is None:
                tags[key] = ctx[key]
    return tags


def save_file(
    eng: Engagement,
    data: bytes,
    *,
    kind: str,
    ext: str,
    caption: str = "",
    host_id: int | None = None,
    phase_id: int | None = None,
    item_id: int | None = None,
    use_context: bool = True,
    source: str = "",
) -> dict:
    ext = re.sub(r"[^a-z0-9]", "", ext.lower())[:5] or "bin"
    name = f"{utcnow():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}.{ext}"
    path = eng.evidence_dir / name
    path.write_bytes(data)
    tags = _tags(eng, host_id, phase_id, item_id, use_context)
    row = {"kind": kind, "file": eng.rel(path), "caption": caption.strip(), "time": now_iso(), **tags}
    row["id"] = eng.db.insert("evidence", row)
    what = "Screenshot" if kind == "screenshot" else "File"
    eng.log(
        "capture",
        f"{what} captured" + (f" via {source}" if source else "") + (f": {row['caption']}" if row["caption"] else ""),
        ref_table="evidence", ref_id=row["id"], **tags,
    )
    eng.changed("evidence")
    return row


def save_text(
    eng: Engagement,
    text: str,
    *,
    caption: str = "",
    host_id: int | None = None,
    phase_id: int | None = None,
    item_id: int | None = None,
    use_context: bool = True,
    source: str = "",
) -> dict:
    tags = _tags(eng, host_id, phase_id, item_id, use_context)
    row = {"kind": "text", "text": text, "caption": caption.strip(), "time": now_iso(), **tags}
    row["id"] = eng.db.insert("evidence", row)
    first = text.strip().splitlines()[0][:80] if text.strip() else ""
    eng.log(
        "capture",
        "Text captured" + (f" via {source}" if source else "") + f": {row['caption'] or first}",
        ref_table="evidence", ref_id=row["id"], **tags,
    )
    eng.changed("evidence")
    return row
