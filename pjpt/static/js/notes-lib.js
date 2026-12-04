// Shared helpers for showing your notes: image loading, wikilinks, section
// previews and the "link a note" picker.

import { get, fetchBlob } from './api.js';
import { h, modal, errorToast } from './dom.js';
import { renderMarkdown } from './markdown.js';

let cache = null;

export async function notesList(force = false) {
  if (!cache || force) cache = await get('/notes');
  return cache;
}

export function invalidateNotes() {
  cache = null;
}

const assets = new Map();

export function assetLoader(noteId) {
  return (src) => {
    const key = `${noteId}|${src}`;
    if (!assets.has(key)) {
      assets.set(key, fetchBlob(`/notes/${noteId}/asset?src=${encodeURIComponent(src)}`).then((b) => URL.createObjectURL(b)));
    }
    return assets.get(key);
  };
}

export function wikiHref(target) {
  if (!cache) return null;
  const [name, heading] = target.split('#');
  const want = name.trim().toLowerCase();
  const note = cache.notes.find((n) => n.title.toLowerCase() === want || n.path.toLowerCase().replace(/\.md$/, '').endsWith(want));
  if (!note) return null;
  return `#/notes?note=${note.id}${heading ? `&heading=${encodeURIComponent(heading.trim())}` : ''}`;
}

export function sendToRunner(text) {
  try { sessionStorage.setItem('pjpt.prefill', text); } catch { /* storage blocked */ }
  location.hash = '#/runner?prefill=1';
}

export function mdOptions(noteId, lineOffset = 0) {
  return { asset: assetLoader(noteId), wikilink: wikiHref, lineOffset, onRunCommand: sendToRunner };
}

export async function renderSection(sectionId) {
  await notesList();
  const s = await get(`/sections/${sectionId}`);
  return { section: s, el: renderMarkdown(s.markdown || '_The note file could not be read. Check the notes folder in Settings._', mdOptions(s.note_id, s.line_start)) };
}

export async function showSection(sectionId, title) {
  try {
    const { section, el } = await renderSection(sectionId);
    modal({
      title: title || section.heading,
      wide: true,
      body: [
        h('div', { class: 'row small muted' }, `${section.note_title} › ${section.heading}`, h('span', { class: 'spacer' }),
          h('a', { href: `#/notes?note=${section.note_id}&section=${section.id}`, onclick: () => document.querySelector('.overlay')?.remove() }, 'Open in Notes')),
        el,
      ],
    });
  } catch (err) {
    errorToast(err, 'Could not open the note');
  }
}

/** Let the user pick a heading from their notes. Resolves to {section_id}, {auto: true} or null if cancelled. */
export function pickSection({ title, allowAuto = true }) {
  return new Promise((resolve) => {
    let sections = [];
    let done = false;
    const finish = (value) => { done = true; m.close(); resolve(value); };
    const search = h('input', { type: 'text', placeholder: 'Filter headings, e.g. kerberoast', 'aria-label': 'Filter headings' });
    const listEl = h('div', { class: 'switch-list', style: { maxHeight: '46vh' } });
    const draw = () => {
      const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
      const shown = sections.filter((s) => words.every((w) => `${s.note_title} ${s.heading}`.toLowerCase().includes(w))).slice(0, 150);
      listEl.replaceChildren(...shown.map((s) => h('div', { class: 'switch-row', role: 'option', onclick: () => finish({ section_id: s.id }) },
        h('span', { class: 'kind' }, s.level === 2 ? 'lesson' : 'part'),
        h('span', null, s.heading), h('span', { class: 'hint' }, s.note_title))));
      if (!shown.length) listEl.append(h('div', { class: 'empty' }, sections.length ? 'No heading matches.' : 'No notes imported yet. Set your notes folder in Settings.'));
    };
    search.addEventListener('input', draw);
    const m = modal({
      title,
      wide: true,
      onClose: () => { if (!done) resolve(null); },
      body: [search, listEl],
      actions: [
        allowAuto ? h('button', { class: 'btn', onclick: () => finish({ auto: true }) }, 'Match automatically') : null,
        h('button', { class: 'btn', onclick: () => finish({ section_id: null }) }, 'No note'),
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
      ].filter(Boolean),
    });
    get('/notes/sections').then((rows) => { sections = rows; draw(); }).catch(errorToast);
    search.focus();
  });
}
