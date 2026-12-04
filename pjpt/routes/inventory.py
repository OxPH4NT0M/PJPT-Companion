"""Hosts, services, accounts and access records."""
from __future__ import annotations

import ipaddress
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from pjpt.db import ACCESS_LEVELS, ACCOUNT_TYPES, HOST_ROLES, HOST_STATUSES
from pjpt.engagement import Engagement
from pjpt.inventory import HOST_RANK, ip_sort_key, set_host_status
from pjpt.routes import out_of_scope, require
from pjpt.state import get_eng
from pjpt.util import now_iso, parse_iso

router = APIRouter(prefix="/api")

LEVEL_LABELS = {
    "user": "user",
    "local_admin": "local admin",
    "domain_admin": "domain admin",
    "system": "SYSTEM",
    "other": "other",
}


def _one_of(value: str | None, allowed: tuple[str, ...], field: str) -> None:
    if value is not None and value not in allowed:
        raise HTTPException(422, f"{field} must be one of: {', '.join(a or '(blank)' for a in allowed)}")


# --- hosts -----------------------------------------------------------------

class HostIn(BaseModel):
    ip: str
    hostname: str = ""
    os: str = ""
    role: str = ""
    status: str = "unexplored"
    notes: str = ""
    confirm_out_of_scope: bool = False


class HostPatch(BaseModel):
    hostname: str | None = None
    os: str | None = None
    role: str | None = None
    status: str | None = None
    notes: str | None = None


@router.get("/hosts")
def list_hosts(eng: Engagement = Depends(get_eng)) -> list[dict]:
    hosts = eng.db.all(
        """SELECT h.*,
             (SELECT COUNT(*) FROM service s WHERE s.host_id = h.id) AS service_count,
             (SELECT COUNT(*) FROM access_record a WHERE a.host_id = h.id) AS access_count,
             (SELECT COUNT(*) FROM evidence e WHERE e.host_id = h.id) AS evidence_count,
             (SELECT group_concat(port, ',') FROM (SELECT port FROM service s WHERE s.host_id = h.id ORDER BY port)) AS ports
           FROM host h"""
    )
    hosts.sort(key=lambda h: ip_sort_key(h["ip"]))
    return hosts


@router.post("/hosts")
def create_host(body: HostIn, eng: Engagement = Depends(get_eng)) -> dict:
    try:
        ip = str(ipaddress.ip_address(body.ip.strip()))
    except ValueError:
        raise HTTPException(422, f"Not a valid IP address: {body.ip}") from None
    _one_of(body.role, HOST_ROLES, "role")
    _one_of(body.status, HOST_STATUSES, "status")
    existing = eng.db.one("SELECT id FROM host WHERE ip = ?", (ip,))
    if existing:
        raise HTTPException(409, {"code": "exists", "message": f"{ip} is already in the host list", "host_id": existing["id"]})
    verdict = eng.scope().check_network(ipaddress.ip_network(ip))
    if not verdict.ok and not body.confirm_out_of_scope:
        raise out_of_scope([verdict.as_dict()])
    now = now_iso()
    host_id = eng.db.insert("host", {
        "ip": ip,
        "hostname": body.hostname.strip(),
        "os": body.os.strip(),
        "role": body.role,
        "status": body.status,
        "notes": body.notes,
        "scope_status": verdict.status,
        "created_at": now,
        "updated_at": now,
    })
    note = "" if verdict.ok else f" — {verdict.status} of scope, confirmed by you"
    eng.log("host", f"Host {ip} added{note}", ref_table="host", ref_id=host_id, host_id=host_id)
    eng.changed("hosts")
    return eng.db.one("SELECT * FROM host WHERE id = ?", (host_id,)) or {}


@router.get("/hosts/{host_id}")
def host_detail(host_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    host = require(eng, "host", host_id, "Host")
    assert host is not None
    db = eng.db
    host["services"] = db.all("SELECT * FROM service WHERE host_id = ? ORDER BY protocol, port", (host_id,))
    host["access"] = db.all(
        """SELECT a.*, acc.username, acc.domain, i.title AS item_title FROM access_record a
           LEFT JOIN account acc ON acc.id = a.account_id
           LEFT JOIN checklist_item i ON i.id = a.item_id
           WHERE a.host_id = ? ORDER BY a.time DESC""",
        (host_id,),
    )
    host["evidence"] = db.all("SELECT * FROM evidence WHERE host_id = ? ORDER BY time DESC", (host_id,))
    host["runs"] = db.all(
        "SELECT id, profile_name, command, status, exit_code, start_time, parse_summary FROM tool_run"
        " WHERE host_id = ? ORDER BY id DESC",
        (host_id,),
    )
    return host


@router.patch("/hosts/{host_id}")
def update_host(host_id: int, body: HostPatch, eng: Engagement = Depends(get_eng)) -> dict:
    host = require(eng, "host", host_id, "Host")
    assert host is not None
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, exclude_none=True)
    _one_of(changes.get("role"), HOST_ROLES, "role")
    _one_of(changes.get("status"), HOST_STATUSES, "status")
    status = changes.pop("status", None)
    if changes:
        changes = {k: v.strip() if k != "notes" else v for k, v in changes.items()}
        eng.db.update("host", host_id, {**changes, "updated_at": now_iso()})
        if "role" in changes and changes["role"] != host["role"]:
            label = {"dc": "Domain Controller"}.get(changes["role"], changes["role"] or "unknown")
            eng.log("host", f"{host['ip']} role set to {label}", ref_table="host", ref_id=host_id, host_id=host_id)
    if status:
        set_host_status(eng, {**host, **changes}, status)
    eng.changed("hosts")
    return eng.db.one("SELECT * FROM host WHERE id = ?", (host_id,)) or {}


