"""HTTP API routes."""
from __future__ import annotations

from fastapi import HTTPException

from pjpt.engagement import Engagement


def require(eng: Engagement, table: str, row_id: int | None, label: str) -> dict | None:
    """Fetch a row by id, raising 404 if it doesn't exist. None passes through."""
    if row_id is None:
        return None
    row = eng.db.one(f"SELECT * FROM {table} WHERE id = ?", (row_id,))
    if row is None:
        raise HTTPException(404, f"{label} {row_id} not found")
    return row


def out_of_scope(verdicts: list) -> HTTPException:
    return HTTPException(409, {"code": "out_of_scope", "message": "Target is not clearly in scope", "verdicts": verdicts})
