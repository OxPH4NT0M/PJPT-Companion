"""Command line: start the app, print its URL, or capture evidence from a hotkey."""
from __future__ import annotations

import argparse
import json
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from pjpt import __version__
from pjpt.config import (
    config_override,
    default_home,
    load_token,
    read_server_info,
    set_config_dir,
    write_server_info,
)

DEFAULT_PORT = 8765


def _url(port: int, token: str) -> str:
    return f"http://127.0.0.1:{port}/?t={token}"


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from pjpt.server import create_app
    from pjpt.state import AppState

    home = (Path(args.home).expanduser() if args.home else default_home()).resolve()
    token = load_token()
    port = args.port
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    if args.host not in ("127.0.0.1", "localhost", "0.0.0.0", "::"):
        allowed.add(f"{args.host}:{port}")
    state = AppState(home, token, allowed)
    app = create_app(state)
    write_server_info(args.host, port)

    url = _url(port, token)
    print(f"PJPT Companion {__version__}")
    print(f"  Engagements: {home}")
    print(f"  Open:        {url}")
    print("  Stop:        Ctrl-C")
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"  Warning: listening on {args.host}, not just this machine.")
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, (url,)).start()
    uvicorn.run(app, host=args.host, port=port, log_level=args.log_level)
    return 0


def cmd_url(args: argparse.Namespace) -> int:
    info = read_server_info() or {"port": DEFAULT_PORT}
    print(_url(int(info["port"]), load_token()))
    return 0


# --- capture -----------------------------------------------------------------

def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=kw.pop("timeout", 120), **kw)


