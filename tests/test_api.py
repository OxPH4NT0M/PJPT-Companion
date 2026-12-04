from __future__ import annotations

import time
from pathlib import Path

from tests.conftest import PASS

NMAP_XML = """<?xml version="1.0"?>
<nmaprun scanner="nmap">
  <host><status state="up"/><address addr="10.0.0.10" addrtype="ipv4"/>
    <hostnames><hostname name="dc01.corp.local" type="PTR"/></hostnames>
    <ports>
      <port protocol="tcp" portid="53"><state state="open"/><service name="domain"/></port>
      <port protocol="tcp" portid="88"><state state="open"/><service name="kerberos-sec" product="Microsoft Windows Kerberos" ostype="Windows"/></port>
      <port protocol="tcp" portid="389"><state state="open"/><service name="ldap" product="Microsoft Windows Active Directory LDAP" extrainfo="Domain: corp.local"/></port>
      <port protocol="tcp" portid="3389"><state state="filtered"/><service name="ms-wbt-server"/></port>
    </ports>
  </host>
  <host><status state="up"/><address addr="10.0.5.9" addrtype="ipv4"/><ports/></host>
  <host><status state="down"/><address addr="10.0.0.11" addrtype="ipv4"/></host>
</nmaprun>
"""


def wait_for_run(client, run_id, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_token_and_host_are_required(client):
    assert client.get("/api/status", headers={"X-PJPT-Token": "nope"}).status_code == 401
    assert client.get("/api/status", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/status").json()["open"] is False


def test_create_reopen_and_wrong_passphrase(eng_client):
    c = eng_client
    status = c.get("/api/status").json()
    assert status["open"] and status["engagement"]["name"] == "Lab dry run"
    assert status["engagement"]["exam_end"].startswith("2026-11-24T08:00")
    assert status["engagement"]["report_deadline"].startswith("2026-11-26T08:00")
    folder = status["engagement"]["folder"]
    assert c.post("/api/engagements/close").status_code == 200
    assert c.post("/api/engagements/open", json={"folder": folder, "passphrase": "wrong one!"}).status_code == 403
    assert c.post("/api/engagements/open", json={"folder": folder, "passphrase": PASS}).status_code == 200


def test_phases_are_seeded_and_status_changes_are_logged(eng_client):
    c = eng_client
    phases = c.get("/api/phases").json()
    assert [p["ord"] for p in phases] == list(range(7))
    item = phases[2]["items"][0]
    res = c.patch(f"/api/items/{item['id']}", json={"status": "worked", "note": "got a shell"})
    assert res.json()["status"] == "worked"
    assert c.patch(f"/api/items/{item['id']}", json={"status": "bogus"}).status_code == 422
    events = c.get("/api/timeline").json()
    assert any(e["type"] == "status" and "Worked" in e["summary"] for e in events)


def test_scope_guard_on_hosts(eng_client):
    c = eng_client
    assert c.post("/api/hosts", json={"ip": "10.0.0.5"}).status_code == 200
    res = c.post("/api/hosts", json={"ip": "10.0.9.5"})
    assert res.status_code == 409 and res.json()["detail"]["code"] == "out_of_scope"
    res = c.post("/api/hosts", json={"ip": "10.0.0.1"})
    assert res.json()["detail"]["verdicts"][0]["status"] == "excluded"
    res = c.post("/api/hosts", json={"ip": "10.0.9.5", "confirm_out_of_scope": True})
    assert res.status_code == 200 and res.json()["scope_status"] == "out"
    assert c.post("/api/hosts", json={"ip": "10.0.0.5"}).status_code == 409


def test_access_record_flags_recheck_and_dc_compromise(eng_client):
    c = eng_client
    dc = c.post("/api/hosts", json={"ip": "10.0.0.10", "role": "dc"}).json()
    acc = c.post("/api/accounts", json={"username": "fcastle", "domain": "CORP", "secret": "Password1"}).json()
    assert "secret" not in c.get("/api/accounts").json()[0]
    assert c.post(f"/api/accounts/{acc['id']}/reveal").json()["secret"] == "Password1"
    c.post("/api/access", json={"host_id": dc["id"], "account_id": acc["id"], "level": "domain_admin", "method": "lab"})
    assert c.get(f"/api/hosts/{dc['id']}").json()["status"] == "fully_compromised"
    phases = c.get("/api/phases").json()
    assert phases[1]["recheck"] > 0 and phases[3]["recheck"] > 0 and phases[2]["recheck"] == 0
    assert c.get("/api/dashboard").json()["pass_condition"] is True
    c.post(f"/api/phases/{phases[1]['id']}/rechecked")
    assert c.get("/api/phases").json()[1]["recheck"] == 0


def test_secrets_are_encrypted_on_disk(eng_client):
    c = eng_client
    c.post("/api/accounts", json={"username": "svc", "secret": "SuperSecret123"})
    folder = Path(c.get("/api/engagement").json()["folder"])
    assert b"SuperSecret123" not in (folder / "engagement.db").read_bytes()


def test_run_preview_scope_and_output(eng_client):
    c = eng_client
    profiles = {p["name"]: p for p in c.get("/api/profiles").json()}
    custom = profiles["Custom command"]
    prev = c.post("/api/runs/preview", json={"profile_id": custom["id"], "values": {"command": "echo hi 10.0.9.9"}}).json()
    assert prev["command"] == "echo hi 10.0.9.9" and prev["scope_ok"] is False

    res = c.post("/api/runs", json={"profile_id": custom["id"], "command": "echo hi 10.0.9.9"})
    assert res.status_code == 409
    assert c.post("/api/runs", json={"command": "echo {target}"}).status_code == 422

    run = c.post("/api/runs", json={"profile_id": custom["id"], "command": "echo hello-from-run; exit 3"}).json()
    run = wait_for_run(c, run["id"])
    assert run["status"] == "failed" and run["exit_code"] == 3
    assert "hello-from-run" in c.get(f"/api/runs/{run['id']}/output").json()["text"]
    evidence = c.get("/api/evidence", params={"kind": "tool_output"}).json()
    assert evidence and evidence[0]["run_id"] == run["id"]


def test_stop_a_running_tool(eng_client):
    c = eng_client
    run = c.post("/api/runs", json={"command": "echo started; sleep 30"}).json()
    time.sleep(0.3)
    assert c.post(f"/api/runs/{run['id']}/signal", json={"signal": "int"}).json()["ok"]
    assert wait_for_run(c, run["id"])["status"] == "stopped"


def test_nmap_parser_fills_inventory(eng_client):
    c = eng_client
    profile = next(p for p in c.get("/api/profiles").json() if p["parser"] == "nmap_xml")
    folder = Path(c.get("/api/engagement").json()["folder"])
    xml = folder / "fixture.xml"
    xml.write_text(NMAP_XML)
    run = c.post("/api/runs", json={"profile_id": profile["id"], "command": f"cp '{xml}' scan.xml"}).json()
    run = wait_for_run(c, run["id"])
    assert run["status"] == "finished", run
    hosts = c.get("/api/hosts").json()
    assert [h["ip"] for h in hosts] == ["10.0.0.10"]  # 10.0.5.9 is out of scope, 10.0.0.11 is down
    dc = hosts[0]
    assert dc["role"] == "dc" and dc["status"] == "enumerated" and dc["hostname"] == "dc01.corp.local"
    assert dc["ports"] == "53,88,389"
    assert "skipped 1 out-of-scope" in c.get(f"/api/runs/{run['id']}").json()["parse_summary"]


def test_capture_and_export(eng_client):
    c = eng_client
    host = c.post("/api/hosts", json={"ip": "10.0.0.20", "hostname": "ws01"}).json()
    c.put("/api/context", json={"host_id": host["id"]})
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    shot = c.post("/api/evidence/raw", params={"caption": "whoami"}, content=png).json()
    assert shot["host_id"] == host["id"] and shot["file"].endswith(".png")
    assert c.post("/api/evidence/raw", content=b"not an image").status_code == 422
    c.post("/api/evidence/text", json={"text": "uid=0(root)", "caption": "root"})
    c.post("/api/accounts", json={"username": "fcastle", "secret": "Password1"})

    out = Path(c.post("/api/export", json={}).json()["path"])
    assert (out / "README.md").exists()
    host_page = (out / "hosts" / "10.0.0.20.md").read_text()
    assert "whoami" in host_page and "uid=0(root)" in host_page
    assert "Password1" not in (out / "accounts.md").read_text()
    out2 = Path(c.post("/api/export", json={"include_secrets": True}).json()["path"])
    assert "Password1" in (out2 / "accounts.md").read_text()
