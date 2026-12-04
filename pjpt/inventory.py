"""Inventory updates shared by the API and the parsers."""
from __future__ import annotations

import ipaddress

from pjpt.db import HOST_STATUSES
from pjpt.engagement import Engagement
from pjpt.util import now_iso

HOST_RANK = {status: i for i, status in enumerate(HOST_STATUSES)}
HOST_LABELS = {
    "unexplored": "Unexplored",
    "enumerated": "Enumerated",
    "access_gained": "Access gained",
    "fully_compromised": "Fully compromised",
}
DC_PORTS = {88, 389}


def ip_sort_key(ip: str) -> tuple[int, int]:
    try:
        addr = ipaddress.ip_address(ip)
        return (addr.version, int(addr))
    except ValueError:
        return (9, 0)


def set_host_status(eng: Engagement, host: dict, new_status: str, reason: str = "") -> None:
    """Change a host's status; moving up to access sends phases 1 and 3 back to re-check."""
    old = host["status"]
    if new_status == old:
        return
    eng.db.update("host", host["id"], {"status": new_status, "updated_at": now_iso()})
    label = host["hostname"] or host["ip"]
    eng.log(
        "host",
        f"{label}: {HOST_LABELS[old]} → {HOST_LABELS[new_status]}" + (f" ({reason})" if reason else ""),
        ref_table="host",
        ref_id=host["id"],
        host_id=host["id"],
    )
    if HOST_RANK[new_status] > HOST_RANK[old] and HOST_RANK[new_status] >= HOST_RANK["access_gained"]:
        eng.flag_recheck(f"{label} {HOST_LABELS[new_status].lower()}")


def ingest_hosts(eng: Engagement, hosts: list[dict], *, source: str, run_id: int | None = None) -> dict:
    """Add parsed hosts and services. Hosts outside scope are skipped, never added."""
    scope = eng.scope()
    summary = {"hosts_added": 0, "hosts_updated": 0, "services_added": 0, "skipped": [], "host_ids": []}
    now = now_iso()
    db = eng.db
    with db.tx():
        for parsed in hosts:
            ip = parsed["ip"]
            existing = db.one("SELECT * FROM host WHERE ip = ?", (ip,))
            if existing is None:
                verdict = scope.check_network(ipaddress.ip_network(ip))
                if not verdict.ok:
                    summary["skipped"].append(ip)
                    continue
                host_id = db.insert("host", {
                    "ip": ip,
                    "hostname": parsed.get("hostname", ""),
                    "os": parsed.get("os", ""),
                    "scope_status": verdict.status,
                    "created_at": now,
                    "updated_at": now,
                })
                summary["hosts_added"] += 1
            else:
                host_id = existing["id"]
                fill = {k: parsed[k] for k in ("hostname", "os") if parsed.get(k) and not existing[k]}
                if fill:
                    db.update("host", host_id, {**fill, "updated_at": now})
                summary["hosts_updated"] += 1

            for port in parsed.get("ports", []):
                current = db.one(
                    "SELECT * FROM service WHERE host_id = ? AND port = ? AND protocol = ?",
                    (host_id, port["port"], port["protocol"]),
                )
                if current is None:
                    db.insert("service", {"host_id": host_id, **port})
                    summary["services_added"] += 1
                else:
                    fill = {k: port[k] for k in ("name", "product", "version") if port.get(k) and port[k] != current[k]}
                    db.update("service", current["id"], fill)

            host = db.one("SELECT * FROM host WHERE id = ?", (host_id,))
            assert host is not None
            updates = {}
            ports = {r["port"] for r in db.all("SELECT port FROM service WHERE host_id = ?", (host_id,))}
            if not host["role"] and DC_PORTS <= ports:
                updates["role"] = "dc"
            if ports and host["status"] == "unexplored":
                updates["status"] = "enumerated"
            if updates:
                db.update("host", host_id, {**updates, "updated_at": now})
            summary["host_ids"].append(host_id)

    text = (
        f"{source}: {summary['hosts_added']} new hosts, {summary['hosts_updated']} updated, "
        f"{summary['services_added']} new services"
    )
    if summary["skipped"]:
        text += f"; skipped {len(summary['skipped'])} out-of-scope ({', '.join(summary['skipped'][:5])})"
    eng.log("parse", text, ref_table="tool_run" if run_id else None, ref_id=run_id)
    eng.changed("hosts")
    summary["text"] = text
    return summary
