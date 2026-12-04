// Stuck mode: one button that lists what's left to try right now.

import { post, put } from './api.js';
import { h, modal, errorToast, fmtDateTime, fmtTime } from './dom.js';
import { refresh } from './store.js';
import { notesList, mdOptions, pickSection } from './notes-lib.js';
import { renderMarkdown } from './markdown.js';

export async function openStuck() {
  let data;
  try {
    await notesList().catch(() => null);
    data = await post('/stuck');
  } catch (err) {
    errorToast(err, 'Could not open stuck mode');
    return;
  }
  const p = data.phase;
  const go = (hash) => { m.close(); location.hash = hash; };
  const setItem = async (id) => {
    try { await put('/context', { item_id: id }); refresh('engagement'); go(`#/methodology?item=${id}`); } catch (e) { errorToast(e); }
  };

  const section = (title, hint, body) => h('section', { class: 'stuck-section' },
    h('div', { class: 'section-label' }, title), hint ? h('div', { class: 'hint', style: { marginBottom: '8px' } }, hint) : null, body);

  const untried = data.untried.length
    ? h('div', { class: 'list' }, data.untried.map((i) => h('div', { class: 'list-row' },
      h('span', { class: 'grow' }, i.title), h('button', { class: 'btn sm', onclick: () => setItem(i.id) }, 'Work on this'))))
    : h('div', { class: 'small faint' }, 'Everything in this phase has been tried.');

  const recheck = data.recheck.length
    ? h('div', { class: 'list' }, data.recheck.map((i) => h('a', { class: 'list-row', href: `#/methodology?item=${i.id}`, onclick: () => m.close() },
      h('span', { class: 'grow' }, i.title), h('span', { class: 'faint small nowrap' }, `phase ${i.phase_ord}`))))
    : null;

  const untested = h('div', { class: 'list' });
  const drawUntested = () => {
    untested.replaceChildren();
    for (const group of data.untested) {
      if (!group.hosts.length) continue;
      untested.append(h('div', { class: 'list-row', style: { flexWrap: 'wrap', alignItems: 'flex-start' } },
        h('b', { class: 'mono', style: { width: '100%' } }, group.account.label),
        group.hosts.map((host) => h('span', { class: 'chip' },
          h('span', { class: 'mono' }, host.hostname ? `${host.ip} ${host.hostname}` : host.ip, host.role === 'dc' ? ' (DC)' : ''),
          h('button', { class: 'chip-btn', title: 'It worked: record access', onclick: () => go(`#/accounts?host=${host.id}`) }, 'worked'),
          h('button', { class: 'chip-btn', title: 'Tried it, no access', onclick: async () => {
            try {
              await post('/access-checks', { account_id: group.account.id, host_id: host.id, result: 'no_access' });
              group.hosts = group.hosts.filter((x) => x.id !== host.id);
              drawUntested();
            } catch (e) { errorToast(e); }
          } }, 'no access')))));
    }
    if (!untested.children.length) untested.append(h('div', { class: 'small faint' }, 'Every account you hold has been tried on every in-scope host.'));
  };
  drawUntested();

  const stale = data.last_gain
    ? (data.stale_hosts.length
      ? h('div', { class: 'list' }, data.stale_hosts.map((x) => h('a', { class: 'list-row', href: `#/hosts/${x.id}`, onclick: () => m.close() },
        h('span', { class: 'grow mono' }, x.hostname ? `${x.ip} ${x.hostname}` : x.ip),
        h('span', { class: 'faint small nowrap' }, x.last_activity ? `last touched ${fmtDateTime(x.last_activity)}` : 'never touched'))))
      : h('div', { class: 'small faint' }, 'You\'ve been back to every host since your last gain.'))
    : h('div', { class: 'small faint' }, 'No access recorded yet.');

  const strategyBody = h('div');
  if (data.strategy) {
    strategyBody.append(h('div', { class: 'small muted', style: { marginBottom: '6px' } }, `${data.strategy.note_title} › ${data.strategy.heading}`),
      renderMarkdown(data.strategy.markdown, mdOptions(data.strategy.note_id, data.strategy.line_start)));
  } else {
    strategyBody.append(h('div', { class: 'small faint' }, p.strategy_note
      ? `“${p.strategy_note}” isn't linked to your notes.`
      : 'This phase has no strategy note.'),
    h('button', { class: 'btn sm', style: { marginTop: '8px' }, onclick: async () => {
      const pick = await pickSection({ title: `Strategy note for phase ${p.ord}` });
      if (!pick) return;
      try { await put(`/phases/${p.id}/strategy`, pick); m.close(); openStuck(); } catch (e) { errorToast(e); }
    } }, 'Link a note'));
  }

  const m = modal({
    title: `Stuck in phase ${p.ord}: ${p.name}`,
    wide: true,
    className: 'stuck-modal',
    body: h('div', { class: 'stuck-grid' },
      h('div', { class: 'stack', style: { gap: '18px' } },
        section(`Not tried yet in phase ${p.ord}`, null, untried),
        recheck ? section('Flagged for re-check', 'New access since these were done; enumerate again with what you have now.', recheck) : null,
        section('Accounts not tried on other hosts', 'Credentials often work on more than one machine. Mark each one as you try it.', untested),
        section('Hosts not revisited since your last gain', data.last_gain ? `Last access gained at ${fmtTime(data.last_gain)}.` : null, stale)),
      section('Your strategy note', null, strategyBody)),
    actions: [h('button', { class: 'btn primary', onclick: () => m.close() }, 'Back to work')],
  });
}