def _screenshot(full: bool) -> bytes | None:
    """Take a screenshot with whatever tool is installed. Returns PNG bytes or None if cancelled."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "shot.png"
        if shutil.which("flameshot"):
            res = _run(["flameshot", "full" if full else "gui", "--raw"])
            return res.stdout if res.returncode == 0 and res.stdout else None
        candidates: list[list[str]] = []
        if platform.system() == "Darwin":
            candidates.append(["screencapture", "-x", str(path)] if full else ["screencapture", "-i", str(path)])
        if shutil.which("xfce4-screenshooter"):
            candidates.append(["xfce4-screenshooter", "-f" if full else "-r", "-s", str(path)])
        if shutil.which("gnome-screenshot"):
            candidates.append(["gnome-screenshot", "-f", str(path)] if full else ["gnome-screenshot", "-a", "-f", str(path)])
        if shutil.which("grim") and (full or shutil.which("slurp")):
            if full:
                candidates.append(["grim", str(path)])
            else:
                region = _run(["slurp"]).stdout.decode().strip()
                if not region:
                    return None
                candidates.append(["grim", "-g", region, str(path)])
        if shutil.which("scrot"):
            candidates.append(["scrot", "-o", str(path)] if full else ["scrot", "-s", "-o", str(path)])
        if shutil.which("import"):
            candidates.append(["import", "-window", "root", str(path)] if full else ["import", str(path)])
        if not candidates:
            raise SystemExit("No screenshot tool found. Install one: sudo apt install flameshot")
        _run(candidates[0])
        return path.read_bytes() if path.exists() and path.stat().st_size else None


def _clipboard() -> tuple[str, bytes] | None:
    """Return ("image", png) or ("text", utf-8 bytes) from the clipboard."""
    if shutil.which("xclip"):
        targets = _run(["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"]).stdout.decode(errors="replace")
        if "image/png" in targets:
            data = _run(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"]).stdout
            if data:
                return ("image", data)
        data = _run(["xclip", "-selection", "clipboard", "-o"]).stdout
        return ("text", data) if data else None
    if shutil.which("wl-paste"):
        types = _run(["wl-paste", "--list-types"]).stdout.decode(errors="replace")
        if "image/png" in types:
            return ("image", _run(["wl-paste", "--type", "image/png"]).stdout)
        data = _run(["wl-paste", "--no-newline"]).stdout
        return ("text", data) if data else None
    if shutil.which("xsel"):
        data = _run(["xsel", "--clipboard", "--output"]).stdout
        return ("text", data) if data else None
    if shutil.which("pbpaste"):
        data = _run(["pbpaste"]).stdout
        return ("text", data) if data else None
    raise SystemExit("No clipboard tool found. Install one: sudo apt install xclip")


def _ask_caption() -> str:
    if shutil.which("zenity"):
        res = _run(["zenity", "--entry", "--title=PJPT capture", "--text=Caption (optional):"], timeout=600)
        return res.stdout.decode(errors="replace").strip() if res.returncode == 0 else ""
    return ""


def _notify(message: str) -> None:
    print(message)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-t", "3000", "PJPT Companion", message], check=False)


def _post(path: str, data: bytes, content_type: str, query: dict[str, str] | None = None) -> dict:
    info = read_server_info()
    if not info:
        raise SystemExit("PJPT Companion isn't running. Start it with: python3 -m pjpt serve")
    host = info.get("host") or "127.0.0.1"
    if host in ("0.0.0.0", "::", "localhost"):
        host = "127.0.0.1"
    url = f"http://{host}:{info['port']}/api{path}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": content_type,
        "X-PJPT-Token": load_token(),
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        try:
            detail = json.loads(detail).get("detail", detail)
        except ValueError:
            pass
        raise SystemExit(f"Capture failed: {detail}") from None
    except urllib.error.URLError as exc:
        raise SystemExit(f"Can't reach PJPT Companion: {exc.reason}") from None


def cmd_capture(args: argparse.Namespace) -> int:
    if args.clipboard:
        got = _clipboard()
        if not got:
            _notify("Clipboard is empty — nothing captured")
            return 1
        kind, data = got
    else:
        shot = _screenshot(args.full)
        if not shot:
            _notify("Screenshot cancelled")
            return 1
        kind, data = "image", shot
    caption = args.caption or (_ask_caption() if args.ask else "")
    if kind == "image":
        row = _post("/evidence/raw", data, "application/octet-stream",
                    {"kind": "screenshot", "caption": caption, "source": "hotkey"})
        _notify(f"Screenshot #{row['id']} saved")
    else:
        body = json.dumps({"text": data.decode("utf-8", "replace"), "caption": caption, "source": "hotkey"}).encode()
        row = _post("/evidence/text", body, "application/json")
        _notify(f"Clipboard text #{row['id']} saved")
    return 0


def capture_command(clipboard: bool = False) -> str:
    """The shell command a desktop hotkey should run. Works from a source checkout too."""
    root = Path(__file__).resolve().parent.parent
    parts = ["env", f"PYTHONPATH={root}", sys.executable, "-m", "pjpt"]
    override = config_override()
    if override is not None:
        parts += ["--config-dir", str(override)]
    parts.append("capture")
    if clipboard:
        parts.append("--clipboard")
    return " ".join(shlex.quote(p) for p in parts)


def xfce_bindings() -> list[str]:
    return [
        "xfconf-query -c xfce4-keyboard-shortcuts -p '/commands/custom/<Primary><Alt>s' -n -t string -s "
        + shlex.quote(capture_command()),
        "xfconf-query -c xfce4-keyboard-shortcuts -p '/commands/custom/<Primary><Alt>c' -n -t string -s "
        + shlex.quote(capture_command(clipboard=True)),
    ]


def cmd_hotkeys(args: argparse.Namespace) -> int:
    print("Bind these in Settings → Keyboard → Application Shortcuts, or run the xfconf-query lines on Kali (XFCE):\n")
    print(f"  Screenshot (region): {capture_command()}")
    print(f"  Clipboard:           {capture_command(clipboard=True)}\n")
    for line in xfce_bindings():
        print(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pjpt", description="PJPT Exam Companion")
    parser.add_argument("--config-dir", help="where the token and preferences live (default ~/.config/pjpt-companion)")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("serve", help="start the app")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--home", help="folder that holds engagements (default ~/pjpt-engagements)")
    p.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    p.add_argument("--log-level", default="warning")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("url", help="print the browser URL with its access token")
    p.set_defaults(func=cmd_url)

    p = sub.add_parser("capture", help="send a screenshot or the clipboard to the running app")
    p.add_argument("--clipboard", action="store_true", help="capture the clipboard instead of a screenshot")
    p.add_argument("--full", action="store_true", help="whole screen instead of a region")
    p.add_argument("--caption", default="", help="caption for the capture")
    p.add_argument("--ask", action="store_true", help="pop up a caption box (needs zenity)")
    p.set_defaults(func=cmd_capture)

    p = sub.add_parser("hotkeys", help="print commands for binding the capture hotkeys")
    p.set_defaults(func=cmd_hotkeys)

    args = parser.parse_args(argv)
    if args.config_dir:
        set_config_dir(args.config_dir)
    if not getattr(args, "func", None):
        args = parser.parse_args([*(sys.argv[1:] if argv is None else argv), "serve"])
    return args.func(args)
