// Notes: your imported notes as a folder tree, full-text search and a reader.

import { get, post } from '../api.js';
import { h, pill, field, toast, errorToast, debounce, fmtDateTime, ITEM_TONE } from '../dom.js';
import { on } from '../store.js';
import { renderMarkdown } from '../markdown.js';
import { notesList, invalidateNotes, mdOptions } from '../notes-lib.js';

export function render(view, params) {
  let data = null;
  let noteId = params.note ? Number(params.note) : null;
  let query = params.q || '';
  const side = h('aside', { class: 'notes-side panel' });
  const reader = h('article', { class: 'notes-reader panel' });
  view.append(h('div', { class: 'notes-layout' }, side, reader));

  const search = h('input', { type: 'search', placeholder: 'Search your notes', value: query, 'aria-label': 'Search notes' });
  const results = h('div', { class: 'notes-list' });

  async function load(force = false) {
    try {
      data = await notesList(force);
    } catch (err) { errorToast(err); return; }
    drawSide();
    if (noteId) openNote(noteId, params.section ? Number(params.section) : null, params.heading || null);
    else drawWelcome();
  }

  function importForm() {
    const folder = h('input', { type: 'text', class: 'mono', value: data.notes_dir || '', placeholder: '/home/kali/Notes/TCM - Practical Ethical Hacking' });
    const btn = h('button', { class: 'btn primary', type: 'submit' }, data.notes.length ? 'Import again' : 'Import notes');
    return h('form', { class: 'stack', onsubmit: async (e) => {
      e.preventDefault();
      btn.disabled = true;
      try {
        const res = await post('/notes/import', { notes_dir: folder.value });
        toast(`${res.notes} notes, ${res.sections} headings. Linked ${res.items_linked} checklist items and ${res.strategies_linked} strategy notes.`, { title: 'Notes imported', tone: 'ok' });
        invalidateNotes();
        await load(true);
      } catch (err) { errorToast(err, 'Import failed'); } finally { btn.disabled = false; }
    } }, field('Notes folder', folder, 'A Markdown or Obsidian folder. Your files are only read, never changed.'), h('div', { class: 'row end' }, btn));
  }

  function drawSide() {
    if (!data.notes.length) {
      side.replaceChildren(h('div', { class: 'panel-body' }, importForm()));
      return;
    }
    const folders = new Map();
    for (const n of data.notes) {
      const key = n.folder || '';
      if (!folders.has(key)) folders.set(key, []);
      folders.get(key).push(n);
    }
    const tree = h('div', { class: 'notes-list' },
      [...folders.entries()].map(([folder, notes]) => h('div', { class: 'tree-group' },
        folder ? h('div', { class: 'tree-folder' }, folder) : null,
        notes.map((n) => h('a', { class: `tree-note ${n.id === noteId ? 'on' : ''}`, href: `#/notes?note=${n.id}` }, n.title)))));
    side.replaceChildren(
      h('div', { class: 'panel-body', style: { paddingBottom: '8px' } }, search),
      query ? results : tree,
      h('details', { class: 'notes-import' },
        h('summary', null, `${data.notes.length} notes · search: ${data.search}`, data.imported_at ? ` · imported ${fmtDateTime(data.imported_at)}` : ''),
        h('div', { style: { paddingTop: '10px' } }, importForm())));
    if (query) runSearch();
  }

  const runSearch = debounce(async () => {
    if (!query.trim()) { drawSide(); return; }
    try {
      const hits = await get('/notes/search', { q: query });
      results.replaceChildren(...hits.map((r) => h('a', { class: 'search-hit', href: `#/notes?note=${r.note_id}&section=${r.id}&q=${encodeURIComponent(query)}` },
        h('div', { class: 'small faint' }, r.note_title), h('b', null, r.heading), snippet(r.snippet))));
      if (!hits.length) results.append(h('div', { class: 'empty small' }, 'No matches.'));
    } catch (err) { errorToast(err); }
  }, 200);

  search.addEventListener('input', () => {
    const had = !!query;
    query = search.value;
    if (!!query !== had) drawSide(); else runSearch();
    search.focus();
  });

  function snippet(text) {
    const el = h('div', { class: 'small muted snippet' });
    for (const [k, part] of (text || '').split(/\[\[\[|\]\]\]/).entries()) el.append(k % 2 ? h('mark', null, part) : part);
    return el;
  }

  function drawWelcome() {
    reader.replaceChildren(h('div', { class: 'empty', style: { padding: '48px 24px' } },
      h('h2', null, 'Your notes'),
      h('p', { class: 'muted', style: { marginTop: '8px' } }, data.notes.length
        ? 'Pick a note on the left or search. Checklist items open the part of your notes they link to.'
        : 'Import your notes folder to search it here and see each lesson next to its checklist item.')));
  }

  async function openNote(id, sectionId, heading) {
    noteId = id;
    side.querySelectorAll('.tree-note').forEach((a) => a.classList.toggle('on', a.getAttribute('href') === `#/notes?note=${id}`));
    let note;
    try { note = await get(`/notes/${id}`); } catch (err) {
      reader.replaceChildren(h('div', { class: 'empty' }, err.message));
      return;
    }
    const body = renderMarkdown(note.markdown, mdOptions(id, 0));
    const outline = note.sections.filter((s) => s.level === 2);
    reader.replaceChildren(
      h('header', { class: 'notes-head' },
        h('div', { class: 'small faint mono' }, note.path),
        h('h1', null, note.title),
        note.linked_items.length ? h('div', { class: 'row', style: { gap: '6px', marginTop: '8px' } }, h('span', { class: 'small muted' }, 'Checklist:'),
          note.linked_items.map((i) => h('a', { href: `#/methodology?item=${i.id}` }, pill(i.title, ITEM_TONE[i.status] || 'info')))) : null,
        outline.length > 1 ? h('select', { class: 'outline', 'aria-label': 'Jump to section', onchange: (e) => scrollToLine(Number(e.target.value)) },
          h('option', { value: '' }, 'Jump to…'), outline.map((s) => h('option', { value: s.line_start }, s.heading))) : null),
      h('div', { class: 'notes-body' }, body));
    const target = sectionId ? note.sections.find((s) => s.id === sectionId)
      : heading ? note.sections.find((s) => s.heading.toLowerCase() === heading.toLowerCase()) : null;
    if (target) scrollToLine(target.line_start, true);
    else reader.scrollTop = 0;
  }

  function scrollToLine(line, flash = false) {
    const el = reader.querySelector(`[data-line="${line}"]`);
    if (!el) return;
    el.scrollIntoView({ block: 'start' });
    if (flash) { el.classList.add('flash'); setTimeout(() => el.classList.remove('flash'), 1600); }
  }

  const off = on('changed:notes', () => { invalidateNotes(); load(true); });
  load();
  return off;
}
