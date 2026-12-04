from __future__ import annotations

from pjpt.notes import parse_sections, similarity

VAULT = {
    "4. Active Directory/4.2 AD - Initial Attack Vectors.md": """> Source: [[4.2 AD - Initial Attack Vectors]]

# AD - Initial Attack Vectors

## [LLMNR Poisoning](https://example.com/llmnr)

Respond to broadcast name queries.

```bash
# not a heading: comment inside code
responder -I tun0
```

### Mitigation

Disable LLMNR and NBT-NS.

## SMB Relay

![relay](../assets/relay.png)
""",
    "4. Active Directory/4.4 AD - Post-Compromise Attacks.md": """# AD - Post-Compromise Attacks

## Pass the Hash

Reuse hashes.

## 📌 **Attack strategy for internal pentest**

* Quick wins first

## 📌 Post-Domain Compromise Actions

* Dump NTDS.dit

## Dumping NTDS.dit

Kerberoasting is elsewhere.
""",
    "assets/relay.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 16,
}


def make_vault(tmp_path):
    root = tmp_path / "vault"
    for rel, content in VAULT.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content)
    (root / ".obsidian").mkdir()
    (root / ".obsidian" / "hidden.md").write_text("# hidden")
    return root


def test_version_1_database_is_upgraded(tmp_path):
    from pjpt.db import SCHEMA, Database

    db = Database(tmp_path / "old.db")
    db.conn.executescript(SCHEMA)
    db.conn.execute("PRAGMA user_version = 1")
    db.init_schema()
    cols = {r["name"] for r in db.all("PRAGMA table_info(checklist_item)")}
    assert {"section_id", "section_manual"} <= cols
    assert db.scalar("PRAGMA user_version") == 2
    db.init_schema()  # running again is harmless


def test_sections_skip_code_comments():
    secs = parse_sections(VAULT["4. Active Directory/4.2 AD - Initial Attack Vectors.md"])
    assert [(s["level"], s["heading"]) for s in secs] == [
        (1, "AD - Initial Attack Vectors"), (2, "LLMNR Poisoning"), (3, "Mitigation"), (2, "SMB Relay"),
    ]
    llmnr = secs[1]
    assert secs[2]["line_start"] < llmnr["line_end"] <= secs[3]["line_start"]


def test_similarity():
    assert similarity("Scanning with Nmap", "Nmap scanning") == 1.0
    assert similarity("Pass the password / pass the hash", "Pass the Hash") >= 0.8
    assert similarity("Gaining root with Metasploit", "Metasploit (SMB attack)") < 0.5


def test_import_links_items_and_strategies(eng_client, tmp_path):
    c = eng_client
    root = make_vault(tmp_path)
    res = c.post("/api/notes/import", json={"notes_dir": str(root)})
    assert res.status_code == 200, res.text
    summary = res.json()
    assert summary["notes"] == 2 and summary["strategies_linked"] == 2

    phases = {p["ord"]: p for p in c.get("/api/phases").json()}
    by_title = {i["title"]: i for p in phases.values() for i in p["items"]}
    assert by_title["LLMNR poisoning"]["section_heading"] == "LLMNR Poisoning"
    assert by_title["SMB relay"]["section_heading"] == "SMB Relay"
    assert by_title["Pass the password / pass the hash"]["section_heading"] == "Pass the Hash"
    assert by_title["Dumping the NTDS.dit"]["section_heading"] == "Dumping NTDS.dit"
    assert by_title["Kerberoasting"]["section_heading"] is None
    assert phases[2]["strategy_heading"] is None  # no initial-strategy note in this vault
    assert "internal pentest" in phases[4]["strategy_heading"]
    assert "Post-Domain Compromise" in phases[5]["strategy_heading"]

    item = c.get(f"/api/items/{by_title['LLMNR poisoning']['id']}").json()
    assert "Disable LLMNR" in item["note_section"]["markdown"]
    assert "SMB Relay" not in item["note_section"]["markdown"]

    hits = c.get("/api/notes/search", params={"q": "broadcast"}).json()
    assert hits and hits[0]["heading"] == "LLMNR Poisoning"

    note_id = item["note_section"]["note_id"]
    note = c.get(f"/api/notes/{note_id}").json()
    assert note["markdown"].startswith("> Source:")
    assert c.get(f"/api/notes/{note_id}/asset", params={"src": "../assets/relay.png"}).status_code == 200
    assert c.get(f"/api/notes/{note_id}/asset", params={"src": "relay.png"}).status_code == 200
    assert c.get(f"/api/notes/{note_id}/asset", params={"src": "../../../etc/hosts"}).status_code == 404

    # A manual link survives re-import.
    smb = by_title["SMB relay"]
    c.put(f"/api/items/{smb['id']}/note", json={"section_id": by_title["LLMNR poisoning"]["section_id"]})
    c.post("/api/notes/import", json={})
    again = {i["title"]: i for p in c.get("/api/phases").json() for i in p["items"]}
    assert again["SMB relay"]["section_heading"] == "LLMNR Poisoning"
    assert again["LLMNR poisoning"]["section_id"] == by_title["LLMNR poisoning"]["section_id"]


