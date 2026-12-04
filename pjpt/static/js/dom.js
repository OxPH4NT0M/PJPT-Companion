// Tiny DOM helpers, formatting, toasts and modals. No framework.

const PROPS = new Set(['value', 'checked', 'disabled', 'selected', 'hidden', 'readOnly', 'multiple', 'htmlFor', 'indeterminate']);

export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  if (props) {
    for (const [k, v] of Object.entries(props)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
      else if (k === 'dataset') Object.assign(el.dataset, v);
      else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
      else if (PROPS.has(k)) el[k] = v;
      else el.setAttribute(k, v === true ? '' : String(v));
    }
  }
  append(el, children);
  return el;
}

// Replace an element's children; null, false and nested arrays are handled like h().
export function fill(el, ...children) {
  el.replaceChildren();
  return append(el, children);
}

export function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : String(c));
  }
  return el;
}

const SVG_NS = 'http://www.w3.org/2000/svg';
const ICONS = {
  dashboard: 'M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 3v6h8V3z',
  board: 'M4 4h4v16H4zM10 4h4v10h-4zM16 4h4v13h-4z',
  play: 'M7 4v16l13-8z',
  server: 'M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01',
  key: 'M15 7a4 4 0 1 1-3.9 4.9L4 19v-3h3v-3h3l1.1-1.1A4 4 0 0 1 15 7zM16 9h.01',
  timeline: 'M12 3v18M7 7h5M12 12h6M7 17h5',
  settings: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z',
  camera: 'M4 8h3l2-3h6l2 3h3v11H4zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
  search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5',
  plus: 'M12 5v14M5 12h14',
  trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13',
  edit: 'M4 20h4L19 9l-4-4L4 16zM14 6l4 4',
  close: 'M6 6l12 12M18 6L6 18',
  eye: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  stop: 'M6 6h12v12H6z',
  download: 'M12 4v11M7 10l5 5 5-5M5 20h14',
  target: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  lock: 'M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3',
  graph: 'M5 6a2 2 0 1 0 0 .01M5 18a2 2 0 1 0 0 .01M19 12a2 2 0 1 0 0 .01M7 6.5l10 4.5M7 17.5l10-4.5',
  book: 'M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 21V5M8 7h7',
  help: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17h.01',
  chart: 'M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6',
  link: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1',
};

export function icon(name) {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '2');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(SVG_NS, 'path');
  path.setAttribute('d', ICONS[name] || ICONS.plus);
  svg.append(path);
  return svg;
}

export function brandMark() {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 32 32');
  svg.setAttribute('class', 'brand-mark');
  svg.innerHTML = '<rect width="32" height="32" rx="7" fill="#1b212a"/><path d="M9 23V9h7a4.5 4.5 0 0 1 0 9h-7" fill="none" stroke="#4f9cf9" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/><circle cx="23" cy="23" r="2.5" fill="#3fb97a"/>';
  return svg;
}

// --- labels ----------------------------------------------------------------

export const ITEM_STATUS = {
  not_tried: 'Not tried',
  tried_no_result: 'Tried, no result',
  worked: 'Worked',
  not_applicable: 'Not applicable',
};
export const ITEM_TONE = { not_tried: '', tried_no_result: 'warn', worked: 'ok', not_applicable: 'na' };
export const HOST_STATUS = {
  unexplored: 'Unexplored',
  enumerated: 'Enumerated',
  access_gained: 'Access gained',
  fully_compromised: 'Fully compromised',
};
export const HOST_TONE = { unexplored: '', enumerated: 'info', access_gained: 'warn', fully_compromised: 'ok' };
export const HOST_ROLE = { '': 'Unknown', dc: 'Domain Controller', server: 'Server', workstation: 'Workstation', other: 'Other' };
export const ACCOUNT_TYPE = {
  password: 'Password',
  ntlm_hash: 'NTLM hash',
  net_ntlm_hash: 'Net-NTLM hash',
  kerberos_ticket: 'Kerberos ticket',
  other: 'Other',
};
export const ACCESS_LEVEL = { user: 'User', local_admin: 'Local admin', domain_admin: 'Domain admin', system: 'SYSTEM', other: 'Other' };
export const RUN_TONE = { running: 'info', finished: 'ok', failed: 'bad', stopped: 'warn', interrupted: 'na' };
export const SCOPE_TONE = { in: 'ok', self: 'ok', unknown: 'warn', partial: 'warn', out: 'bad', excluded: 'bad', invalid: 'bad' };
export const EVENT_TONE = {
  status: 'info', host: 'violet', access: 'ok', account: 'ok', recheck: 'warn', tool_run: 'info',
  parse: 'info', capture: 'violet', export: 'na', engagement: 'na', notes: 'na', phase: 'info', stuck: 'warn',
};

export function pill(text, tone = '') {
  return h('span', { class: `pill ${tone}` }, text);
}

export function options(map, selected) {
  return Object.entries(map).map(([value, label]) => h('option', { value, selected: value === selected }, label));
}

