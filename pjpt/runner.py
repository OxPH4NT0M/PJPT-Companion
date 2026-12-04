"""Launches tool runs in a pseudo-terminal and streams their output live.

A pseudo-terminal (rather than a pipe) makes tools flush output line by line
and lets prompts such as sudo's password request work.
"""
from __future__ import annotations

import asyncio
import codecs
import fcntl
import os
import pty
import re
import shlex
import signal
import struct
import termios
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from pjpt.hub import Hub

# {name} placeholders; ${VAR} shell expansions are left alone.
PLACEHOLDER_RE = re.compile(r"(?<!\$)\{([A-Za-z_][A-Za-z0-9_]*)\}")
RAW_PLACEHOLDERS = {"command"}
LIST_PLACEHOLDERS = {"target"}

SIGNALS = {"int": signal.SIGINT, "term": signal.SIGTERM, "kill": signal.SIGKILL}


def placeholders(template: str) -> list[str]:
    seen: list[str] = []
    for match in PLACEHOLDER_RE.finditer(template):
        if match.group(1) not in seen:
            seen.append(match.group(1))
    return seen


def render(template: str, values: dict[str, str]) -> str:
    """Fill placeholders, shell-quoting each value. Empty values stay as {name}."""

    def sub(match: re.Match[str]) -> str:
        name = match.group(1)
        value = str(values.get(name) or "").strip()
        if not value:
            return match.group(0)
        if name in RAW_PLACEHOLDERS:
            return value
        if name in LIST_PLACEHOLDERS:
            return " ".join(shlex.quote(v) for v in re.split(r"[\s,]+", value) if v)
        return shlex.quote(value)

    return PLACEHOLDER_RE.sub(sub, template)


def _take_controlling_tty() -> None:
    # Runs in the child after setsid(): make the pty its controlling terminal.
    try:
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    except (OSError, AttributeError):
        pass


@dataclass
class Proc:
    proc: asyncio.subprocess.Process
    master: int
    stopping: bool = False


ExitCallback = Callable[[int, int, bool], Awaitable[None]]


class RunManager:
    def __init__(self, hub: Hub):
        self.hub = hub
        self.procs: dict[int, Proc] = {}

    async def start(self, run_id: int, command: str, cwd: Path, log_path: Path, on_exit: ExitCallback) -> None:
        master, slave = pty.openpty()
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 200, 0, 0))
        except OSError:
            pass
        env = {**os.environ, "TERM": "xterm-256color", "COLUMNS": "200", "LINES": "50", "PYTHONUNBUFFERED": "1"}
        try:
            proc = await asyncio.create_subprocess_exec(
                "/bin/bash", "-c", command,
                stdin=slave, stdout=slave, stderr=slave,
                cwd=str(cwd), env=env,
                start_new_session=True,
                preexec_fn=_take_controlling_tty,
            )
        except Exception:
            os.close(master)
            os.close(slave)
            raise
        os.close(slave)
        self.procs[run_id] = Proc(proc, master)
        asyncio.create_task(self._pump(run_id, log_path, on_exit))

    async def _pump(self, run_id: int, log_path: Path, on_exit: ExitCallback) -> None:
        rp = self.procs[run_id]
        loop = asyncio.get_running_loop()
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        eof = asyncio.Event()
        offset = 0
        with open(log_path, "ab") as log:

            def readable() -> None:
                nonlocal offset
                try:
                    data = os.read(rp.master, 65536)
                except OSError:
                    data = b""
                if not data:
                    loop.remove_reader(rp.master)
                    eof.set()
                    return
                log.write(data)
                log.flush()
                self.hub.publish({"type": "run_output", "run_id": run_id, "offset": offset, "data": decoder.decode(data)})
                offset += len(data)

            loop.add_reader(rp.master, readable)
            code = await rp.proc.wait()
            try:
                # Drain what's left; give up if a background child keeps the pty open.
                await asyncio.wait_for(eof.wait(), timeout=3)
            except asyncio.TimeoutError:
                loop.remove_reader(rp.master)
        os.close(rp.master)
        self.procs.pop(run_id, None)
        await on_exit(run_id, code, rp.stopping)

    def signal(self, run_id: int, name: str) -> bool:
        rp = self.procs.get(run_id)
        if rp is None:
            return False
        rp.stopping = True
        try:
            os.killpg(rp.proc.pid, SIGNALS[name])
        except (ProcessLookupError, PermissionError):
            return False
        return True

    def write(self, run_id: int, text: str) -> bool:
        rp = self.procs.get(run_id)
        if rp is None:
            return False
        os.write(rp.master, text.encode("utf-8"))
        return True

    async def shutdown(self) -> None:
        for run_id in list(self.procs):
            self.signal(run_id, "term")
        for _ in range(30):
            if not self.procs:
                return
            await asyncio.sleep(0.1)
