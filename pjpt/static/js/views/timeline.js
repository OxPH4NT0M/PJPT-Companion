// Evidence and Timeline: everything in time order, the evidence gallery, and the export.

import { get, post, patch, del, fetchBlob } from '../api.js';
import { h, fill, icon, pill, field, modal, confirmBox, errorToast, fmtTime, fmtDay, fmtDateTime, EVENT_TONE } from '../dom.js';
import { store, on, hostLabel, phaseLabel, itemById, lsGet, lsSet } from '../store.js';
import { openCapture } from '../capture.js';

const EVENT_TYPES = {
  status: 'Checklist', host: 'Hosts', access: 'Access', account: 'Accounts', recheck: 'Re-check',
  tool_run: 'Tool runs', parse: 'Parsed output', capture: 'Captures', export: 'Exports', engagement: 'Engagement',
  phase: 'Phase', stuck: 'Stuck', notes: 'Notes',
};

export function render(view, params) {
  let tab = params.tab || lsGet('timelineTab', 'timeline');
  const filters = {
    host_id: params.host ? Number(params.host) : null,
    phase_id: params.phase ? Number(params.phase) : null,
    item_id: params.item ? Number(params.item) : null,
    type: '',
    kind: '',
  };
  const urls = new Map();
  const body = h('div', { class: 'stack' });
  const tabs = h('div', { class: 'tabs', role: 'tablist' });
  const filterBar = h('div', { class: 'filters' });

  view.append(h('div', { class: 'page' },
    h('div', { class: 'page-head' }, h('h1', null, 'Evidence and Timeline'),
      h('button', { class: 'btn', onclick: () => openCapture() }, icon('camera'), 'Capture'),
      h('button', { class: 'btn primary', onclick: exportDialog }, icon('download'), 'Export evidence')),
    tabs, filterBar, body));

  function drawTabs() {
    tabs.replaceChildren(...[['timeline', 'Timeline'], ['evidence', 'Evidence']].map(([id, label]) => h('button', {
      class: tab === id ? 'on' : '', role: 'tab', 'aria-selected': tab === id ? 'true' : 'false',
      onclick: () => { tab = id; lsSet('timelineTab', id); drawTabs(); drawFilters(); load(); },
    }, label)));
  }

  function drawFilters() {
    const sel = (key, list, empty) => {
      const s = h('select', { onchange: () => { filters[key] = key.endsWith('_id') ? (Number(s.value) || null) : s.value; load(); } },
        h('option', { value: '' }, empty), list.map(([v, label]) => h('option', { value: v, selected: String(filters[key] ?? '') === String(v) }, label)));
      return s;
    };
    const itemList = [];
    for (const p of store.phases) for (const i of p.items) itemList.push([i.id, `${p.ord} · ${i.title}`]);
    fill(filterBar,
      sel('host_id', store.hosts.map((x) => [x.id, x.hostname ? `${x.ip} · ${x.hostname}` : x.ip]), 'All hosts'),
      sel('phase_id', store.phases.map((p) => [p.id, `${p.ord}. ${p.name}`]), 'All phases'),
      tab === 'timeline'
        ? sel('type', Object.entries(EVENT_TYPES), 'All event types')
        : [sel('item_id', itemList, 'All checklist items'),
          sel('kind', [['screenshot', 'Screenshots'], ['text', 'Text'], ['tool_output', 'Tool output'], ['file', 'Files']], 'All kinds')]);
  }

  async function load() {
    try {
      if (tab === 'timeline') {
        const events = await get('/timeline', { host_id: filters.host_id, phase_id: filters.phase_id, type: filters.type, limit: 1000 });
        drawTimeline(events);
      } else {
        const items = await get('/evidence', { host_id: filters.host_id, phase_id: filters.phase_id, item_id: filters.item_id, kind: filters.kind });
        drawEvidence(items);
      }
    } catch (e) { errorToast(e); }
  }

  function tags(x) {
    return [
      x.host_id ? h('a', { href: `#/hosts/${x.host_id}` }, pill(hostLabel(x.host_id), '')) : null,
      x.phase_id ? pill(phaseLabel(x.phase_id), 'na') : null,
    ];
  }

  function drawTimeline(events) {
    if (!events.length) {
      body.replaceChildren(h('div', { class: 'panel empty' }, 'No events match these filters.'));
      return;
    }
    const out = [];
    let day = '';
    let group = null;
    for (const ev of events) {
      const d = fmtDay(ev.time);
      if (d !== day) {
        day = d;
        out.push(h('div', { class: 'day' }, d));
        group = h('div', { class: 'panel' });
        out.push(group);
      }
      const link = ev.ref_table === 'tool_run' ? `#/runner?run=${ev.ref_id}` : ev.ref_table === 'host' ? `#/hosts/${ev.ref_id}` : null;
      group.append(h('div', { class: 'tl-row' },
        h('time', { title: fmtDateTime(ev.time) }, fmtTime(ev.time)),
        h('span', null, pill(EVENT_TYPES[ev.type] || ev.type, EVENT_TONE[ev.type] || '')),
        h('span', { class: 'summary' }, link ? h('a', { href: link, style: { color: 'inherit' } }, ev.summary) : ev.summary),
        h('span', { class: 'tl-tags' }, tags(ev))));
    }
    body.replaceChildren(...out);
  }

  function drawEvidence(items) {
    if (!items.length) {
      body.replaceChildren(h('div', { class: 'panel empty' }, 'No evidence matches. Press Capture, paste a screenshot anywhere, or use the global hotkey.'));
      return;
    }
    body.replaceChildren(h('div', { class: 'ev-grid' }, items.map(evCard)));
  }

  function evCard(e) {
    let media;
    if (e.kind === 'screenshot') {
      const img = h('img', { alt: e.caption || 'Screenshot' });
      media = h('button', { class: 'ev-thumb', 'aria-label': 'Open screenshot', onclick: () => openImage(e, img.src) }, img);
      thumb(e.id).then((url) => { img.src = url; }).catch(() => { media.replaceChildren(h('span', { class: 'faint small' }, 'Image missing')); });
    } else if (e.kind === 'text') {
      media = h('pre', { class: 'ev-text' }, e.text || '');
    } else if (e.kind === 'tool_output') {
      media = h('a', { class: 'ev-text', href: `#/runner?run=${e.run_id}`, style: { display: 'block', textDecoration: 'none' } }, 'Tool output. Open the run to read it.\n\n', e.caption);
    } else {
      media = h('div', { class: 'ev-text' }, 'Attached file');
    }
    const caption = h('input', { type: 'text', value: e.caption, placeholder: 'Add a caption' });
    caption.addEventListener('change', () => patch(`/evidence/${e.id}`, { caption: caption.value }).catch(errorToast));
    const item = e.item_id ? itemById(e.item_id) : null;
    return h('article', { class: 'ev-card' }, media,
      h('div', { class: 'ev-body' },
        caption,
        h('div', { class: 'ev-tags' }, pill(e.kind.replace('_', ' '), e.kind === 'screenshot' ? 'violet' : ''), tags(e), item ? pill(item.title, 'info') : null),
        h('div', { class: 'row' }, h('span', { class: 'small faint' }, fmtDateTime(e.time)), h('span', { class: 'spacer' }),
          h('button', { class: 'btn ghost sm', onclick: () => retag(e) }, 'Tags'),
          h('button', { class: 'btn ghost sm icon-btn', 'aria-label': 'Delete evidence', onclick: () => remove(e) }, icon('trash')))));
  }

  async function thumb(id) {
    if (!urls.has(id)) urls.set(id, URL.createObjectURL(await fetchBlob(`/evidence/${id}/file`)));
    return urls.get(id);
  }

  function openImage(e, src) {
    modal({ title: e.caption || 'Screenshot', wide: true, className: 'lightbox', body: h('img', { src, alt: e.caption || 'Screenshot' }) });
  }

  async function retag(e) {
    const { tagSelects } = await import('../capture.js');
    const sel = tagSelects({ host_id: e.host_id, phase_id: e.phase_id, item_id: e.item_id });
    const m = modal({
      title: 'Change tags',
      body: h('div', { class: 'grid3' }, field('Host', sel.host), field('Phase', sel.phase), field('Checklist item', sel.item)),
      actions: [
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
        h('button', { class: 'btn primary', onclick: async () => {
          try { await patch(`/evidence/${e.id}`, sel.values()); m.close(); } catch (err) { errorToast(err); }
        } }, 'Save'),
      ],
    });
  }

  async function remove(e) {
    const msg = e.kind === 'tool_output' ? 'The run keeps its output; only this evidence entry goes.' : 'The file is deleted from the evidence folder.';
    if (!await confirmBox({ title: 'Delete this evidence?', message: msg, ok: 'Delete', danger: true })) return;
    try { await del(`/evidence/${e.id}`); } catch (err) { errorToast(err); }
  }

  function exportDialog() {
    const secrets = h('input', { type: 'checkbox' });
    const m = modal({
      title: 'Export evidence',
      body: [
        h('p', null, 'Writes a folder of Markdown and images, grouped by host and by phase, with the timeline and your accounts. It\'s the raw material for the report you write yourself.'),
        h('label', { class: 'check' }, secrets, 'Include plaintext secrets in accounts.md'),
        h('div', { class: 'hint' }, 'Leave this off unless you need the secrets in the export. The folder is not encrypted.'),
      ],
      actions: [
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
        h('button', { class: 'btn primary', onclick: async () => {
          try {
            const res = await post('/export', { include_secrets: secrets.checked });
            m.close();
            const box = modal({
              title: 'Export written',
              body: [h('p', null, `${res.files} files written to:`), h('code', { style: { userSelect: 'all', display: 'block', padding: '8px' } }, res.path),
                h('p', { class: 'muted small' }, 'Open README.md in that folder to start.')],
              actions: [h('button', { class: 'btn primary', onclick: () => box.close() }, 'Done')],
            });
          } catch (e) { errorToast(e, 'Export failed'); }
        } }, 'Export'),
      ],
    });
  }

  const offs = [
    on('timeline', () => { if (tab === 'timeline') load(); }),
    on('changed:evidence', () => { if (tab === 'evidence') load(); }),
    on('changed:hosts', drawFilters),
    on('changed:phases', drawFilters),
  ];
  drawTabs();
  drawFilters();
  load();
  return () => {
    offs.forEach((off) => off());
    for (const url of urls.values()) URL.revokeObjectURL(url);
  };
}
