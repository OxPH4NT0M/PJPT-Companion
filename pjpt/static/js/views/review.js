// Review: time spent per phase and where you got stuck. Built for practice runs,
// works for any engagement.

import { get } from '../api.js';
import { h, pill, errorToast, debounce, fmtShortDuration } from '../dom.js';
import { store, on, phaseLabel } from '../store.js';

const hours = (x) => (x === null || x === undefined ? null : fmtShortDuration(x * 3600000));

export function render(view) {
  const page = h('div', { class: 'page' });
  view.append(page);

  const load = debounce(async () => {
    let data;
    try { data = await get('/review'); } catch (err) { errorToast(err); return; }
    draw(data);
  }, 200);

  function draw(d) {
    const max = Math.max(0.01, ...d.phases.map((p) => p.hours));
    const bars = h('div', { class: 'hbars', role: 'list', 'aria-label': 'Time per phase' }, d.phases.map((p) => h('div', { class: 'hbar-row', role: 'listitem', title: `${p.ord}. ${p.name}: ${hours(p.hours)} · ${p.activity} actions · stuck ${p.stuck}×` },
      h('span', { class: 'hbar-label' }, `${p.ord}. ${p.name}`),
      h('span', { class: 'hbar-track' }, h('span', { class: 'hbar-fill', style: { width: `${(100 * p.hours) / max}%` } })),
      h('span', { class: 'hbar-value mono' }, hours(p.hours)),
      h('span', { class: 'hbar-extra small muted' }, `${p.activity} actions`, p.stuck ? ` · stuck ${p.stuck}×` : ''))));

    const milestones = h('div', { class: 'grid3' }, d.milestones.map((m) => h('div', { class: 'panel panel-body stat' },
      h('b', null, m.hour === null ? '—' : `h${m.hour.toFixed(1)}`),
      h('span', null, m.label, m.hour === null ? ' (not yet)' : ''))));

    const stuckList = d.stuck.length
      ? h('div', { class: 'list' }, d.stuck.map((s) => h('div', { class: 'list-row' },
        h('span', { class: 'mono small nowrap' }, `h${s.hour.toFixed(1)}`), h('span', { class: 'grow' }, `Opened stuck mode in ${phaseLabel(s.phase_id) || 'an unknown phase'}`))))
      : h('div', { class: 'small faint' }, 'You never opened stuck mode.');

    const quietList = d.quiet.length
      ? h('div', { class: 'list' }, d.quiet.map((q) => h('div', { class: 'list-row' },
        h('span', { class: 'mono small nowrap' }, `h${q.from_hour.toFixed(1)}`),
        h('span', { class: 'grow' }, `${fmtShortDuration(q.minutes * 60000)} with nothing recorded`, q.phase_id ? ` during ${phaseLabel(q.phase_id)}` : ''))))
      : h('div', { class: 'small faint' }, 'No long gaps.');

    const deadEnds = d.no_result.length
      ? h('div', { class: 'list' }, d.no_result.map((i) => h('a', { class: 'list-row', href: `#/methodology?item=${i.id}` },
        h('span', { class: 'grow' }, i.title), h('span', { class: 'faint small' }, `phase ${i.phase_ord}`))))
      : h('div', { class: 'small faint' }, 'None.');

    const worked = d.worked.length
      ? h('div', { class: 'list' }, d.worked.map((i) => h('a', { class: 'list-row', href: `#/methodology?item=${i.id}` },
        h('span', { class: 'mono small nowrap' }, `h${i.hour.toFixed(1)}`), h('span', { class: 'grow' }, i.title), h('span', { class: 'faint small' }, `phase ${i.phase_ord}`))))
      : h('div', { class: 'small faint' }, 'Nothing marked as worked yet.');

    page.replaceChildren(
      h('div', { class: 'page-head' }, h('h1', null, 'Review'), d.practice ? pill('Practice run', 'violet') : null,
        h('span', { class: 'small muted' }, `${hours(d.elapsed_hours)} of testing time so far`)),
      d.tracked_switches === 0 ? h('div', { class: 'callout info' },
        'Time per phase follows the current phase you pick in the top bar. Switch it as you move on, and these numbers fill in.') : null,
      milestones,
      h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h3', null, 'Time per phase')), h('div', { class: 'panel-body' }, bars)),
      h('div', { class: 'grid2', style: { alignItems: 'start' } },
        h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h3', null, 'Where you got stuck')),
          h('div', { class: 'panel-body stack' },
            h('div', null, h('div', { class: 'section-label' }, 'Stuck mode'), stuckList),
            h('div', null, h('div', { class: 'section-label' }, 'Quiet stretches (45 min or more)'), quietList),
            h('div', null, h('div', { class: 'section-label' }, 'Tried with no result'), deadEnds))),
        h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h3', null, 'What worked, and when')), h('div', { class: 'panel-body' }, worked))),
      store.eng.practice ? null : h('p', { class: 'small muted' }, 'For a rehearsal, create a separate engagement with "Practice run" ticked, against your AD lab or the capstone machines.'));
  }

  const offs = [on('changed:any', load), on('timeline', load), on('changed:engagement', load)];
  load.flush();
  return () => { load.cancel(); offs.forEach((off) => off()); };
}