def test_attack_path_and_stuck(eng_client):
    c = eng_client
    ws = c.post("/api/hosts", json={"ip": "10.0.0.21"}).json()
    dc = c.post("/api/hosts", json={"ip": "10.0.0.10", "role": "dc"}).json()
    other = c.post("/api/hosts", json={"ip": "10.0.0.30"}).json()
    user = c.post("/api/accounts", json={"username": "fcastle", "domain": "CORP", "where_found": "LLMNR"}).json()
    admin = c.post("/api/accounts", json={"username": "Administrator", "found_host_id": ws["id"]}).json()

    path = c.get("/api/attack-path").json()
    assert path["status"] == "open"

    c.post("/api/access", json={"host_id": ws["id"], "account_id": user["id"], "level": "local_admin"})
    c.post("/api/access", json={"host_id": dc["id"], "account_id": admin["id"], "level": "domain_admin"})
    path = c.get("/api/attack-path").json()
    assert path["status"] == "dc_compromised"
    assert path["path"] == [["start", f"a{user['id']}"], [f"a{user['id']}", f"h{ws['id']}"],
                            [f"h{ws['id']}", f"a{admin['id']}"], [f"a{admin['id']}", f"h{dc['id']}"]]
    assert path["unreached"] == [f"h{other['id']}"]

    stuck = c.post("/api/stuck").json()
    untested = {u["account"]["username"]: {h["ip"] for h in u["hosts"]} for u in stuck["untested"]}
    assert untested["fcastle"] == {"10.0.0.10", "10.0.0.30"}
    assert "Administrator" not in untested or "10.0.0.21" not in untested["Administrator"]  # found there
    c.post("/api/access-checks", json={"account_id": user["id"], "host_id": other["id"]})
    stuck = c.post("/api/stuck").json()
    untested = {u["account"]["username"]: {h["ip"] for h in u["hosts"]} for u in stuck["untested"]}
    assert untested["fcastle"] == {"10.0.0.10"}
    assert any(e["type"] == "stuck" for e in c.get("/api/timeline").json())


def test_review_counts_phase_switches(eng_client):
    c = eng_client
    phases = c.get("/api/phases").json()
    c.put("/api/context", json={"phase_id": phases[1]["id"]})
    c.put("/api/context", json={"phase_id": phases[2]["id"]})
    c.post("/api/stuck")
    review = c.get("/api/review").json()
    assert review["tracked_switches"] == 2
    assert review["stuck"] and review["stuck"][0]["phase_id"] == phases[2]["id"]
    assert sum(p["hours"] for p in review["phases"]) > 0
