// Quick switcher (Ctrl+K): jump to a screen or change the current host, phase or item.

import { put } from './api.js';
import { h, modal, errorToast } from './dom.js';
import { store } from './store.js';

const VIEWS = [
  ['dashboard', 'Dashboard'], ['methodology', 'Methodology'], ['runner', 'Tool Runner'], ['hosts', 'Hosts'],
  ['accounts', 'Accounts and Access'], ['attack', 'Attack Path'], ['timeline', 'Evidence and Timeline'], ['notes', 'Notes'],
  ['review', 'Review'], ['settings', 'Settings'],
];

function entries() {
  const setCtx = (body) => put('/context', body).catch((e) => errorToast(e));
  const list = VIEWS.map(([id, label]) => ({ kind: 'Go to', label, run: () => { location.hash = `#/${id}`; } }));
  for (const p of store.phases) list.push({ kind: 'Phase', label: `${p.ord}. ${p.name}`, hint: 'set as current phase', run: () => setCtx({ phase_id: p.id }) });
  for (const x of store.hosts) list.push({ kind: 'Host', label: x.hostname ? `${x.ip}  ${x.hostname}` : x.ip, hint: 'set as current host', run: () => setCtx({ host_id: x.id }) });
  list.push({ kind: 'Host', label: 'No current host', hint: 'clear', run: () => setCtx({ host_id: null }) });
  for (const p of store.phases) {
    for (const i of p.items) {
      list.push({
        kind: 'Item', label: i.title, hint: `phase ${p.ord} · set as current item`,
        run: () => { setCtx({ item_id: i.id }); location.hash = `#/methodology?item=${i.id}`; },
      });
    }
  }
  return list;
}

export function openSwitcher() {
  const all = entries();
  let shown = [];
  let index = 0;
  const input = h('input', { type: 'text', placeholder: 'Type a host, phase, checklist item or screen…', 'aria-label': 'Search' });
  const listEl = h('div', { class: 'switch-list', role: 'listbox' });

  const choose = (entry) => { m.close(); entry.run(); };
  const draw = () => {
    const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    shown = all.filter((e) => {
      const hay = `${e.kind} ${e.label} ${e.hint || ''}`.toLowerCase();
      return words.every((w) => hay.includes(w));
    }).slice(0, 60);
    index = Math.min(index, Math.max(0, shown.length - 1));
    listEl.replaceChildren(...shown.map((e, i) => h('div', {
      class: `switch-row ${i === index ? 'on' : ''}`, role: 'option',
      onmousemove: () => { if (index !== i) { index = i; draw(); } },
      onclick: () => choose(e),
    }, h('span', { class: 'kind' }, e.kind), h('span', null, e.label), e.hint ? h('span', { class: 'hint' }, e.hint) : null)));
    if (!shown.length) listEl.append(h('div', { class: 'empty' }, 'Nothing matches.'));
    const on = listEl.querySelector('.on');
    if (on) on.scrollIntoView({ block: 'nearest' });
  };
  input.addEventListener('input', () => { index = 0; draw(); });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); index = Math.min(shown.length - 1, index + 1); draw(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); index = Math.max(0, index - 1); draw(); }
    else if (e.key === 'Enter' && shown[index]) { e.preventDefault(); choose(shown[index]); }
  });
  const m = modal({ bare: true, className: 'switcher', body: [input, listEl] });
  draw();
  input.focus();
}
