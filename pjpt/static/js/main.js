// App entry: boot, the shell (top bar + sidebar), routing and live updates.

import { token, get, put, connect } from './api.js';
import { h, icon, brandMark, fmtDuration, fmtShortDuration, errorToast, modalOpen } from './dom.js';
import { store, on, emit, refresh, loadAll, context } from './store.js';
import { clockState } from './clock.js';
import { openCapture } from './capture.js';
import { openSwitcher } from './switcher.js';
import { openStuck } from './stuck.js';
import { startReminders } from './reminders.js';
import { renderSetup, renderNoToken } from './views/setup.js';
import * as dashboard from './views/dashboard.js';
import * as methodology from './views/methodology.js';
import * as runner from './views/runner.js';
import * as hosts from './views/hosts.js';
import * as accounts from './views/accounts.js';
import * as timeline from './views/timeline.js';
import * as settings from './views/settings.js';
import * as attack from './views/attack.js';
import * as notes from './views/notes.js';
import * as review from './views/review.js';

const app = document.getElementById('app');

const ROUTES = {
  dashboard: { label: 'Dashboard', icon: 'dashboard', view: dashboard },
  methodology: { label: 'Methodology', icon: 'board', view: methodology },
  runner: { label: 'Tool Runner', icon: 'play', view: runner },
  hosts: { label: 'Hosts', icon: 'server', view: hosts },
  accounts: { label: 'Accounts and Access', icon: 'key', view: accounts },
  attack: { label: 'Attack Path', icon: 'graph', view: attack },
  timeline: { label: 'Evidence and Timeline', icon: 'timeline', view: timeline },
  notes: { label: 'Notes', icon: 'book', view: notes },
  review: { label: 'Review', icon: 'chart', view: review },
  settings: { label: 'Settings', icon: 'settings', view: settings },
};

let cleanup = null;
let viewEl = null;
let started = false;

async function boot() {
  if (!token) return renderNoToken(app);
  let status;
  try {
    status = await get('/status');
  } catch (err) {
    if (err.status === 401) return renderNoToken(app, true);
    app.replaceChildren(h('div', { class: 'boot' }, err.message));
    return;
  }
  store.serverOffset = Date.parse(status.server_time) - Date.now();
  if (!status.open) {
    renderSetup(app, status, startApp);
    return;
  }
  await startApp();
}

async function startApp() {
  await loadAll();
  renderShell();
  if (!started) {
    started = true;
    connect(onMessage, (up) => { store.connected = up; emit('ws', up); if (up) resync(); });
    startReminders();
    window.addEventListener('hashchange', route);
    document.addEventListener('keydown', onKey);
    document.addEventListener('paste', onGlobalPaste);
    setInterval(tick, 1000);
  }
  route();
}

function resync() {
  if (!store.eng) return;
  ['engagement', 'phases', 'hosts'].forEach(refresh);
}

function onMessage(msg) {
  if (msg.type === 'changed') {
    for (const what of msg.what) {
      if (what === 'context' || what === 'engagement') refresh('engagement');
      else if (what === 'phases' || what === 'hosts') refresh(what);
      else { emit(`changed:${what}`); emit('changed:any', what); }
    }
  } else if (msg.type === 'timeline') {
    emit('timeline', msg.event);
  } else if (msg.type === 'run_output') {
    emit('run_output', msg);
  } else if (msg.type === 'run_status') {
    emit('run_status', msg.run);
  }
}

// --- shell -----------------------------------------------------------------------

let topRefs = {};

