"""Evidence export: a folder of Markdown and images, grouped by host and phase.

This is raw material for the report you write yourself, not the report.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from pjpt.engagement import Engagement
from pjpt.inventory import HOST_LABELS, ip_sort_key
from pjpt.routes.methodology import STATUS_LABELS
from pjpt.util import parse_iso, slugify, strip_ansi, utcnow

EXCERPT_LINES = 80
ROLE_LABELS = {"": "Unknown", "dc": "Domain Controller", "server": "Server", "workstation": "Workstation", "other": "Other"}


def _when(iso: str | None) -> str:
    if not iso:
        return ""
    return parse_iso(iso).astimezone().strftime("%Y-%m-%d %H:%M %Z")


def _cell(value: object) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\r", "").replace("\n", "<br>")


def _fence(text: str, lang: str = "") -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    ticks = "`" * max(3, longest + 1)
    return f"{ticks}{lang}\n{text.rstrip()}\n{ticks}"


def _table(headers: list[str], rows: list[list[object]]) -> str:
    if not rows:
        return "_None recorded._"
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def _host_file(host: dict) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", host["ip"]) + ".md"


def export_evidence(eng: Engagement, include_secrets: bool = False) -> Path:
    out = eng.exports_dir / f"evidence-{utcnow():%Y%m%d-%H%M%S}"
    images, outputs, hosts_dir, phases_dir = (out / d for d in ("images", "outputs", "hosts", "phases"))
    for d in (images, outputs, hosts_dir, phases_dir):
        d.mkdir(parents=True, exist_ok=True)

    db = eng.db
    info = eng.row()
    phases = db.all("SELECT * FROM phase ORDER BY ord")
    phase_by_id = {p["id"]: p for p in phases}
    items = db.all("SELECT * FROM checklist_item ORDER BY ord, id")
    item_by_id = {i["id"]: i for i in items}
    hosts = sorted(db.all("SELECT * FROM host"), key=lambda h: ip_sort_key(h["ip"]))
    host_by_id = {h["id"]: h for h in hosts}
    evidence = db.all("SELECT * FROM evidence ORDER BY time, id")
    runs = {r["id"]: r for r in db.all("SELECT * FROM tool_run")}
    services = db.all("SELECT * FROM service ORDER BY protocol, port")
    accounts = db.all("SELECT * FROM account ORDER BY domain, username")
    access = db.all(
        """SELECT a.*, acc.username, acc.domain, i.title AS item_title FROM access_record a
           LEFT JOIN account acc ON acc.id = a.account_id LEFT JOIN checklist_item i ON i.id = a.item_id
           ORDER BY a.time"""
    )
    events = db.all("SELECT * FROM timeline_event ORDER BY id")

    def host_label(host_id: int | None) -> str:
        h = host_by_id.get(host_id) if host_id else None
        return f"{h['ip']} ({h['hostname']})" if h and h["hostname"] else (h["ip"] if h else "")

    def phase_label(phase_id: int | None) -> str:
        p = phase_by_id.get(phase_id) if phase_id else None
        return f"{p['ord']}. {p['name']}" if p else ""

    def phase_file(p: dict) -> str:
        return f"{p['ord']}-{slugify(p['name'])}.md"

    # Copy files once; every page links to the same copies.
    copied: dict[int, str] = {}
    excerpts: dict[int, str] = {}
    for ev in evidence:
        if not ev["file"]:
            continue
        try:
            src = eng.abs(ev["file"])
        except ValueError:
            continue
        if not src.is_file():
            continue
        if ev["kind"] == "tool_output":
            text = strip_ansi(src.read_bytes().decode("utf-8", "replace"))
            dst = outputs / f"run-{(ev['run_id'] or ev['id']):04d}.txt"
            dst.write_text(text, encoding="utf-8")
            lines = text.strip("\n").splitlines()
            excerpt = "\n".join(lines[:EXCERPT_LINES])
            if len(lines) > EXCERPT_LINES:
                excerpt += f"\n… ({len(lines) - EXCERPT_LINES} more lines in the full output)"
            excerpts[ev["id"]] = excerpt
            copied[ev["id"]] = f"outputs/{dst.name}"
        else:
            dst = images / f"{ev['id']:04d}-{src.name}"
            shutil.copy2(src, dst)
            copied[ev["id"]] = f"images/{dst.name}"

    def block(ev: dict, prefix: str) -> str:
        kind_label = {"screenshot": "Screenshot", "text": "Text", "tool_output": "Tool output", "file": "File"}[ev["kind"]]
        title = ev["caption"] or kind_label
        item = item_by_id.get(ev["item_id"]) if ev["item_id"] else None
        tags = " · ".join(t for t in (_when(ev["time"]), host_label(ev["host_id"]), phase_label(ev["phase_id"]), item["title"] if item else "") if t)
        parts = [f"### {title}", f"*{kind_label} · {tags}*", ""]
        link = copied.get(ev["id"])
        if ev["kind"] == "screenshot" and link:
            parts.append(f"![{title.replace(']', '')}]({prefix}{link})")
        elif ev["kind"] == "file" and link:
            parts.append(f"[Attached file]({prefix}{link})")
        elif ev["kind"] == "text":
            parts.append(_fence(ev["text"] or ""))
        elif ev["kind"] == "tool_output":
            run = runs.get(ev["run_id"]) if ev["run_id"] else None
            if run:
                parts += [_fence(run["command"], "bash"), "",
                          f"Exit code {run['exit_code']} · started {_when(run['start_time'])} · finished {_when(run['end_time'])}"]
                if run["parse_summary"]:
                    parts.append(f"Parsed: {run['parse_summary']}")
                parts.append("")
            if ev["id"] in excerpts:
                parts += [_fence(excerpts[ev["id"]]), "", f"[Full output]({prefix}{link})"]
        else:
            parts.append("_File missing from the evidence folder._")
        return "\n".join(parts) + "\n"

    # Host pages
    for host in hosts:
        hid = host["id"]
        host_ev = [e for e in evidence if e["host_id"] == hid]
        md = [
            f"# {host['ip']}" + (f" — {host['hostname']}" if host["hostname"] else ""),
            "",
            _table(["Field", "Value"], [
                ["Role", ROLE_LABELS.get(host["role"], host["role"])],
                ["Operating system", host["os"]],
                ["Status", HOST_LABELS[host["status"]]],
                ["Scope check when added", host["scope_status"]],
                ["First recorded", _when(host["created_at"])],
            ]),
            "",
        ]
        if host["notes"].strip():
            md += ["## Notes", "", host["notes"].strip(), ""]
        md += ["## Services", "", _table(
            ["Port", "Protocol", "Service", "Product", "Version", "Notes"],
            [[s["port"], s["protocol"], s["name"], s["product"], s["version"], s["notes"]] for s in services if s["host_id"] == hid],
        ), ""]
        md += ["## Access", "", _table(
            ["Time", "Account", "Level", "Method", "Checklist item"],
            [[_when(a["time"]), (f"{a['domain']}\\{a['username']}" if a["domain"] else a["username"]) or "—",
              a["level"].replace("_", " "), a["method"], a["item_title"] or ""] for a in access if a["host_id"] == hid],
        ), ""]
        md += ["## Evidence", ""]
        if not host_ev:
            md.append("_No evidence tagged with this host._")
        for p in [*phases, None]:
            group = [e for e in host_ev if (e["phase_id"] == p["id"] if p else e["phase_id"] not in phase_by_id)]
            if group:
                md += [f"## {phase_label(p['id']) if p else 'No phase'}", ""] + [block(e, "../") for e in group]
        (hosts_dir / _host_file(host)).write_text("\n".join(md), encoding="utf-8")

    # Phase pages
    for p in phases:
        phase_items = [i for i in items if i["phase_id"] == p["id"]]
        phase_ev = [e for e in evidence if e["phase_id"] == p["id"]]
        md = [f"# Phase {p['ord']}: {p['name']}", "", f"Course sections: {p['sections']}", ""]
        if p["strategy_note"]:
            md += [f"Strategy note: {p['strategy_note']}", ""]
        md += ["## Checklist", "", _table(
            ["Item", "Status", "Re-check", "Mitigation lesson", "Your note"],
            [[i["title"], STATUS_LABELS[i["status"]], "yes" if i["recheck"] else "", i["mitigation"], i["note"]] for i in phase_items],
        ), ""]
        for item in [*phase_items, None]:
            group = [e for e in phase_ev if (e["item_id"] == item["id"] if item else e["item_id"] not in item_by_id)]
            if group:
                md += [f"## {item['title'] if item else 'Not tied to a checklist item'}", ""] + [block(e, "../") for e in group]
        (phases_dir / phase_file(p)).write_text("\n".join(md), encoding="utf-8")

    # Evidence with neither a host nor a phase
    loose = [e for e in evidence if e["host_id"] not in host_by_id and e["phase_id"] not in phase_by_id]
    if loose:
        (out / "unsorted.md").write_text(
            "# Evidence without a host or phase\n\n" + "\n".join(block(e, "") for e in loose), encoding="utf-8"
        )

    # Timeline
    (out / "timeline.md").write_text("\n".join([
        "# Timeline", "",
        _table(["Time", "Type", "Summary", "Host", "Phase"],
               [[_when(e["time"]), e["type"], e["summary"], host_label(e["host_id"]), phase_label(e["phase_id"])] for e in events]),
        "",
    ]), encoding="utf-8")

    # Accounts
    def secret(acc: dict) -> str:
        if not acc["secret_enc"]:
            return ""
        return eng.vault.decrypt(acc["secret_enc"]) if include_secrets else "(hidden — export again with secrets to include)"

    (out / "accounts.md").write_text("\n".join([
        "# Accounts and access", "",
        "## Accounts", "",
        _table(["Account", "Type", "Secret", "Where found", "Recorded"],
               [[f"{a['domain']}\\{a['username']}" if a["domain"] else a["username"], a["type"].replace("_", " "),
                 secret(a), a["where_found"], _when(a["created_at"])] for a in accounts]),
        "", "## Access records", "",
        _table(["Time", "Host", "Account", "Level", "Method", "Checklist item"],
               [[_when(a["time"]), host_label(a["host_id"]),
                 (f"{a['domain']}\\{a['username']}" if a["domain"] else a["username"]) or "—",
                 a["level"].replace("_", " "), a["method"], a["item_title"] or ""] for a in access]),
        "",
    ]), encoding="utf-8")

    # Index
    md = [
        f"# {info['name']} — evidence export",
        "",
        f"Exported {_when(utcnow().isoformat())}. Testing window {_when(info['start_time'])} to {_when(info['exam_end'])}; "
        f"report due {_when(info['report_deadline'])}.",
        "",
        "## Scope",
        "",
        "In scope: " + (", ".join(info["scope"]) or "_none entered_"),
        "",
        "Excluded: " + (", ".join(info["exclusions"]) or "_none_"),
        "",
        "## Hosts",
        "",
        _table(["Host", "Hostname", "Role", "Status", "Services"],
               [[f"[{h['ip']}](hosts/{_host_file(h)})", h["hostname"], ROLE_LABELS.get(h["role"], h["role"]),
                 HOST_LABELS[h["status"]], sum(1 for s in services if s["host_id"] == h["id"])] for h in hosts]),
        "",
        "## Phases",
        "",
        _table(["Phase", "Worked", "Tried, no result", "Not tried", "N/A"],
               [[f"[{p['ord']}. {p['name']}](phases/{phase_file(p)})"]
                + [sum(1 for i in items if i["phase_id"] == p["id"] and i["status"] == s)
                   for s in ("worked", "tried_no_result", "not_tried", "not_applicable")] for p in phases]),
        "",
        "## More",
        "",
        "- [Timeline](timeline.md)",
        "- [Accounts and access](accounts.md)",
    ]
    if loose:
        md.append("- [Evidence without a host or phase](unsorted.md)")
    (out / "README.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return out
