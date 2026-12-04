"""Tool runner: profiles, command preview, runs and their live output."""
from __future__ import annotations

import asyncio
import ipaddress
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from pjpt.engagement import Engagement
from pjpt.inventory import ingest_hosts
from pjpt.parsers import PARSERS
from pjpt.parsers.nmap import parse_nmap_xml
from pjpt.routes import out_of_scope, require
from pjpt.runner import placeholders, render
from pjpt.scope import Verdict
from pjpt.state import AppState, get_eng, get_state
from pjpt.util import loads, now_iso

router = APIRouter(prefix="/api")

OUTPUT_TAIL = 1_000_000


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    command_template: str = Field(min_length=1, max_length=4000)
    parser: str = "none"
    default_args: dict[str, str] = {}
    description: str = ""


class ProfilePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    command_template: str | None = Field(default=None, min_length=1, max_length=4000)
    parser: str | None = None
    default_args: dict[str, str] | None = None
    description: str | None = None


class PreviewIn(BaseModel):
    profile_id: int | None = None
    template: str | None = None
    values: dict[str, str] = {}


class RunIn(BaseModel):
    command: str = Field(min_length=1, max_length=8000)
    profile_id: int | None = None
    target: str = ""
    host_id: int | None = None
    phase_id: int | None = None
    item_id: int | None = None
    confirm_out_of_scope: bool = False


class SignalIn(BaseModel):
    signal: str = "int"


class InputIn(BaseModel):
    text: str = ""
    newline: bool = True


def _profile(row: dict) -> dict:
    row["default_args"] = loads(row["default_args"], {})
    row["placeholders"] = placeholders(row["command_template"])
    return row


def _check_parser(parser: str | None) -> None:
    if parser is not None and parser not in PARSERS:
        raise HTTPException(422, f"Unknown parser: {parser}")


@router.get("/parsers")
def parsers() -> dict:
    return PARSERS


@router.get("/profiles")
def list_profiles(eng: Engagement = Depends(get_eng)) -> list[dict]:
    return [_profile(p) for p in eng.db.all("SELECT * FROM tool_profile ORDER BY name")]


@router.post("/profiles")
def create_profile(body: ProfileIn, eng: Engagement = Depends(get_eng)) -> dict:
    _check_parser(body.parser)
    if eng.db.one("SELECT id FROM tool_profile WHERE name = ?", (body.name.strip(),)):
        raise HTTPException(409, "A profile with that name already exists")
    pid = eng.db.insert("tool_profile", {
        "name": body.name.strip(),
        "command_template": body.command_template.strip(),
        "parser": body.parser,
        "default_args": json.dumps(body.default_args),
        "description": body.description.strip(),
    })
    eng.changed("profiles")
    return _profile(eng.db.one("SELECT * FROM tool_profile WHERE id = ?", (pid,)) or {})


@router.patch("/profiles/{profile_id}")
def update_profile(profile_id: int, body: ProfilePatch, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "tool_profile", profile_id, "Profile")
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, exclude_none=True)
    _check_parser(changes.get("parser"))
    if "default_args" in changes:
        changes["default_args"] = json.dumps(changes["default_args"])
    if "name" in changes:
        clash = eng.db.one("SELECT id FROM tool_profile WHERE name = ? AND id != ?", (changes["name"], profile_id))
        if clash:
            raise HTTPException(409, "A profile with that name already exists")
    eng.db.update("tool_profile", profile_id, changes)
    eng.changed("profiles")
    return _profile(eng.db.one("SELECT * FROM tool_profile WHERE id = ?", (profile_id,)) or {})


@router.delete("/profiles/{profile_id}")
def delete_profile(profile_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "tool_profile", profile_id, "Profile")
    eng.db.run("DELETE FROM tool_profile WHERE id = ?", (profile_id,))
    eng.changed("profiles")
    return {"ok": True}


def _default_values(eng: Engagement) -> dict[str, str]:
    settings = eng.settings()
    values = {
        "iface": settings.get("iface", ""),
        "wordlist": settings.get("wordlist", ""),
        "domain": settings.get("domain", ""),
        "lhost": (settings.get("own_ips") or [""])[0],
    }
    host_id = eng.context()["host_id"]
    if host_id:
        host = eng.db.one("SELECT ip FROM host WHERE id = ?", (host_id,))
        if host:
            values["target"] = host["ip"]
    return values


