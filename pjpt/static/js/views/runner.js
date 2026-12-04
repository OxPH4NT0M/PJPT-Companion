// Tool Runner: pick a profile, confirm the exact command, run it, watch the output.

import { get, post, patch, del } from '../api.js';
import {
  h, fill, icon, pill, field, modal, confirmBox, errorToast, debounce, fmtDateTime, fmtDuration,
  verdictList, RUN_TONE,
} from '../dom.js';
import { store, on, context, hostLabel, phaseLabel, itemById, lsGet, lsSet, now } from '../store.js';
import { AnsiRenderer } from '../ansi.js';

const BUILTIN = {
  target: 'Current host, or type IPs, ranges or hostnames',
  iface: 'From Settings (exam VPN interface)',
  wordlist: 'From Settings',
  domain: 'From Settings',
  lhost: 'Your first IP from Settings',
  command: 'The whole command line, inserted as typed',
};

export function render(view, params) {
  let profiles = [];
  let runs = [];
  let parsers = {};
  let profileId = params.profile ? Number(params.profile) : lsGet('runnerProfile', null);
  let values = {};
  let commandDirty = false;
  let lastScope = null;
  let unfilled = [];
  let runId = params.run ? Number(params.run) : null;
  let currentRun = null;
  let baseBytes = 0;
  let loading = false;
  let buffered = [];
  let targetOverride = params.target || null;
  let prefill = null;
  if (params.prefill) {
    try { prefill = sessionStorage.getItem('pjpt.prefill'); sessionStorage.removeItem('pjpt.prefill'); } catch { prefill = null; }
  }

  const profileList = h('div', { class: 'profile-list' });
  const runList = h('div', { class: 'run-list' });
  const formPanel = h('section', { class: 'panel' });
  const consoleHead = h('div', { class: 'panel-head', style: { flexWrap: 'wrap' } });
  const pre = h('pre', { class: 'console', tabindex: 0, 'aria-label': 'Tool output' });
  const renderer = new AnsiRenderer(pre);
  const stdin = h('input', { type: 'text', autocomplete: 'off', placeholder: 'Type input for the running tool, such as a sudo password, and press Enter' });
  const hide = h('input', { type: 'checkbox', onchange: () => { stdin.type = hide.checked ? 'password' : 'text'; } });
  const inputRow = h('form', { class: 'console-input', onsubmit: async (e) => {
    e.preventDefault();
    if (!currentRun || currentRun.status !== 'running') return;
    try {
      await post(`/runs/${currentRun.id}/input`, { text: stdin.value, newline: true });
      stdin.value = '';
    } catch (err) { errorToast(err); }
  } }, stdin, h('label', { class: 'check' }, hide, 'Hide'), h('button', { class: 'btn sm', type: 'submit' }, 'Send'));

  view.append(h('div', { class: 'runner' },
    h('div', { class: 'runner-side' },
      h('section', { class: 'panel' },
        h('div', { class: 'panel-head' }, h('h3', null, 'Profiles'),
          h('button', { class: 'btn sm', onclick: () => editProfile(null) }, icon('plus'), 'New')),
        profileList),
      h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h3', null, 'Runs')), runList)),
    h('div', { class: 'stack' },
      formPanel,
      h('section', { class: 'panel' }, consoleHead, h('div', { class: 'console-wrap' }, pre, inputRow)))));

  // --- profiles -------------------------------------------------------------------

  async function loadProfiles(selectId) {
    try {
      [profiles, parsers] = await Promise.all([get('/profiles'), get('/parsers')]);
    } catch (e) { errorToast(e); return; }
    if (prefill) {
      const custom = profiles.find((p) => p.placeholders.length === 1 && p.placeholders[0] === 'command');
      if (custom) selectId = custom.id;
    }
    if (selectId) profileId = selectId;
    if (!profiles.some((p) => p.id === profileId)) profileId = profiles[0] ? profiles[0].id : null;
    drawProfiles();
    await selectProfile(profileId);
  }

  function drawProfiles() {
    profileList.replaceChildren(...profiles.map((p) => h('button', {
      class: `profile-item ${p.id === profileId ? 'on' : ''}`, onclick: () => selectProfile(p.id),
    }, h('b', null, p.name), h('small', { class: 'mono' }, p.command_template))));
    if (!profiles.length) profileList.append(h('div', { class: 'empty small' }, 'No profiles. Add one with New.'));
  }

  const profile = () => profiles.find((p) => p.id === profileId) || null;

  async function selectProfile(id) {
    profileId = id;
    lsSet('runnerProfile', id);
    drawProfiles();
    values = {};
    commandDirty = false;
    if (!id) { drawForm(); return; }
    await refreshPreview(true);
  }

  // --- command form ---------------------------------------------------------------

  let refs = {};

  async function refreshPreview(initial = false) {
    const p = profile();
    if (!p) return;
    try {
      const body = { profile_id: p.id, values: { ...values } };
      if (initial && targetOverride) body.values.target = targetOverride;
      if (initial && prefill && p.placeholders.includes('command')) { body.values.command = prefill; prefill = null; }
      const res = await post('/runs/preview', body);
      if (initial) {
        values = { ...res.values };
        targetOverride = null;
        drawForm();
      }
      if (!commandDirty && refs.cmd) refs.cmd.value = res.command;
      unfilled = res.unfilled;
      lastScope = res.scope;
      drawChecks();
    } catch (e) { errorToast(e); }
  }

  const schedulePreview = debounce(() => refreshPreview(false), 250);
  const scheduleScope = debounce(async () => {
    if (!refs.cmd) return;
    try {
      const res = await post('/runs/scope', { command: refs.cmd.value || ' ', target: values.target || '' });
      lastScope = res.scope;
      unfilled = (refs.cmd.value.match(/(?<!\$)\{([A-Za-z_]\w*)\}/g) || []).map((s) => s.slice(1, -1));
      drawChecks();
    } catch (e) { errorToast(e); }
  }, 300);

  function drawForm() {
    const p = profile();
    refs = {};
    if (!p) {
      formPanel.replaceChildren(h('div', { class: 'empty' }, 'Pick a profile on the left, or create one.'));
      return;
    }
    const hostOptions = h('datalist', { id: 'host-options' }, store.hosts.map((x) => h('option', { value: x.ip }, x.hostname || '')));
    const inputs = p.placeholders.map((name) => {
      const input = name === 'command'
        ? h('textarea', { class: 'mono', rows: 3, placeholder: 'Type the full command' })
        : h('input', { type: 'text', class: 'mono', list: name === 'target' ? 'host-options' : null });
      input.value = values[name] || '';
      input.addEventListener('input', () => { values[name] = input.value; commandDirty = false; schedulePreview(); });
      const wrap = field(`{${name}}`, input, BUILTIN[name] || (p.default_args[name] !== undefined ? 'Profile default' : null));
      if (name === 'command') wrap.style.gridColumn = '1 / -1';
      return wrap;
    });
    const cmd = h('textarea', { class: 'command-box', rows: 3, spellcheck: false, 'aria-label': 'Exact command' });
    cmd.addEventListener('input', () => { commandDirty = true; drawChecks(); scheduleScope(); });
    const checks = h('div', { class: 'stack', style: { gap: '8px' } });
    const runBtn = h('button', { class: 'btn primary', onclick: () => startRun(false) }, icon('play'), 'Run');
    refs = { cmd, checks, runBtn };

    formPanel.replaceChildren(
      h('div', { class: 'panel-head' },
        h('div', null, h('h2', null, p.name), p.description ? h('div', { class: 'small muted' }, p.description) : null),
        p.parser !== 'none' ? pill(`Parser: ${parsers[p.parser] ? p.parser.replace('_', ' ') : p.parser}`, 'info') : null,
        h('button', { class: 'btn ghost icon-btn', title: 'Edit profile', 'aria-label': 'Edit profile', onclick: () => editProfile(p) }, icon('edit')),
        h('button', { class: 'btn ghost icon-btn', title: 'Delete profile', 'aria-label': 'Delete profile', onclick: () => deleteProfile(p) }, icon('trash'))),
      h('div', { class: 'panel-body stack' },
        inputs.length ? h('div', { class: 'fields' }, inputs) : null,
        hostOptions,
        h('div', null,
          h('div', { class: 'row' }, h('div', { class: 'section-label' }, 'Exact command'), h('span', { class: 'spacer' }),
            h('span', { class: 'small faint', id: 'dirty-note' })),
          cmd),
        checks,
        h('div', { class: 'row' }, runBtn, h('span', { class: 'small muted' }, 'Nothing runs until you press Run. Output is saved as evidence.'))));
    drawChecks();
  }

  function drawChecks() {
    if (!refs.checks) return;
    const ctx = context();
    const hostId = matchHost(values.target) || (values.target ? null : ctx.host_id);
    const item = ctx.item_id ? itemById(ctx.item_id) : null;
    const dirty = document.getElementById('dirty-note');
    if (dirty) {
      dirty.replaceChildren(commandDirty ? h('span', null, 'Edited by hand · ',
        h('a', { href: '#', onclick: (e) => { e.preventDefault(); commandDirty = false; refreshPreview(false); } }, 'reset to template')) : '');
    }
    const scopeOk = (lastScope || []).every((v) => v.ok);
    fill(refs.checks,
      unfilled.length ? h('div', { class: 'callout' }, `Fill in ${unfilled.map((n) => `{${n}}`).join(', ')} before running.`) : null,
      h('div', null, h('div', { class: 'section-label' }, scopeOk ? 'Scope check' : 'Scope check: needs your confirmation'), verdictList(lastScope)),
      h('div', { class: 'small muted' }, 'Tagged with: ',
        [hostId ? `host ${hostLabel(hostId)}` : 'no host', phaseLabel(ctx.phase_id) ? `phase ${phaseLabel(ctx.phase_id)}` : null, item ? `item “${item.title}”` : 'no item']
          .filter(Boolean).join(' · ')));
    refs.runBtn.disabled = unfilled.length > 0;
  }

  function matchHost(target) {
    if (!target) return null;
    const t = target.trim();
    const host = store.hosts.find((x) => x.ip === t || (x.hostname && x.hostname.toLowerCase() === t.toLowerCase()));
    return host ? host.id : null;
  }

  async function startRun(confirmed) {
    const p = profile();
    if (!p || !refs.cmd) return;
    const command = refs.cmd.value.trim();
    if (!command) return;
    refs.runBtn.disabled = true;
    try {
      const run = await post('/runs', { profile_id: p.id, command, target: values.target || '', confirm_out_of_scope: confirmed });
      await loadRuns();
      selectRun(run.id);
    } catch (err) {
      if (err.status === 409 && err.detail && err.detail.code === 'out_of_scope') {
        const ok = await confirmBox({
          title: 'Not clearly in scope',
          message: 'Something in this command is outside your scope, excluded, or can\'t be verified. Exam traffic is monitored. Run it anyway?',
          ok: 'Run anyway', danger: true, details: verdictList(err.detail.verdicts),
        });
        if (ok) await startRun(true);
      } else {
        errorToast(err, 'Could not start the run');
      }
    } finally {
      if (refs.runBtn) refs.runBtn.disabled = unfilled.length > 0;
    }
  }

  // --- profile editor ---------------------------------------------------------------

  function editProfile(p) {
    const name = h('input', { type: 'text', value: p ? p.name : '' });
    const tpl = h('textarea', { class: 'mono', rows: 3, placeholder: 'tool --flag {target} -o out.txt' });
    tpl.value = p ? p.command_template : '';
    const parser = h('select', null, Object.entries(parsers).map(([k, label]) => h('option', { value: k, selected: (p ? p.parser : 'none') === k }, label)));
    const desc = h('input', { type: 'text', value: p ? p.description : '' });
    const defaults = h('textarea', { class: 'mono', rows: 3, placeholder: 'name=value, one per line' });
    defaults.value = p ? Object.entries(p.default_args).map(([k, v]) => `${k}=${v}`).join('\n') : '';
    const found = h('div', { class: 'hint' });
    const showFound = () => {
      const names = [...new Set((tpl.value.match(/(?<!\$)\{([A-Za-z_]\w*)\}/g) || []).map((s) => s.slice(1, -1)))];
      found.textContent = names.length ? `Placeholders: ${names.map((n) => `{${n}}`).join(' ')}` : 'No placeholders. Add {target} so the scope guard knows what you\'re aiming at.';
    };
    tpl.addEventListener('input', showFound);
    showFound();
    const m = modal({
      title: p ? 'Edit profile' : 'New tool profile',
      wide: true,
      body: [
        field('Name', name),
        field('Command template', tpl, 'Runs with bash inside its own run folder, so relative output files land there. {target} is filled from the current host; values are shell-quoted.'),
        found,
        h('div', { class: 'grid2' }, field('Parser', parser, 'Nmap XML adds hosts and services from any .xml file the run writes.'), field('Description', desc)),
        field('Default values', defaults, 'Optional. Built-in values: {target}, {iface}, {wordlist}, {domain}, {lhost}.'),
      ],
      actions: [
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
        h('button', { class: 'btn primary', onclick: async () => {
          const args = {};
          for (const line of defaults.value.split('\n')) {
            const i = line.indexOf('=');
            if (i > 0) args[line.slice(0, i).trim()] = line.slice(i + 1).trim();
          }
          const body = { name: name.value, command_template: tpl.value, parser: parser.value, description: desc.value, default_args: args };
          try {
            const saved = p ? await patch(`/profiles/${p.id}`, body) : await post('/profiles', body);
            m.close();
            await loadProfiles(saved.id);
          } catch (e) { errorToast(e, 'Could not save the profile'); }
        } }, 'Save profile'),
      ],
    });
  }

  async function deleteProfile(p) {
    if (!await confirmBox({ title: 'Delete this profile?', message: `"${p.name}" will be removed. Past runs keep their output.`, ok: 'Delete', danger: true })) return;
    try {
      await del(`/profiles/${p.id}`);
      await loadProfiles(null);
    } catch (e) { errorToast(e); }
  }

  // --- runs and console --------------------------------------------------------------

  async function loadRuns() {
    try { runs = await get('/runs', { limit: 60 }); } catch (e) { errorToast(e); return; }
    drawRuns();
  }

  function drawRuns() {
    runList.replaceChildren(...runs.map((r) => h('button', { class: `run-item ${r.id === runId ? 'on' : ''}`, onclick: () => selectRun(r.id) },
      h('div', { class: 'row' }, h('span', { class: `dot ${RUN_TONE[r.status]}` }), h('b', null, `#${r.id} ${r.profile_name}`)),
      h('small', { class: 'mono' }, r.command),
      h('small', null, `${fmtDateTime(r.start_time)} · ${r.status}${r.exit_code !== null && r.exit_code !== undefined ? ` (${r.exit_code})` : ''}`))));
    if (!runs.length) runList.append(h('div', { class: 'empty small' }, 'No runs yet.'));
  }

  async function selectRun(id) {
    runId = id;
    history.replaceState(null, '', `#/runner?run=${id}`);
    drawRuns();
    loading = true;
    buffered = [];
    renderer.reset();
    try {
      const [run, out] = await Promise.all([get(`/runs/${id}`), get(`/runs/${id}/output`)]);
      if (runId !== id) return;
      currentRun = run;
      if (out.truncated) renderer.write('\x1b[2m[showing the last 1 MB of output]\x1b[0m\n');
      renderer.write(out.text);
      baseBytes = out.bytes;
      for (const m of buffered) if (m.offset >= baseBytes) renderer.write(m.data);
      pre.scrollTop = pre.scrollHeight;
    } catch (e) {
      errorToast(e);
    } finally {
      loading = false;
      buffered = [];
      drawConsoleHead();
    }
  }

  function drawConsoleHead() {
    const r = currentRun;
    if (!r) {
      consoleHead.replaceChildren(h('h3', null, 'Console'), h('span', { class: 'small muted' }, 'Output from the selected run appears here.'));
      inputRow.classList.add('hidden');
      return;
    }
    const running = r.status === 'running';
    const end = r.end_time ? Date.parse(r.end_time) : now();
    const sig = (name) => post(`/runs/${r.id}/signal`, { signal: name }).catch((e) => errorToast(e));
    fill(consoleHead,
      h('div', { style: { flex: '1 1 320px', minWidth: 0 } },
        h('div', { class: 'row', style: { gap: '8px' } }, h('h3', null, `#${r.id} ${r.profile_name}`), pill(r.status, RUN_TONE[r.status]),
          r.exit_code !== null && r.exit_code !== undefined ? h('span', { class: 'small muted' }, `exit ${r.exit_code}`) : null,
          h('span', { class: 'small muted', id: 'run-duration' }, fmtDuration(end - Date.parse(r.start_time)))),
        h('div', { class: 'mono small muted', style: { marginTop: '4px', overflowWrap: 'anywhere' } }, r.command),
        r.parse_summary ? h('div', { class: 'small', style: { marginTop: '4px', color: 'var(--ok)' } }, r.parse_summary) : null),
      running ? h('div', { class: 'row' },
        h('button', { class: 'btn sm', title: 'Send Ctrl-C (SIGINT)', onclick: () => sig('int') }, icon('stop'), 'Ctrl-C'),
        h('button', { class: 'btn sm', title: 'SIGTERM', onclick: () => sig('term') }, 'Terminate'),
        h('button', { class: 'btn sm danger', title: 'SIGKILL', onclick: () => sig('kill') }, 'Kill')) : null);
    inputRow.classList.toggle('hidden', !running);
  }

  const offs = [
    on('run_output', (m) => {
      if (m.run_id !== runId) return;
      if (loading) buffered.push(m);
      else if (m.offset >= baseBytes) renderer.write(m.data);
    }),
    on('run_status', (run) => {
      const i = runs.findIndex((r) => r.id === run.id);
      if (i >= 0) runs[i] = run; else runs.unshift(run);
      drawRuns();
      if (run.id === runId) { currentRun = run; drawConsoleHead(); }
    }),
    on('changed:profiles', () => loadProfiles(profileId)),
    on('changed:engagement', () => { if (!commandDirty) schedulePreview(); else drawChecks(); }),
    on('changed:hosts', drawChecks),
    on('tick', () => {
      if (currentRun && currentRun.status === 'running') {
        const el = document.getElementById('run-duration');
        if (el) el.textContent = fmtDuration(now() - Date.parse(currentRun.start_time));
      }
    }),
  ];

  drawConsoleHead();
  loadProfiles(profileId);
  loadRuns().then(() => {
    if (runId) selectRun(runId);
    else if (runs[0]) selectRun(runs[0].id);
  });

  return () => {
    schedulePreview.cancel();
    scheduleScope.cancel();
    offs.forEach((off) => off());
  };
}