@router.delete("/hosts/{host_id}")
def delete_host(host_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    host = require(eng, "host", host_id, "Host")
    assert host is not None
    eng.db.run("UPDATE engagement SET current_host_id = NULL WHERE current_host_id = ?", (host_id,))
    eng.db.run("DELETE FROM host WHERE id = ?", (host_id,))
    eng.log("host", f"Host {host['ip']} removed")
    eng.changed("hosts", "context", "evidence")
    return {"ok": True}


# --- services --------------------------------------------------------------

class ServiceIn(BaseModel):
    port: int = Field(ge=0, le=65535)
    protocol: str = "tcp"
    name: str = ""
    product: str = ""
    version: str = ""
    notes: str = ""


class ServicePatch(BaseModel):
    name: str | None = None
    product: str | None = None
    version: str | None = None
    notes: str | None = None


@router.post("/hosts/{host_id}/services")
def add_service(host_id: int, body: ServiceIn, eng: Engagement = Depends(get_eng)) -> dict:
    host = require(eng, "host", host_id, "Host")
    assert host is not None
    _one_of(body.protocol, ("tcp", "udp"), "protocol")
    if eng.db.one("SELECT id FROM service WHERE host_id = ? AND port = ? AND protocol = ?", (host_id, body.port, body.protocol)):
        raise HTTPException(409, f"{body.port}/{body.protocol} is already listed")
    sid = eng.db.insert("service", {"host_id": host_id, **body.model_dump()})
    if host["status"] == "unexplored":
        set_host_status(eng, host, "enumerated")
    eng.changed("hosts")
    return eng.db.one("SELECT * FROM service WHERE id = ?", (sid,)) or {}


@router.patch("/services/{service_id}")
def update_service(service_id: int, body: ServicePatch, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "service", service_id, "Service")
    eng.db.update("service", service_id, body.model_dump(exclude_unset=True, exclude_none=True))
    eng.changed("hosts")
    return eng.db.one("SELECT * FROM service WHERE id = ?", (service_id,)) or {}


@router.delete("/services/{service_id}")
def delete_service(service_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "service", service_id, "Service")
    eng.db.run("DELETE FROM service WHERE id = ?", (service_id,))
    eng.changed("hosts")
    return {"ok": True}


# --- accounts --------------------------------------------------------------

class AccountIn(BaseModel):
    username: str = Field(min_length=1, max_length=200)
    domain: str = ""
    type: str = "password"
    secret: str = ""
    where_found: str = ""
    found_host_id: int | None = None
    notes: str = ""


class AccountPatch(BaseModel):
    username: str | None = Field(default=None, min_length=1, max_length=200)
    domain: str | None = None
    type: str | None = None
    secret: str | None = None
    where_found: str | None = None
    found_host_id: int | None = None
    notes: str | None = None


def _account_label(acc: dict) -> str:
    return f"{acc['domain']}\\{acc['username']}" if acc.get("domain") else acc["username"]


@router.get("/accounts")
def list_accounts(eng: Engagement = Depends(get_eng)) -> list[dict]:
    rows = eng.db.all(
        """SELECT a.id, a.username, a.domain, a.type, a.where_found, a.found_host_id, a.notes, a.created_at,
             a.secret_enc IS NOT NULL AND a.secret_enc != '' AS has_secret,
             (SELECT COUNT(*) FROM access_record r WHERE r.account_id = a.id) AS access_count
           FROM account a ORDER BY a.domain, a.username"""
    )
    for row in rows:
        row["has_secret"] = bool(row["has_secret"])
    return rows


@router.post("/accounts")
def create_account(body: AccountIn, eng: Engagement = Depends(get_eng)) -> dict:
    _one_of(body.type, ACCOUNT_TYPES, "type")
    require(eng, "host", body.found_host_id, "Host")
    acc = {
        "username": body.username.strip(),
        "domain": body.domain.strip(),
        "type": body.type,
        "secret_enc": eng.vault.encrypt(body.secret) if body.secret else None,
        "where_found": body.where_found.strip(),
        "found_host_id": body.found_host_id,
        "notes": body.notes,
        "created_at": now_iso(),
    }
    acc_id = eng.db.insert("account", acc)
    ctx = eng.context()
    eng.log(
        "account",
        f"Account {_account_label(acc)} recorded ({body.type.replace('_', ' ')})"
        + (f" from {acc['where_found']}" if acc["where_found"] else ""),
        ref_table="account", ref_id=acc_id, host_id=ctx["host_id"], phase_id=ctx["phase_id"], item_id=ctx["item_id"],
    )
    eng.changed("accounts")
    return {"id": acc_id}


@router.patch("/accounts/{account_id}")
def update_account(account_id: int, body: AccountPatch, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "account", account_id, "Account")
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, exclude_none=True)
    _one_of(changes.get("type"), ACCOUNT_TYPES, "type")
    if "found_host_id" in body.model_fields_set:
        require(eng, "host", body.found_host_id, "Host")
        changes["found_host_id"] = body.found_host_id
    if "secret" in changes:
        secret = changes.pop("secret")
        changes["secret_enc"] = eng.vault.encrypt(secret) if secret else None
    eng.db.update("account", account_id, changes)
    eng.changed("accounts")
    return {"ok": True}