def _scope_verdicts(eng: Engagement, target: str, command: str) -> list[Verdict]:
    verdicts: dict[str, Verdict] = {}
    scope = eng.scope()
    if target.strip():
        for v in scope.check_target(target, eng.resolve_hostname):
            verdicts[v.target] = v
    for v in scope.check_command(command):
        verdicts.setdefault(v.target, v)
    return list(verdicts.values())


@router.post("/runs/preview")
def preview(body: PreviewIn, eng: Engagement = Depends(get_eng)) -> dict:
    profile = require(eng, "tool_profile", body.profile_id, "Profile")
    template = profile["command_template"] if profile else (body.template or "")
    if not template.strip():
        raise HTTPException(422, "Pick a profile or enter a command template")
    values = {**_default_values(eng), **(loads(profile["default_args"], {}) if profile else {})}
    values.update({k: v for k, v in body.values.items() if str(v).strip()})
    names = placeholders(template)
    command = render(template, values)
    verdicts = _scope_verdicts(eng, values.get("target", "") if "target" in names else "", command)
    return {
        "template": template,
        "command": command,
        "values": {name: values.get(name, "") for name in names},
        "unfilled": placeholders(command),
        "scope": [v.as_dict() for v in verdicts],
        "scope_ok": all(v.ok for v in verdicts),
    }


@router.post("/runs/scope")
def check_run_scope(body: RunIn, eng: Engagement = Depends(get_eng)) -> dict:
    verdicts = _scope_verdicts(eng, body.target, body.command)
    return {"scope": [v.as_dict() for v in verdicts], "scope_ok": all(v.ok for v in verdicts)}


def _guess_host(eng: Engagement, target: str) -> int | None:
    tokens = [t for t in target.replace(",", " ").split() if t]
    if len(tokens) != 1:
        return None
    token = tokens[0]
    try:
        ipaddress.ip_address(token)
        row = eng.db.one("SELECT id FROM host WHERE ip = ?", (token,))
    except ValueError:
        row = eng.db.one("SELECT id FROM host WHERE lower(hostname) = lower(?)", (token,))
    return row["id"] if row else None


@router.post("/runs")
async def start_run(body: RunIn, state: AppState = Depends(get_state), eng: Engagement = Depends(get_eng)) -> dict:
    command = body.command.strip()
    unfilled = placeholders(command)
    if unfilled:
        raise HTTPException(422, "Fill in " + ", ".join("{" + n + "}" for n in unfilled) + " before running")
    profile = require(eng, "tool_profile", body.profile_id, "Profile")
    require(eng, "host", body.host_id, "Host")
    require(eng, "phase", body.phase_id, "Phase")
    require(eng, "checklist_item", body.item_id, "Checklist item")

    verdicts = _scope_verdicts(eng, body.target, command)
    if not all(v.ok for v in verdicts) and not body.confirm_out_of_scope:
        raise out_of_scope([v.as_dict() for v in verdicts])

    ctx = eng.context()
    host_id = body.host_id or _guess_host(eng, body.target) or (None if body.target.strip() else ctx["host_id"])
    item_id = body.item_id if body.item_id is not None else ctx["item_id"]
    phase_id = body.phase_id or ctx["phase_id"]
    if item_id and not body.phase_id:
        item = eng.db.one("SELECT phase_id FROM checklist_item WHERE id = ?", (item_id,))
        phase_id = item["phase_id"] if item else phase_id

    run_id = eng.db.insert("tool_run", {
        "profile_id": profile["id"] if profile else None,
        "profile_name": profile["name"] if profile else "Command",
        "command": command,
        "target": body.target.strip(),
        "host_id": host_id,
        "phase_id": phase_id,
        "item_id": item_id,
        "start_time": now_iso(),
        "status": "running",
    })
    run_dir = eng.runs_dir / f"run-{run_id:04d}"
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "output.log"
    log_path.touch()
    eng.db.update("tool_run", run_id, {"run_dir": eng.rel(run_dir), "output_file": eng.rel(log_path)})

    async def on_exit(rid: int, code: int, stopped: bool) -> None:
        await asyncio.to_thread(finish_run, eng, rid, code, stopped)

    try:
        await state.runner.start(run_id, command, run_dir, log_path, on_exit)
    except OSError as exc:
        eng.db.update("tool_run", run_id, {"status": "failed", "end_time": now_iso(), "parse_summary": str(exc)})
        raise HTTPException(500, f"Could not start the command: {exc}") from None

    confirmed = "" if all(v.ok for v in verdicts) else " (out-of-scope warning confirmed)"
    eng.log(
        "tool_run",
        f"Run #{run_id} started{confirmed}: {command}",
        ref_table="tool_run", ref_id=run_id, host_id=host_id, phase_id=phase_id, item_id=item_id,
    )
    eng.changed("runs")
    run = eng.db.one("SELECT * FROM tool_run WHERE id = ?", (run_id,)) or {}
    state.hub.publish({"type": "run_status", "run": run})
    return run


