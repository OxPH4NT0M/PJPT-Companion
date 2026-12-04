from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from pjpt.config import set_config_dir
from pjpt.server import create_app
from pjpt.state import AppState

TOKEN = "test-token"
PASS = "correct horse battery"


@pytest.fixture()
def client(tmp_path):
    set_config_dir(tmp_path / "config")
    state = AppState(tmp_path / "engagements", TOKEN, {"testserver"})
    app = create_app(state)
    with TestClient(app) as c:
        c.headers.update({"X-PJPT-Token": TOKEN})
        c.state = state  # type: ignore[attr-defined]
        yield c


@pytest.fixture()
def eng_client(client):
    res = client.post("/api/engagements", json={
        "name": "Lab dry run",
        "start_time": "2026-11-22T08:00:00Z",
        "scope": ["10.0.0.0/24", "corp.local"],
        "exclusions": ["10.0.0.1"],
        "passphrase": PASS,
    })
    assert res.status_code == 200, res.text
    return client