function renderShell() {
  const clock = h('div', { class: 'clock' },
    h('span', { class: 'clock-label' }), h('span', { class: 'clock-time' }), h('span', { class: 'clock-sub' }));
  const phaseSel = h('select', { 'aria-label': 'Current phase', onchange: () => setCtx({ phase_id: Number(phaseSel.value) || null }) });
  const hostSel = h('select', { 'aria-label': 'Current host', onchange: () => setCtx({ host_id: Number(hostSel.value) || null }) });
  const itemEl = h('a', { class: 'ctx-item', href: '#/methodology' });
  const wsDot = h('span', { class: 'ws-dot', title: 'Live connection' });
  topRefs = { clock, phaseSel, hostSel, itemEl, wsDot };

  const navLinks = Object.entries(ROUTES).map(([id, r]) => h('a', { href: `#/${id}`, dataset: { route: id } }, icon(r.icon), h('span', { class: 'label' }, r.label)));
  viewEl = h('main', { class: 'view', id: 'view' });

  app.replaceChildren(h('div', { class: 'shell' },
    h('header', { class: 'topbar' },
      h('div', { class: 'brand' }, brandMark(),
        h('div', null, h('div', { class: 'brand-name' }, 'PJPT Companion', store.eng.practice ? h('span', { class: 'pill violet', style: { marginLeft: '8px' } }, 'Practice') : null),
          h('div', { class: 'brand-eng', title: store.eng.folder }, store.eng.name))),
      clock,
      h('div', { class: 'ctx' },
        h('span', { class: 'ctx-label' }, 'Phase'), phaseSel,
        h('span', { class: 'ctx-label' }, 'Host'), hostSel,
        itemEl),
      h('div', { class: 'top-actions' },
        h('button', { class: 'btn', title: 'Tool Runner', onclick: () => { location.hash = '#/runner'; } }, icon('play'), 'Run'),
        h('button', { class: 'btn', title: 'Capture evidence (or paste anywhere)', onclick: () => openCapture() }, icon('camera'), 'Capture'),
        h('button', { class: 'btn', title: 'What is left to try right now', onclick: openStuck }, icon('help'), 'Stuck'),
        h('button', { class: 'btn ghost icon-btn', title: 'Quick switch (Ctrl+K)', 'aria-label': 'Quick switch', onclick: openSwitcher }, icon('search')),
        wsDot)),
    h('nav', { class: 'sidebar nav', 'aria-label': 'Main' }, navLinks,
      h('div', { class: 'sidebar-foot' },
        h('div', null, h('kbd', null, 'Ctrl'), ' ', h('kbd', null, 'K'), ' quick switch'),
        h('div', null, h('kbd', null, 'Ctrl'), ' ', h('kbd', null, 'V'), ' paste evidence'))),
    viewEl));

  fillContext();
  tick();
  on('changed:engagement', fillContext);
  on('changed:phases', fillContext);
  on('changed:hosts', fillContext);
  on('ws', (up) => wsDot.classList.toggle('on', up));
  wsDot.classList.toggle('on', store.connected);
}

function setCtx(body) {
  put('/context', body).then(() => refresh('engagement')).catch((e) => errorToast(e));
}

function fillContext() {
  if (!topRefs.phaseSel) return;
  const ctx = context();
  topRefs.phaseSel.replaceChildren(...store.phases.map((p) => h('option', { value: p.id, selected: p.id === ctx.phase_id }, `${p.ord}. ${p.name}`)));
  topRefs.hostSel.replaceChildren(h('option', { value: '' }, 'None'),
    ...store.hosts.map((x) => h('option', { value: x.id, selected: x.id === ctx.host_id }, x.hostname ? `${x.ip} · ${x.hostname}` : x.ip)));
  let item = null;
  for (const p of store.phases) item = item || p.items.find((i) => i.id === ctx.item_id);
  topRefs.itemEl.replaceChildren(item ? h('span', null, 'Item: ', h('b', null, item.title)) : h('span', { class: 'faint' }, 'No current item'));
  topRefs.itemEl.href = item ? `#/methodology?item=${item.id}` : '#/methodology';
}

function tick() {
  emit('tick');
  if (!topRefs.clock || !store.eng) return;
  const c = clockState();
  const [label, time, sub] = topRefs.clock.children;
  topRefs.clock.className = `clock stage-${c.stage}${c.stage === 'testing' && c.remaining < 6 * 3600000 ? ' low' : ''}`;
  label.textContent = c.label;
  time.textContent = fmtDuration(c.remaining);
  sub.textContent = c.stage === 'testing' || c.stage === 'before' ? `report due in ${fmtShortDuration(c.report)}` : c.stage === 'reporting' ? 'testing window closed' : '';
}

// --- routing -------------------------------------------------------------------

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, '') || 'dashboard';
  const [path, qs] = raw.split('?');
  const [name, id] = path.split('/');
  const params = Object.fromEntries(new URLSearchParams(qs || ''));
  if (id) params.id = id;
  return { name: ROUTES[name] ? name : 'dashboard', params };
}

function route() {
  if (!viewEl) return;
  const { name, params } = parseHash();
  if (cleanup) { try { cleanup(); } catch (e) { console.error(e); } }
  cleanup = null;
  viewEl.replaceChildren();
  viewEl.scrollTop = 0;
  document.querySelectorAll('.nav a').forEach((a) => a.classList.toggle('active', a.dataset.route === name));
  document.title = `${ROUTES[name].label} · PJPT Companion`;
  try {
    cleanup = ROUTES[name].view.render(viewEl, params) || null;
  } catch (err) {
    errorToast(err, 'This screen failed to load');
  }
}

// --- keyboard and paste --------------------------------------------------------------

function onKey(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    if (!modalOpen()) openSwitcher();
  }
}

function isEditable(el) {
  return el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable);
}

function onGlobalPaste(e) {
  if (!store.eng || modalOpen() || isEditable(document.activeElement)) return;
  const file = [...(e.clipboardData?.files || [])].find((f) => f.type.startsWith('image/'));
  const text = e.clipboardData?.getData('text/plain') || '';
  if (file) { e.preventDefault(); openCapture({ file }); }
  else if (text.trim()) { e.preventDefault(); openCapture({ text }); }
}

boot();
