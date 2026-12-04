// Methodology board: one column per phase, one card per checklist item.

import { get, patch, post, put, del } from '../api.js';
import {
  h, icon, pill, field, modal, confirmBox, toast, errorToast, debounce, fmtDateTime,
  ITEM_STATUS, ITEM_TONE, RUN_TONE, ACCESS_LEVEL,
} from '../dom.js';
import { store, on, refresh, context, lsGet, lsSet } from '../store.js';
import { openCapture } from '../capture.js';
import { renderMarkdown } from '../markdown.js';
import { notesList, mdOptions, pickSection, showSection } from '../notes-lib.js';

export function render(view, params) {
  let filter = lsGet('boardFilter', 'all');
  let openId = params.item ? Number(params.item) : null;
  const focusPhase = params.phase ? Number(params.phase) : null;

  const board = h('div', { class: 'board' });
  const drawer = h('aside', { class: 'drawer', 'aria-label': 'Checklist item' });
  const filterSel = h('select', { style: { width: 'auto' }, onchange: () => { filter = filterSel.value; lsSet('boardFilter', filter); draw(); } },
    h('option', { value: 'all', selected: filter === 'all' }, 'All items'),
    h('option', { value: 'open', selected: filter === 'open' }, 'Hide not applicable'),
    h('option', { value: 'todo', selected: filter === 'todo' }, 'Not tried or re-check'),
    h('option', { value: 'recheck', selected: filter === 'recheck' }, 'Re-check only'));

  view.append(
    h('div', { class: 'page', style: { paddingBottom: '12px' } },
      h('div', { class: 'page-head' },
        h('h1', null, 'Methodology'),
        h('span', { class: 'muted small' }, 'Phases follow the PEH course order. New access flags phases 1 and 3 for re-check.'),
        filterSel)),
    h('div', { class: 'board-wrap' }, board),
    drawer);

  const visible = (i) => {
    if (filter === 'open') return i.status !== 'not_applicable';
    if (filter === 'todo') return i.status === 'not_tried' || i.recheck;
    if (filter === 'recheck') return i.recheck;
    return true;
  };

  function draw() {
    const ctx = context();
    board.replaceChildren(...store.phases.map((p) => {
      const items = p.items.filter(visible);
      const touched = p.items.filter((i) => i.status !== 'not_tried').length;
      const col = h('section', { class: `column ${p.id === ctx.phase_id ? 'is-current' : ''} ${p.ord === 5 ? 'pass' : ''}`, dataset: { phase: p.id } },
        h('div', { class: 'col-head' },
          h('div', { class: 'col-title' }, h('span', { class: 'col-num' }, p.ord), h('b', null, p.name)),
          h('div', { class: 'col-sections' }, p.sections),
          h('div', { class: 'row', style: { gap: '6px' } },
            pill(`${touched}/${p.items.length}`, touched === p.items.length && p.items.length ? 'ok' : ''),
            p.ord === 5 ? pill('Pass condition', 'info') : null,
            p.recheck ? pill(`Re-check ${p.recheck}`, 'warn') : null,
            h('span', { class: 'spacer' }),
            p.recheck ? h('button', { class: 'btn sm', onclick: () => markRechecked(p) }, 'Mark re-checked') : null,
            p.id !== ctx.phase_id ? h('button', { class: 'btn ghost sm', title: 'Make this the current phase', onclick: () => setCtx({ phase_id: p.id }) }, 'Set current') : null),
          p.strategy_section_id
            ? h('button', { class: 'linkish small', title: 'Read your strategy note', onclick: () => showSection(p.strategy_section_id, `Strategy: ${p.name}`) },
              icon('book'), p.strategy_heading)
            : p.strategy_note ? h('div', { class: 'small faint' }, `Strategy: ${p.strategy_note} (not in your notes)`) : null),
        h('div', { class: 'col-cards' },
          items.map((i) => card(i, ctx)),
          items.length === 0 && p.items.length ? h('div', { class: 'small faint', style: { padding: '6px' } }, 'All items hidden by the filter.') : null,
          h('button', { class: 'card add-card', onclick: () => addItem(p) }, '+ Add item')));
      return col;
    }));
    if (focusPhase && !draw.scrolled) {
      draw.scrolled = true;
      const col = board.querySelector(`[data-phase="${focusPhase}"]`);
      if (col) col.scrollIntoView({ inline: 'center', block: 'nearest' });
    }
  }

  function card(i, ctx) {
    return h('button', {
      class: `card st-${i.status} ${i.id === openId ? 'is-open' : ''} ${i.id === ctx.item_id ? 'is-current' : ''}`,
      onclick: () => openItem(i.id),
    },
    h('div', { class: 'card-title' }, i.title),
    h('div', { class: 'card-meta' },
      h('span', { class: `dot ${ITEM_TONE[i.status]}` }), ITEM_STATUS[i.status],
      i.recheck ? pill('Re-check', 'warn') : null,
      i.id === ctx.item_id ? pill('Current', 'info') : null,
      i.evidence_count ? h('span', null, `· ${i.evidence_count} evidence`) : null,
      i.mitigation ? h('span', { title: `Mitigation: ${i.mitigation}` }, '· mitigation') : null,
      i.section_id ? h('span', { title: `Your notes: ${i.section_heading}` }, '· notes') : null));
  }

  const setCtx = (body) => put('/context', body).then(() => refresh('engagement')).catch((e) => errorToast(e));

  async function markRechecked(p) {
    try { await post(`/phases/${p.id}/rechecked`); } catch (e) { errorToast(e); }
  }

  function addItem(p) {
    const title = h('input', { type: 'text', placeholder: 'What to try' });
    const section = h('input', { type: 'text', placeholder: 'e.g. 17 or your note name' });
    const mitigation = h('input', { type: 'text', placeholder: 'Mitigation lesson (optional)' });
    const m = modal({
      title: `Add an item to ${p.ord}. ${p.name}`,
      body: [field('Title', title), h('div', { class: 'grid2' }, field('Section', section), field('Mitigation', mitigation))],
      actions: [
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
        h('button', { class: 'btn primary', onclick: async () => {
          if (!title.value.trim()) return;
          try {
            await post('/items', { phase_id: p.id, title: title.value, section: section.value, mitigation: mitigation.value });
            m.close();
          } catch (e) { errorToast(e); }
        } }, 'Add item'),
      ],
    });
  }

  // --- drawer --------------------------------------------------------------------

  let detail = null;
  let unsavedNote = null;
  const saveNote = debounce(async (id, value, stateEl) => {
    unsavedNote = null;
    try {
      await patch(`/items/${id}`, { note: value });
      stateEl.textContent = 'Saved';
    } catch (e) {
      stateEl.textContent = 'Not saved';
      errorToast(e);
    }
  }, 700);
  const flushNote = () => { if (unsavedNote) saveNote.flush(...unsavedNote); };

  async function openItem(id) {
    flushNote();
    openId = id;
    history.replaceState(null, '', `#/methodology?item=${id}`);
    draw();
    try {
      [detail] = await Promise.all([get(`/items/${id}`), notesList().catch(() => null)]);
    } catch (e) {
      errorToast(e);
      closeDrawer();
      return;
    }
    drawDrawer();
  }

  function closeDrawer() {
    flushNote();
    openId = null;
    detail = null;
    drawer.classList.remove('open');
    history.replaceState(null, '', '#/methodology');
    draw();
  }

  function drawDrawer() {
    if (!detail) return;
    const d = detail;
    const ctx = context();
    const setStatus = async (status) => {
      try { await patch(`/items/${d.id}`, { status }); } catch (e) { errorToast(e); }
    };
    const noteState = h('span', { class: 'save-state' });
    const note = h('textarea', { rows: 6, placeholder: 'What you tried, what happened, commands that worked…' });
    note.value = d.note;
    note.addEventListener('input', () => {
      noteState.textContent = 'Saving…';
      unsavedNote = [d.id, note.value, noteState];
      saveNote(...unsavedNote);
    });
    note.addEventListener('blur', flushNote);

    const mitigation = h('input', { type: 'text', value: d.mitigation, placeholder: 'None linked' });
    mitigation.addEventListener('change', () => patch(`/items/${d.id}`, { mitigation: mitigation.value }).catch(errorToast));

    drawer.replaceChildren(
      h('div', { class: 'drawer-head' },
        h('div', null,
          h('div', { class: 'small muted' }, `${d.phase.ord}. ${d.phase.name}`, d.section ? ` · section ${d.section}` : ''),
          h('h2', null, d.title)),
        h('button', { class: 'btn ghost icon-btn', title: 'Rename', 'aria-label': 'Rename item', onclick: () => rename(d) }, icon('edit')),
        h('button', { class: 'btn ghost icon-btn', 'aria-label': 'Close', onclick: closeDrawer }, icon('close'))),
      h('div', { class: 'drawer-body' },
        h('div', null,
          h('div', { class: 'section-label' }, 'Status'),
          h('div', { class: 'seg' }, Object.entries(ITEM_STATUS).map(([k, label]) => h('button', {
            class: `st-${k} ${d.status === k ? 'on' : ''}`, onclick: () => setStatus(k),
          }, h('span', { class: `dot ${ITEM_TONE[k]}` }), label)))),
        d.recheck ? h('div', { class: 'callout' }, h('span', { style: { flex: 1 } }, 'Flagged for re-check: you gained new access since this was last looked at.'),
          h('button', { class: 'btn sm', onclick: () => patch(`/items/${d.id}`, { recheck: false }).catch(errorToast) }, 'Re-checked')) : null,
        h('div', { class: 'row' },
          d.id === ctx.item_id
            ? h('span', { class: 'pill info' }, 'Current item: runs and captures are tagged with it')
            : h('button', { class: 'btn primary', onclick: () => setCtx({ item_id: d.id }) }, icon('target'), 'Make current item'),
          h('button', { class: 'btn', onclick: () => openCapture({ tags: { ...ctx, phase_id: d.phase_id, item_id: d.id } }) }, icon('camera'), 'Capture'),
          h('a', { class: 'btn', href: '#/runner', onclick: () => setCtx({ item_id: d.id }) }, icon('play'), 'Run a tool')),
        notesBlock(d),
        h('div', null, h('div', { class: 'row' }, h('div', { class: 'section-label' }, 'Your note'), h('span', { class: 'spacer' }), noteState), note),
        h('div', null, h('div', { class: 'section-label' }, 'Mitigation lesson'), mitigation,
          h('div', { class: 'hint', style: { marginTop: '4px' } }, 'The course lesson on defending against this. Useful for the remediation part of your report.')),
        h('div', null, h('div', { class: 'section-label' }, 'Strategy note for this phase'),
          h('div', { class: 'row' },
            d.strategy_section
              ? h('button', { class: 'linkish', onclick: () => showSection(d.strategy_section.id, `Strategy: ${d.phase.name}`) }, icon('book'), d.strategy_section.heading)
              : h('span', { class: 'faint small' }, d.phase.strategy_note ? `${d.phase.strategy_note} (not in your notes)` : 'None for this phase'),
            h('span', { class: 'spacer' }),
            h('button', { class: 'btn ghost sm', onclick: () => relinkStrategy(d) }, 'Change'))),
        h('div', null, h('div', { class: 'section-label' }, `Evidence (${d.evidence.length})`),
          d.evidence.length ? h('div', { class: 'list' }, d.evidence.map((e) => h('a', { class: 'list-row', href: `#/timeline?tab=evidence&item=${d.id}` },
            pill(e.kind.replace('_', ' '), e.kind === 'screenshot' ? 'violet' : ''), h('span', { class: 'grow' }, e.caption || (e.text || '').slice(0, 80)),
            h('span', { class: 'faint small nowrap' }, fmtDateTime(e.time))))) : h('div', { class: 'small faint' }, 'Nothing captured for this item yet.')),
        d.runs.length ? h('div', null, h('div', { class: 'section-label' }, `Tool runs (${d.runs.length})`),
          h('div', { class: 'list' }, d.runs.map((r) => h('a', { class: 'list-row', href: `#/runner?run=${r.id}` },
            h('span', { class: `dot ${RUN_TONE[r.status]}` }), h('span', { class: 'grow mono small' }, `#${r.id} ${r.command}`))))) : null,
        d.access.length ? h('div', null, h('div', { class: 'section-label' }, 'Access gained here'),
          h('div', { class: 'list' }, d.access.map((a) => h('div', { class: 'list-row' },
            h('span', { class: 'grow' }, `${a.hostname || a.ip} as ${ACCESS_LEVEL[a.level]}`, a.username ? ` (${a.domain ? a.domain + '\\' : ''}${a.username})` : ''))))) : null,
        h('div', { class: 'row', style: { marginTop: '8px' } },
          h('span', { class: 'faint small' }, d.updated_at ? `Updated ${fmtDateTime(d.updated_at)}` : ''),
          h('span', { class: 'spacer' }),
          h('button', { class: 'btn danger sm', onclick: () => removeItem(d) }, icon('trash'), 'Delete item'))));
    drawer.classList.add('open');
  }

  function notesBlock(d) {
    const s = d.note_section;
    const change = h('button', { class: 'btn ghost sm', onclick: () => relinkItem(d) }, s ? 'Change' : 'Link a note');
    if (!s) {
      return h('div', null, h('div', { class: 'row' }, h('div', { class: 'section-label' }, 'From your notes'), h('span', { class: 'spacer' }), change),
        h('div', { class: 'small faint' }, 'Not linked to your notes yet.'));
    }
    const body = h('div', { class: 'note-excerpt collapsed' }, renderMarkdown(s.markdown, mdOptions(s.note_id, s.line_start)));
    const toggle = h('button', { class: 'btn ghost sm', onclick: () => {
      const collapsed = body.classList.toggle('collapsed');
      toggle.textContent = collapsed ? 'Show all' : 'Show less';
    } }, 'Show all');
    return h('div', null,
      h('div', { class: 'row' }, h('div', { class: 'section-label' }, 'From your notes'), h('span', { class: 'spacer' }),
        h('a', { class: 'btn ghost sm', href: `#/notes?note=${s.note_id}&section=${s.id}` }, 'Open'), change),
      h('div', { class: 'small muted', style: { marginBottom: '6px' } }, `${s.note_title} › ${s.heading}`, d.section_manual ? '' : ' (matched automatically)'),
      body, toggle);
  }

  async function relinkItem(d) {
    const pick = await pickSection({ title: `Link “${d.title}” to your notes` });
    if (!pick) return;
    try { await put(`/items/${d.id}/note`, pick); } catch (e) { errorToast(e); }
  }

  async function relinkStrategy(d) {
    const pick = await pickSection({ title: `Strategy note for phase ${d.phase.ord}: ${d.phase.name}` });
    if (!pick) return;
    try { await put(`/phases/${d.phase.id}/strategy`, pick); reloadDrawer(); } catch (e) { errorToast(e); }
  }

  function rename(d) {
    const title = h('input', { type: 'text', value: d.title });
    const section = h('input', { type: 'text', value: d.section });
    const m = modal({
      title: 'Edit item',
      body: [field('Title', title), field('Section', section)],
      actions: [
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
        h('button', { class: 'btn primary', onclick: async () => {
          try { await patch(`/items/${d.id}`, { title: title.value, section: section.value }); m.close(); } catch (e) { errorToast(e); }
        } }, 'Save'),
      ],
    });
  }

  async function removeItem(d) {
    if (!await confirmBox({ title: 'Delete this item?', message: `"${d.title}" and its note will be removed. Evidence stays but loses its link to the item.`, ok: 'Delete', danger: true })) return;
    try {
      await del(`/items/${d.id}`);
      closeDrawer();
      toast('Item deleted.', { timeout: 2500 });
    } catch (e) { errorToast(e); }
  }

  const reloadDrawer = async () => {
    if (!openId) return;
    try {
      detail = await get(`/items/${openId}`);
      // Don't clobber a note being typed.
      const typing = drawer.contains(document.activeElement) && document.activeElement.tagName === 'TEXTAREA';
      if (!typing) drawDrawer();
    } catch { closeDrawer(); }
  };

  const onEsc = (e) => { if (e.key === 'Escape' && openId && !document.querySelector('.overlay')) closeDrawer(); };
  document.addEventListener('keydown', onEsc);
  const offs = [
    on('changed:phases', () => { draw(); reloadDrawer(); }),
    on('changed:engagement', () => { draw(); if (detail) drawDrawer(); }),
    on('changed:evidence', reloadDrawer),
    on('changed:runs', reloadDrawer),
  ];
  draw();
  if (openId) openItem(openId);
  return () => {
    flushNote();
    document.removeEventListener('keydown', onEsc);
    offs.forEach((off) => off());
    drawer.remove();
  };
}