@router.post("/accounts/{account_id}/reveal")
def reveal_secret(account_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    acc = require(eng, "account", account_id, "Account")
    assert acc is not None
    return {"secret": eng.vault.decrypt(acc["secret_enc"]) if acc["secret_enc"] else ""}


@router.delete("/accounts/{account_id}")
def delete_account(account_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    acc = require(eng, "account", account_id, "Account")
    assert acc is not None
    eng.db.run("DELETE FROM account WHERE id = ?", (account_id,))
    eng.log("account", f"Account {_account_label(acc)} removed")
    eng.changed("accounts")
    return {"ok": True}


# --- access records ----------------------------------------------------------

class AccessIn(BaseModel):
    host_id: int
    account_id: int | None = None
    item_id: int | None = None
    level: str = "user"
    method: str = ""
    time: str | None = None
    notes: str = ""


@router.get("/access")
def list_access(eng: Engagement = Depends(get_eng)) -> list[dict]:
    return eng.db.all(
        """SELECT a.*, h.ip, h.hostname, h.role, acc.username, acc.domain, i.title AS item_title
           FROM access_record a JOIN host h ON h.id = a.host_id
           LEFT JOIN account acc ON acc.id = a.account_id
           LEFT JOIN checklist_item i ON i.id = a.item_id
           ORDER BY a.time DESC, a.id DESC"""
    )


@router.post("/access")
def create_access(body: AccessIn, eng: Engagement = Depends(get_eng)) -> dict:
    host = require(eng, "host", body.host_id, "Host")
    acc = require(eng, "account", body.account_id, "Account")
    item = require(eng, "checklist_item", body.item_id, "Checklist item")
    assert host is not None
    _one_of(body.level, ACCESS_LEVELS, "level")
    try:
        when = parse_iso(body.time).isoformat(timespec="seconds") if body.time else now_iso()
    except ValueError:
        raise HTTPException(422, "time must be an ISO date and time") from None
    rec_id = eng.db.insert("access_record", {
        "account_id": body.account_id,
        "host_id": body.host_id,
        "item_id": body.item_id,
        "level": body.level,
        "method": body.method.strip(),
        "time": when,
        "notes": body.notes,
    })
    who = _account_label(acc) if acc else "no account"
    label = host["hostname"] or host["ip"]
    eng.log(
        "access",
        f"Access to {label} as {LEVEL_LABELS[body.level]} ({who})" + (f" via {body.method.strip()}" if body.method.strip() else ""),
        ref_table="access_record", ref_id=rec_id, host_id=host["id"],
        phase_id=item["phase_id"] if item else eng.context()["phase_id"], item_id=body.item_id,
    )
    target = "fully_compromised" if host["role"] == "dc" and body.level == "domain_admin" else "access_gained"
    if HOST_RANK[target] > HOST_RANK[host["status"]]:
        set_host_status(eng, host, target, "from access record")
    else:
        eng.flag_recheck(f"access to {label}")
    eng.changed("access", "hosts", "accounts")
    return eng.db.one("SELECT * FROM access_record WHERE id = ?", (rec_id,)) or {}


@router.delete("/access/{record_id}")
def delete_access(record_id: int, eng: Engagement = Depends(get_eng)) -> dict:
    require(eng, "access_record", record_id, "Access record")
    eng.db.run("DELETE FROM access_record WHERE id = ?", (record_id,))
    eng.changed("access", "hosts", "accounts")
    return {"ok": True}
