"""Views computed from your records: attack path, stuck mode and the practice review."""
from __future__ import annotations

from collections import deque
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from pjpt.db import ACCESS_CHECK_RESULTS
from pjpt.engagement import Engagement
from pjpt.notes import section_text
from pjpt.routes import require
from pjpt.state import get_eng
from pjpt.util import now_iso, parse_iso, utcnow

router = APIRouter(prefix="/api")

LEVEL_RANK = {"other": 0, "user": 1, "local_admin": 2, "system": 3, "domain_admin": 4}
QUIET_MINUTES = 45


def _account_label(a: dict) -> str:
    return f"{a['domain']}\\{a['username']}" if a.get("domain") else a["username"]


# --- attack path -------------------------------------------------------------------

@router.get("/attack-path")
def attack_path(eng: Engagement = Depends(get_eng)) -> dict:
    db = eng.db
    hosts = db.all("SELECT id, ip, hostname, role, status FROM host")
    accounts = db.all("SELECT id, username, domain, type, found_host_id, where_found FROM account")
    access = db.all("SELECT * FROM access_record ORDER BY time, id")

    nodes: dict[str, dict[str, Any]] = {"start": {"id": "start", "kind": "start", "label": "You (Kali)"}}
    for h in hosts:
        nodes[f"h{h['id']}"] = {"id": f"h{h['id']}", "kind": "host", "ref": h["id"], "label": h["hostname"] or h["ip"],
                                "ip": h["ip"], "role": h["role"], "status": h["status"]}
    used = {r["account_id"] for r in access if r["account_id"]} | {a["id"] for a in accounts if a["found_host_id"]}
    for a in accounts:
        if a["id"] in used:
            nodes[f"a{a['id']}"] = {"id": f"a{a['id']}", "kind": "account", "ref": a["id"], "label": _account_label(a), "type": a["type"]}

    edges: dict[tuple[str, str], dict[str, Any]] = {}
    for a in accounts:
        if a["id"] not in used:
            continue
        src = f"h{a['found_host_id']}" if a["found_host_id"] and f"h{a['found_host_id']}" in nodes else "start"
        edges[(src, f"a{a['id']}")] = {"from": src, "to": f"a{a['id']}", "kind": "found", "label": a["where_found"] or "captured"}
    for r in access:
        src = f"a{r['account_id']}" if r["account_id"] and f"a{r['account_id']}" in nodes else "start"
        key = (src, f"h{r['host_id']}")
        edge = edges.get(key)
        if edge is None:
            edges[key] = {"from": src, "to": key[1], "kind": "access", "level": r["level"], "methods": [r["method"]] if r["method"] else [], "time": r["time"]}
        else:
            if LEVEL_RANK[r["level"]] > LEVEL_RANK[edge["level"]]:
                edge["level"] = r["level"]
            if r["method"] and r["method"] not in edge["methods"]:
                edge["methods"].append(r["method"])

    adjacency: dict[str, list[str]] = {}
    for (src, dst) in edges:
        adjacency.setdefault(src, []).append(dst)
    depth = {"start": 0}
    parent: dict[str, str] = {}
    queue = deque(["start"])
    while queue:
        cur = queue.popleft()
        for nxt in adjacency.get(cur, []):
            if nxt not in depth:
                depth[nxt] = depth[cur] + 1
                parent[nxt] = cur
                queue.append(nxt)
    for node_id, node in nodes.items():
        node["depth"] = depth.get(node_id)

    dcs = [n for n in nodes.values() if n["kind"] == "host" and n["role"] == "dc"]
    reached_dcs = sorted((n for n in dcs if n["depth"] is not None), key=lambda n: (n["status"] != "fully_compromised", n["depth"]))
    path_edges: list[list[str]] = []
    if reached_dcs:
        cur = reached_dcs[0]["id"]
        while cur in parent:
            path_edges.append([parent[cur], cur])
            cur = parent[cur]
        path_edges.reverse()

    if any(n["status"] == "fully_compromised" for n in dcs):
        status = "dc_compromised"
    elif reached_dcs:
        status = "dc_reached"
    elif not dcs:
        status = "no_dc"
    else:
        status = "open"
    return {
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
        "path": path_edges,
        "status": status,
        "unreached": [n["id"] for n in nodes.values() if n["kind"] == "host" and n["depth"] is None],
    }


# --- stuck mode ----------------------------------------------------------------------

