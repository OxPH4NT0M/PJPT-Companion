# PJPT Exam Companion

An offline helper for the PJPT testing window. It keeps you on the PEH methodology, runs the tools you choose and records their output, tracks hosts, credentials and access, and gathers the evidence you'll write the report from. No AI, no cloud, no telemetry.

It covers all four milestones of the design document:

1. **Core:** engagement setup, scope guard, exam clock, methodology board, hotkey capture.
2. **Tool runner:** run tools, parse Nmap XML into the inventory, timeline, evidence export.
3. **Navigation:** notes import and search, attack path, stuck mode.
4. **Rehearsal:** practice runs and a review of time spent per phase and where you got stuck.

The design doc also lists parsers for Responder, secretsdump and CME/nxc output. Those aren't built yet: that output is saved as evidence, but accounts from it are entered by hand.

## Run it on Kali

Python 3.11 or newer. From this folder:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/pjpt serve
```

It prints a link like `http://127.0.0.1:8765/?t=…` and opens it in your browser. Lost the tab? `.venv/bin/pjpt url` prints the link again.

Optional but recommended for captures:

```bash
sudo apt install flameshot xclip
```

### Bind the capture hotkeys (once)

Open **Settings → Capture hotkeys** in the app and run the two `xfconf-query` lines it shows (or run `.venv/bin/pjpt hotkeys`). That binds:

- **Ctrl+Alt+S**: select a screen region; it's saved as evidence.
- **Ctrl+Alt+C**: save the clipboard (text or image) as evidence.

Each capture is tagged with the current host, phase and checklist item from the top bar. Inside the app you can also press **Capture** or just paste (Ctrl+V) a screenshot or text anywhere.

## How it works

- **One engagement = one folder** under `~/pjpt-engagements/` holding `engagement.db` (SQLite), `evidence/`, `runs/` and `exports/`. Use `--home` to put it elsewhere.
- **Passphrase.** Account secrets are encrypted with a key derived from the passphrase you set when you create the engagement. It's never stored and can't be recovered.
- **Scope guard.** Hosts you add and every IP in a command are checked against your scope and exclusions. Anything out of scope, excluded or unverifiable needs an explicit confirmation. Your own IPs (Settings → Tool defaults) and loopback never warn.
- **Tool runner.** Profiles are command templates with `{placeholders}`. `{target}` fills from the current host; `{iface}`, `{wordlist}`, `{domain}`, `{lhost}` come from Settings. You always see and can edit the exact command before pressing Run. Each run gets its own folder under `runs/`, streams live into the console (Ctrl-C, terminate, kill and stdin are available), and its output is filed as evidence.
- **Parsers.** Profiles marked *Nmap XML* add hosts and open services from any `.xml` the run writes. Hosts outside scope are skipped and listed in the run summary. A host with Kerberos (88) and LDAP (389) open is marked as a Domain Controller.
- **Re-check loop.** Recording access, or moving a host to *Access gained* / *Fully compromised*, flags phases 1 and 3 for re-check. Domain admin on a DC marks it fully compromised, which is the pass condition on the dashboard.
- **Evidence export.** *Evidence and Timeline → Export evidence* writes Markdown plus images grouped by host and by phase, the timeline, and accounts (secrets masked unless you opt in).

- **Notes.** Point *Settings → Notes* (or the Notes screen) at your Markdown/Obsidian folder. Each `##` heading becomes a searchable section, and checklist items are linked to the best-matching heading automatically. Change any link from the item's panel. Your files are only read, and the index refreshes every time you open the engagement. Code blocks in notes have **Copy** and **To runner** buttons. Copy the vault into the Kali VM (or share the folder) so the app can read it there.
- **Attack path.** Drawn from your access records: you → account → host → account → … → DC. Set *Found on host* on an account you dumped from a machine you control, so the chain links up. Hosts you haven't reached are shown dashed.
- **Stuck mode** (the **Stuck** button). Lists the untried items in the current phase, items flagged for re-check, accounts you haven't tried on other hosts (mark each *worked* or *no access*), hosts you haven't touched since your last gain, and your strategy note for the phase.
- **Review.** Time per phase (it follows the current phase in the top bar, so switch it as you move on), when you first got a host, access and the DC, every time you opened stuck mode, 45-minute quiet stretches, and dead ends. Tick *Practice run* when you create a rehearsal engagement for your AD lab or the capstone machines.

The starter tool profiles are only Nmap plus a free-form *Custom command*. Add your own for the rest of your toolchain in the Tool Runner (**New**). The checklist comes from `pjpt/data/methodology.json`; edit items in the app, or change the file for future engagements.

## Security notes

The server listens on 127.0.0.1 only. Because it can run commands, every API call needs the access token from the launch link, and requests must name this machine in the Host header, so a web page open in the same browser (a target's web app, say) can't drive it.

## Development

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest
```

Frontend: plain ES modules in `pjpt/static/` with no build step and no CDN, so it works fully offline.

## License

MIT, see [LICENSE](LICENSE).