def finish_run(eng: Engagement, run_id: int, code: int, stopped: bool) -> None:
    """Record the result, file the output as evidence and run the profile's parser."""
    run = eng.db.one("SELECT * FROM tool_run WHERE id = ?", (run_id,))
    if run is None:
        return
    status = "stopped" if stopped else ("finished" if code == 0 else "failed")
    eng.db.update("tool_run", run_id, {"status": status, "exit_code": code, "end_time": now_iso()})
    eng.db.insert("evidence", {
        "kind": "tool_output",
        "file": run["output_file"],
        "caption": f"Run #{run_id} ({run['profile_name']}): {run['command'][:160]}",
        "time": now_iso(),
        "host_id": run["host_id"],
        "phase_id": run["phase_id"],
        "item_id": run["item_id"],
        "run_id": run_id,
    })

    summaries = []
    profile = eng.db.one("SELECT parser FROM tool_profile WHERE id = ?", (run["profile_id"],)) if run["profile_id"] else None
    if profile and profile["parser"] == "nmap_xml":
        for xml in sorted(eng.abs(run["run_dir"]).glob("*.xml")):
            hosts = parse_nmap_xml(xml)
            if hosts is None:
                continue
            result = ingest_hosts(eng, hosts, source=f"Nmap ({xml.name})", run_id=run_id)
            summaries.append(result["text"])
            if not run["host_id"] and len(result["host_ids"]) == 1:
                eng.db.update("tool_run", run_id, {"host_id": result["host_ids"][0]})
    if summaries:
        eng.db.update("tool_run", run_id, {"parse_summary": "; ".join(summaries)})

    eng.log(
        "tool_run",
        f"Run #{run_id} {status} (exit {code}): {run['profile_name']}",
        ref_table="tool_run", ref_id=run_id,
        host_id=run["host_id"], phase_id=run["phase_id"], item_id=run["item_id"],
    )
    final = eng.db.one("SELECT * FROM tool_run WHERE id = ?", (run_id,))
    eng.hub.publish({"type": "run_status", "run": final})
    eng.changed("runs", "evidence")


@router.get("/runs")
def list_runs(limit: int = 100, eng: Engagement = Depends(get_eng)) -> list[dict]:
    return eng.db.all("SELECT * FROM tool_run ORDER BY id DESC LIMIT ?", (max(1, min(limit, 1000)),))


@router.get("/runs/{run_id}")
def get_run(run_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    run = require(eng, "tool_run", run_id, "Run")
    assert run is not None
    return run


@router.get("/runs/{run_id}/output")
def run_output(run_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    run = require(eng, "tool_run", run_id, "Run")
    assert run is not None
    path = eng.abs(run["output_file"]) if run["output_file"] else None
    if path is None or not path.exists():
        return {"text": "", "bytes": 0, "truncated": False}
    data = path.read_bytes()
    size = len(data)
    truncated = size > OUTPUT_TAIL
    if truncated:
        data = data[-OUTPUT_TAIL:]
    return {"text": data.decode("utf-8", "replace"), "bytes": size, "truncated": truncated}


@router.post("/runs/{run_id}/signal")
def signal_run(run_id: int, body: SignalIn, state: AppState = Depends(get_state), eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "tool_run", run_id, "Run")
    if body.signal not in ("int", "term", "kill"):
        raise HTTPException(422, "signal must be int, term or kill")
    if not state.runner.signal(run_id, body.signal):
        raise HTTPException(409, "That run isn't running")
    return {"ok": True}


@router.post("/runs/{run_id}/input")
def run_input(run_id: int, body: InputIn, state: AppState = Depends(get_state), eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "tool_run", run_id, "Run")
    text = body.text + ("\n" if body.newline else "")
    if not state.runner.write(run_id, text):
        raise HTTPException(409, "That run isn't running")
    return {"ok": True}
