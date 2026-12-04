"""Process-wide state shared by the API routes."""
from __future__ import annotations

import threading
from pathlib import Path

from fastapi import HTTPException, Request

from pjpt.engagement import Engagement
from pjpt.hub import Hub
from pjpt.runner import RunManager


class AppState:
    def __init__(self, home: Path, token: str, allowed_hosts: set[str]):
        self.home = home
        self.token = token
        self.allowed_hosts = allowed_hosts
        self.allowed_origins = {f"http://{h}" for h in allowed_hosts}
        self.hub = Hub()
        self.runner = RunManager(self.hub)
        self.engagement: Engagement | None = None
        self.lock = threading.Lock()


def get_state(request: Request) -> AppState:
    return request.app.state.pjpt


def get_eng(request: Request) -> Engagement:
    eng = get_state(request).engagement
    if eng is None:
        raise HTTPException(409, "No engagement is open")
    return eng