class CheckIn(BaseModel):
    account_id: int
    host_id: int
    result: str = "no_access"


@router.post("/stuck")
def stuck(eng: Engagement = Depends(get_eng)) -> dict:
    """Everything worth trying next. Opening it is logged, for the practice review."""
    db = eng.db
    ctx = eng.context()
    phase = db.one("SELECT * FROM phase WHERE id = ?", (ctx["phase_id"],)) if ctx["phase_id"] else None
    if phase is None:
        phase = db.one("SELECT * FROM phase ORDER BY ord LIMIT 1")
    assert phase is not None

    untried = db.all("SELECT id, title, section FROM checklist_item WHERE phase_id = ? AND status = 'not_tried' ORDER BY ord", (phase["id"],))
    recheck = db.all(
        """SELECT i.id, i.title, p.ord AS phase_ord, p.name AS phase_name FROM checklist_item i JOIN phase p ON p.id = i.phase_id
           WHERE i.recheck = 1 ORDER BY p.ord, i.ord"""
    )
    strategy = section_text(eng, phase["strategy_section_id"]) if phase["strategy_section_id"] else None

    hosts = db.all("SELECT id, ip, hostname, role FROM host WHERE scope_status IN ('in', 'self') ORDER BY ip")
    accounts = db.all("SELECT id, username, domain, type, found_host_id FROM account ORDER BY domain, username")
    tried = {(r["account_id"], r["host_id"]) for r in db.all("SELECT account_id, host_id FROM access_record WHERE account_id IS NOT NULL")}
    tried |= {(r["account_id"], r["host_id"]) for r in db.all("SELECT account_id, host_id FROM access_check")}
    tried |= {(a["id"], a["found_host_id"]) for a in accounts if a["found_host_id"]}  # where you took it from
    untested = []
    for a in accounts:
        missing = [h for h in hosts if (a["id"], h["id"]) not in tried]
        if missing:
            untested.append({"account": {**a, "label": _account_label(a)}, "hosts": missing})

    last_gain = db.scalar("SELECT MAX(time) FROM access_record")
    stale = []
    if last_gain:
        for h in hosts:
            last = db.scalar(
                """SELECT MAX(t) FROM (
                     SELECT MAX(time) AS t FROM timeline_event WHERE host_id = ? AND type != 'recheck'
                     UNION ALL SELECT MAX(start_time) FROM tool_run WHERE host_id = ?
                     UNION ALL SELECT MAX(time) FROM evidence WHERE host_id = ?)""",
                (h["id"], h["id"], h["id"]),
            )
            if not last or last < last_gain:
                stale.append({**h, "last_activity": last})

    eng.log("stuck", f"Stuck mode opened in phase {phase['ord']} ({phase['name']})", phase_id=phase["id"], host_id=ctx["host_id"])
    return {
        "phase": phase,
        "untried": untried,
        "recheck": recheck,
        "strategy": strategy,
        "untested": untested,
        "last_gain": last_gain,
        "stale_hosts": stale,
    }


@router.post("/access-checks")
def add_check(body: CheckIn, eng: Engagement = Depends(get_eng)) -> dict:
    acc = require(eng, "account", body.account_id, "Account")
    host = require(eng, "host", body.host_id, "Host")
    assert acc is not None and host is not None
    if body.result not in ACCESS_CHECK_RESULTS:
        raise HTTPException(422, f"result must be one of {', '.join(ACCESS_CHECK_RESULTS)}")
    eng.db.run(
        """INSERT INTO access_check (account_id, host_id, result, time) VALUES (?, ?, ?, ?)
           ON CONFLICT(account_id, host_id) DO UPDATE SET result = excluded.result, time = excluded.time""",
        (body.account_id, body.host_id, body.result, now_iso()),
    )
    if body.result == "no_access":
        eng.log("access", f"{_account_label(acc)} tried on {host['hostname'] or host['ip']}: no access",
                ref_table="host", ref_id=host["id"], host_id=host["id"])
    eng.changed("access")
    return {"ok": True}


@router.delete("/access-checks")
def clear_checks(eng: Engagement = Depends(get_eng)) -> dict:
    eng.db.run("DELETE FROM access_check")
    eng.changed("access")
    return {"ok": True}


# --- practice review ---------------------------------------------------------------------

def _hours(start, when) -> float:
    return round((parse_iso(when) - start).total_seconds() / 3600, 2)


