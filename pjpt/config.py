"""Where the app keeps its config, access token and engagements."""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

_overrides: dict[str, Path] = {}


def set_config_dir(path: str | os.PathLike[str]) -> None:
    _overrides["config"] = Path(path).expanduser().resolve()


def config_override() -> Path | None:
    return _overrides.get("config")


def config_dir() -> Path:
    if "config" in _overrides:
        path = _overrides["config"]
    elif os.environ.get("PJPT_CONFIG"):
        path = Path(os.environ["PJPT_CONFIG"]).expanduser()
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        path = Path(base) / "pjpt-companion"
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def default_home() -> Path:
    return Path(os.environ.get("PJPT_HOME") or Path.home() / "pjpt-engagements").expanduser()


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)


def load_token() -> str:
    """The browser token is created once and reused, so bookmarks keep working."""
    path = config_dir() / "token"
    if path.exists():
        token = path.read_text().strip()
        if token:
            return token
    token = secrets.token_urlsafe(24)
    _write_private(path, token)
    return token


def write_server_info(host: str, port: int) -> None:
    _write_private(config_dir() / "server.json", json.dumps({"host": host, "port": port}))


def read_server_info() -> dict | None:
    try:
        return json.loads((config_dir() / "server.json").read_text())
    except (OSError, ValueError):
        return None


def load_prefs() -> dict:
    try:
        return json.loads((config_dir() / "prefs.json").read_text())
    except (OSError, ValueError):
        return {}


def save_prefs(**changes: object) -> None:
    prefs = load_prefs()
    prefs.update(changes)
    _write_private(config_dir() / "prefs.json", json.dumps(prefs, indent=2))