// --- time --------------------------------------------------------------------

const pad = (n) => String(n).padStart(2, '0');

export function fmtDuration(ms) {
  const neg = ms < 0;
  let s = Math.floor(Math.abs(ms) / 1000);
  const hh = Math.floor(s / 3600); s -= hh * 3600;
  const mm = Math.floor(s / 60); s -= mm * 60;
  return `${neg ? '-' : ''}${pad(hh)}:${pad(mm)}:${pad(s)}`;
}

export function fmtShortDuration(ms) {
  const m = Math.round(Math.abs(ms) / 60000);
  if (m < 60) return `${m}m`;
  const hrs = Math.floor(m / 60);
  return `${hrs}h ${pad(m % 60)}m`;
}

export function fmtTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fmtDateTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return d.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function fmtDay(iso) {
  return new Date(iso).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' });
}

export function toLocalInput(iso) {
  const d = iso ? new Date(iso) : new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fromLocalInput(value) {
  return new Date(value).toISOString();
}

export function debounce(fn, ms) {
  let t;
  const wrapped = (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
  wrapped.flush = (...args) => { clearTimeout(t); fn(...args); };
  wrapped.cancel = () => clearTimeout(t);
  return wrapped;
}

// --- toasts ------------------------------------------------------------------

export function toast(message, { title, tone = 'info', timeout = 4500, actions = [], onClose } = {}) {
  const root = document.getElementById('toasts');
  let closed = false;
  const close = (fromAction = false) => {
    if (closed) return;
    closed = true;
    el.remove();
    if (!fromAction && onClose) onClose();
  };
  const el = h('div', { class: `toast ${tone}`, role: 'status' },
    h('div', { class: 't-head' },
      h('div', null, title ? h('div', { class: 't-title' }, title) : null, message ? h('div', null, message) : null),
      h('button', { class: 't-close', 'aria-label': 'Dismiss', onclick: () => close() }, '×')),
    actions.length ? h('div', { class: 'row' }, actions.map((a, i) => h('button', {
      class: `btn sm ${i === 0 ? 'primary' : ''}`,
      onclick: () => { close(true); a.run(); },
    }, a.label))) : null);
  root.append(el);
  if (timeout) setTimeout(() => close(), timeout);
  return { close };
}

export function errorToast(err, title = 'Something went wrong') {
  console.error(err);
  toast(err && err.message ? err.message : String(err), { title, tone: 'bad', timeout: 7000 });
}

// --- modals ------------------------------------------------------------------

let openModals = 0;
export const modalOpen = () => openModals > 0;

export function modal({ title, body, actions = [], wide = false, className = '', onClose, bare = false }) {
  const root = document.getElementById('modal-root');
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    openModals--;
    overlay.remove();
    document.removeEventListener('keydown', onKey, true);
    if (onClose) onClose();
  };
  const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } };
  const box = bare
    ? h('div', { class: `modal ${wide ? 'wide' : ''} ${className}`, role: 'dialog', 'aria-modal': 'true' }, body)
    : h('div', { class: `modal ${wide ? 'wide' : ''} ${className}`, role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
      h('div', { class: 'modal-head' }, h('h2', null, title),
        h('button', { class: 'btn ghost icon-btn', 'aria-label': 'Close', onclick: close }, icon('close'))),
      h('div', { class: 'modal-body' }, body),
      actions.length ? h('div', { class: 'modal-foot' }, actions) : null);
  const overlay = h('div', { class: 'overlay', onmousedown: (e) => { if (e.target === overlay) close(); } }, box);
  root.append(overlay);
  openModals++;
  document.addEventListener('keydown', onKey, true);
  const focusable = box.querySelector('[autofocus], input, textarea, select');
  if (focusable) setTimeout(() => focusable.focus(), 0);
  return { close, el: box };
}

export function confirmBox({ title, message, ok = 'Confirm', danger = false, details = null }) {
  return new Promise((resolve) => {
    let answered = false;
    const m = modal({
      title,
      body: [h('p', null, message), details],
      onClose: () => { if (!answered) resolve(false); },
      actions: [
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
        h('button', { class: `btn ${danger ? 'danger solid' : 'primary'}`, autofocus: true, onclick: () => { answered = true; m.close(); resolve(true); } }, ok),
      ],
    });
  });
}

export function field(label, input, hint) {
  return h('label', { class: 'field' }, h('span', null, label), input, hint ? h('div', { class: 'hint' }, hint) : null);
}

export function verdictList(verdicts) {
  if (!verdicts || !verdicts.length) return h('div', { class: 'verdict muted' }, 'No IP addresses or targets to check.');
  return h('div', { class: 'verdicts' }, verdicts.map((v) => h('div', { class: 'verdict' },
    h('span', { class: `dot ${SCOPE_TONE[v.status] || ''}` }),
    h('code', null, v.target),
    h('span', { class: 'muted' }, v.reason))));
}