@router.get("/review")
def review(eng: Engagement = Depends(get_eng)) -> dict:
    db = eng.db
    info = eng.row()
    start = parse_iso(info["start_time"])
    window_end = min(utcnow(), parse_iso(info["exam_end"]))
    phases = db.all("SELECT id, ord, name FROM phase ORDER BY ord")
    by_id = {p["id"]: p for p in phases}
    events = db.all("SELECT * FROM timeline_event ORDER BY time, id")

    # Time per phase: follow the "current phase" switches you make in the top bar.
    switches = [(parse_iso(e["time"]), e["ref_id"]) for e in events if e["type"] == "phase" and e["ref_id"] in by_id]
    seconds = {p["id"]: 0.0 for p in phases}
    current = phases[0]["id"] if phases else None
    cursor = start
    for when, phase_id in switches:
        when = max(start, min(when, window_end))
        if current is not None and when > cursor:
            seconds[current] += (when - cursor).total_seconds()
        cursor = max(cursor, when)
        current = phase_id
    if current is not None and window_end > cursor:
        seconds[current] += (window_end - cursor).total_seconds()

    def phase_at(when) -> int | None:
        active = phases[0]["id"] if phases else None
        for t, pid in switches:
            if t <= when:
                active = pid
        return active

    activity = {p["id"]: 0 for p in phases}
    for e in events:
        if e["phase_id"] in activity and e["type"] not in ("phase", "recheck"):
            activity[e["phase_id"]] += 1

    stuck_moments = [{"time": e["time"], "hour": _hours(start, e["time"]), "phase_id": e["phase_id"]} for e in events if e["type"] == "stuck"]

    quiet = []
    times = [parse_iso(e["time"]) for e in events if start <= parse_iso(e["time"]) <= window_end]
    marks = [start, *times, window_end] if window_end > start else []
    for a, b in zip(marks, marks[1:]):
        if b - a >= timedelta(minutes=QUIET_MINUTES):
            quiet.append({"from_hour": round((a - start).total_seconds() / 3600, 2), "minutes": int((b - a).total_seconds() // 60), "phase_id": phase_at(a)})

    dc_ids = {h["id"] for h in db.all("SELECT id FROM host WHERE role = 'dc'")}
    first_host = db.scalar("SELECT MIN(created_at) FROM host")
    first_access = db.scalar("SELECT MIN(time) FROM access_record")
    dc_time = next((e["time"] for e in events if e["type"] == "host" and e["ref_id"] in dc_ids and "Fully compromised" in e["summary"]), None)
    milestones = [
        {"label": "First host recorded", "hour": _hours(start, first_host) if first_host else None},
        {"label": "First access", "hour": _hours(start, first_access) if first_access else None},
        {"label": "Domain Controller compromised", "hour": _hours(start, dc_time) if dc_time else None},
    ]

    items = db.all(
        """SELECT i.id, i.title, i.status, i.phase_id, p.ord AS phase_ord FROM checklist_item i
           JOIN phase p ON p.id = i.phase_id ORDER BY p.ord, i.ord"""
    )
    first_touch: dict[int, str] = {}
    worked_at: dict[int, str] = {}
    for e in events:
        if e["type"] == "status" and e["item_id"]:
            first_touch.setdefault(e["item_id"], e["time"])
            if e["summary"].endswith("→ Worked"):
                worked_at.setdefault(e["item_id"], e["time"])
    worked = [{"id": i["id"], "title": i["title"], "phase_ord": i["phase_ord"], "hour": _hours(start, worked_at[i["id"]])}
              for i in items if i["id"] in worked_at]
    no_result = [{"id": i["id"], "title": i["title"], "phase_ord": i["phase_ord"]} for i in items if i["status"] == "tried_no_result"]

    return {
        "practice": info["practice"],
        "elapsed_hours": round(max(0.0, (window_end - start).total_seconds()) / 3600, 2),
        "phases": [{**p, "hours": round(seconds[p["id"]] / 3600, 2), "activity": activity[p["id"]],
                    "stuck": sum(1 for s in stuck_moments if s["phase_id"] == p["id"])} for p in phases],
        "tracked_switches": len(switches),
        "stuck": stuck_moments,
        "quiet": quiet,
        "milestones": milestones,
        "worked": worked,
        "no_result": no_result,
        "touched": len(first_touch),
    }
