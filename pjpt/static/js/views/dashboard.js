// Dashboard: exam clock and checkpoints, progress per phase, latest activity.

import { get, patch } from '../api.js';
import {
  h, pill, fmtDuration, fmtShortDuration, fmtDateTime, fmtTime, errorToast, debounce,
  HOST_STATUS, HOST_TONE, EVENT_TONE,
} from '../dom.js';
import { store, on, now } from '../store.js';
import { clockState } from '../clock.js';

export function render(view) {
  const page = h('div', { class: 'page' });
  view.append(page);
  let data = null;
  let clockRefs = null;

  const load = debounce(async () => {
    try {
      data = await get('/dashboard');
      draw();
    } catch (err) {
      errorToast(err);
    }
  }, 250);

  function clockPanel() {
    const time = h('div', { class: 'big-clock' });
    const label = h('div', { class: 'section-label' });
    const fill = h('span', { class: 'info' });
    const sub = h('div', { class: 'small muted' });
    clockRefs = { time, label, fill, sub };
    const e = store.eng;
    return h('section', { class: 'panel span5' },
      h('div', { class: 'panel-body stack' },
        h('div', null, label, time),
        h('div', { class: 'bar' }, fill),
        sub,
        h('div', { class: 'small faint' },
          `Started ${fmtDateTime(e.start_time)} · testing ends ${fmtDateTime(e.exam_end)} · report due ${fmtDateTime(e.report_deadline)}`)));
  }

  function updateClock() {
    if (!clockRefs) return;
    const c = clockState();
    clockRefs.label.textContent = c.label;
    clockRefs.time.textContent = fmtDuration(c.remaining);
    clockRefs.time.style.color = c.stage === 'reporting' ? 'var(--warn)' : c.stage === 'over' ? 'var(--bad)' : '';
    clockRefs.fill.style.width = `${Math.min(100, (100 * c.elapsed) / c.total).toFixed(2)}%`;
    clockRefs.sub.textContent = c.stage === 'testing'
      ? `${fmtShortDuration(c.elapsed)} in · report due in ${fmtShortDuration(c.report)}`
      : c.stage === 'before' ? 'The clock starts at your start time.' : c.stage === 'reporting' ? 'Testing is over. Write the report from your evidence export.' : '';
  }

  function objectivePanel() {
    const body = [];
    if (data.pass_condition) {
      body.push(h('div', { class: 'callout ok' }, 'Pass condition met: a Domain Controller is fully compromised. Capture the evidence, then clean up.'));
    } else if (!data.dcs.length) {
      body.push(h('p', { class: 'muted' }, 'No Domain Controller identified yet. Hosts with Kerberos (88) and LDAP (389) open are marked automatically after an Nmap scan, or set the role on the host.'));
    }
    for (const dc of data.dcs) {
      body.push(h('a', { class: 'list-row', href: `#/hosts/${dc.id}` },
        h('span', { class: 'grow mono' }, dc.hostname ? `${dc.ip} · ${dc.hostname}` : dc.ip),
        pill(HOST_STATUS[dc.status], HOST_TONE[dc.status])));
    }
    return h('section', { class: 'panel span4' },
      h('div', { class: 'panel-head' }, h('h3', null, 'Objective: the Domain Controller')),
      h('div', { class: 'panel-body stack' }, body));
  }

  function statsPanel() {
    const stat = (n, label, href) => h('a', { class: 'stat', href, style: { color: 'inherit', textDecoration: 'none' } }, h('b', null, String(n)), h('span', null, label));
    const hostBits = Object.entries(HOST_STATUS).filter(([k]) => data.hosts[k]).map(([k, label]) => `${data.hosts[k]} ${label.toLowerCase()}`);
    return h('section', { class: 'panel span3' },
      h('div', { class: 'panel-body', style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '14px' } },
        stat(data.host_total, 'hosts', '#/hosts'),
        stat(data.accounts, 'accounts', '#/accounts'),
        stat(data.access_records, 'access records', '#/accounts'),
        stat(data.evidence, 'evidence items', '#/timeline'),
        h('div', { class: 'small muted', style: { gridColumn: '1 / -1' } },
          hostBits.join(' · ') || 'No hosts yet.', data.running ? ` · ${data.running} tool run(s) in progress` : '')));
  }

  function phasesPanel() {
    const rows = data.phases.map((p) => {
      const c = p.counts;
      const pct = (n) => `${p.total ? (100 * (n || 0)) / p.total : 0}%`;
      const touched = p.total - (c.not_tried || 0);
      const current = store.eng.current_phase_id === p.id;
      return h('div', {
        class: `phase-row ${p.ord === 5 ? 'pass' : ''}`, role: 'link', tabindex: 0,
        onclick: () => { location.hash = `#/methodology?phase=${p.id}`; },
        onkeydown: (e) => { if (e.key === 'Enter') location.hash = `#/methodology?phase=${p.id}`; },
      },
      h('div', { class: 'name' }, `${p.ord}. ${p.name}`, current ? h('span', { class: 'pill info', style: { marginLeft: '8px' } }, 'current') : null,
        h('small', null, p.sections)),
      h('div', { class: 'bar' },
        h('span', { class: 'ok', style: { width: pct(c.worked) } }),
        h('span', { class: 'warn', style: { width: pct(c.tried_no_result) } }),
        h('span', { class: 'na', style: { width: pct(c.not_applicable) } })),
      h('div', { class: 'small muted nowrap' }, `${touched}/${p.total} touched`),
      h('div', null, p.recheck ? pill(`Re-check ${p.recheck}`, 'warn') : null));
    });
    return h('section', { class: 'panel span12' },
      h('div', { class: 'panel-head' }, h('h3', null, 'Progress by phase'),
        h('div', { class: 'legend' },
          h('span', null, h('span', { class: 'dot ok' }), 'Worked'),
          h('span', null, h('span', { class: 'dot warn' }), 'Tried, no result'),
          h('span', null, h('span', { class: 'dot na' }), 'Not applicable'))),
      h('div', { class: 'panel-body', style: { paddingTop: '4px', paddingBottom: '4px' } }, rows));
  }

  function checkpointsPanel() {
    const e = store.eng;
    const cps = e.checkpoints || [];
    const start = Date.parse(e.start_time);
    const save = (list) => patch('/engagement', { checkpoints: list }).catch((err) => errorToast(err));
    const hour = h('input', { type: 'number', min: 0, max: 240, step: 0.5, placeholder: 'Hour', style: { width: '90px' } });
    const label = h('input', { type: 'text', placeholder: 'e.g. Foothold on a workstation' });
    const add = h('form', { class: 'row', style: { flexWrap: 'nowrap', marginTop: '10px' }, onsubmit: (ev) => {
      ev.preventDefault();
      if (!label.value.trim() || hour.value === '') return;
      save([...cps, { id: `cp${Date.now()}`, label: label.value.trim(), hour: Number(hour.value), done: false }]);
    } }, hour, label, h('button', { class: 'btn', type: 'submit' }, 'Add'));
    const rows = cps.map((cp) => {
      const at = start + cp.hour * 3600000;
      const due = !cp.done && now() >= at;
      return h('div', { class: `cp ${cp.done ? 'done' : ''} ${due ? 'due' : ''}` },
        h('input', { type: 'checkbox', checked: cp.done, 'aria-label': 'Done', onchange: (ev) => save(cps.map((x) => (x.id === cp.id ? { ...x, done: ev.target.checked } : x))) }),
        h('span', { class: 'cp-hour mono small', title: fmtDateTime(new Date(at).toISOString()) }, `h${cp.hour}`),
        h('span', { class: 'cp-label' }, cp.label, h('span', { class: 'faint small' }, `  ${fmtDateTime(new Date(at).toISOString())}`)),
        h('button', { class: 'btn ghost sm', 'aria-label': 'Remove checkpoint', onclick: () => save(cps.filter((x) => x.id !== cp.id)) }, '×'));
    });
    return h('section', { class: 'panel span5' },
      h('div', { class: 'panel-head' }, h('h3', null, 'Checkpoints')),
      h('div', { class: 'panel-body' },
        rows.length ? rows : h('p', { class: 'muted small' }, 'Set your own targets, such as a foothold by hour 12 or domain admin by hour 30. You get a reminder when each one comes due.'),
        add));
  }

  function eventsPanel() {
    return h('section', { class: 'panel span7' },
      h('div', { class: 'panel-head' }, h('h3', null, 'Latest activity'), h('a', { href: '#/timeline', class: 'small' }, 'Full timeline')),
      h('div', { class: 'panel-body', style: { paddingTop: '4px', paddingBottom: '4px' } },
        data.events.length ? data.events.map((ev) => h('div', { class: 'event' },
          h('time', null, fmtTime(ev.time)),
          h('span', { class: `dot ${EVENT_TONE[ev.type] || ''}`, style: { marginTop: '6px' } }),
          h('span', { class: 'summary' }, ev.summary))) : h('div', { class: 'empty' }, 'Nothing yet.')));
  }

  function draw() {
    if (!data) return;
    page.replaceChildren(
      h('div', { class: 'page-head' }, h('h1', null, 'Dashboard')),
      h('div', { class: 'dash' }, clockPanel(), objectivePanel(), statsPanel(), phasesPanel(), checkpointsPanel(), eventsPanel()));
    updateClock();
  }

  const offs = [
    on('tick', updateClock),
    on('changed:any', load),
    on('changed:engagement', draw),
    on('timeline', load),
  ];
  load.flush();
  return () => { load.cancel(); offs.forEach((off) => off()); };
}
