// Settings: engagement details, scope, tool defaults, reminders and hotkeys.

import { get, post, patch } from '../api.js';
import { h, field, toast, errorToast, toLocalInput, fromLocalInput, confirmBox, fmtDateTime } from '../dom.js';
import { store, on } from '../store.js';

export function render(view) {
  const page = h('div', { class: 'page', style: { maxWidth: '980px' } });
  view.append(page);
  let hotkeys = null;

  function draw() {
    const e = store.eng;
    const s = e.settings;
    const name = h('input', { type: 'text', value: e.name });
    const start = h('input', { type: 'datetime-local', value: toLocalInput(e.start_time) });
    const examHours = h('input', { type: 'number', min: 1, max: 240, value: s.exam_hours });
    const reportHours = h('input', { type: 'number', min: 1, max: 240, value: s.report_hours });
    const scope = h('textarea', { class: 'mono', rows: 5 });
    scope.value = e.scope.join('\n');
    const excl = h('textarea', { class: 'mono', rows: 3 });
    excl.value = e.exclusions.join('\n');
    const iface = h('input', { type: 'text', class: 'mono', value: s.iface });
    const ownIps = h('input', { type: 'text', class: 'mono', value: (s.own_ips || []).join(', '), placeholder: '10.10.14.2' });
    const wordlist = h('input', { type: 'text', class: 'mono', value: s.wordlist });
    const domain = h('input', { type: 'text', value: s.domain, placeholder: 'corp.local' });
    const breakEvery = h('input', { type: 'number', min: 0, max: 600, value: s.break_every_min });
    const notesDir = h('input', { type: 'text', class: 'mono', value: s.notes_dir, placeholder: '/home/kali/Notes/TCM - Practical Ethical Hacking' });
    const importBtn = h('button', { class: 'btn primary', onclick: async () => {
      importBtn.disabled = true;
      try {
        const res = await post('/notes/import', { notes_dir: notesDir.value });
        toast(`${res.notes} notes, ${res.sections} headings. Linked ${res.items_linked} checklist items and ${res.strategies_linked} strategy notes.`, { title: 'Notes imported', tone: 'ok' });
      } catch (err) { errorToast(err, 'Import failed'); } finally { importBtn.disabled = false; }
    } }, 'Import notes');
    const sleepAt = h('input', { type: 'time', value: s.sleep_at });

    const lines = (t) => t.value.split('\n').map((x) => x.trim()).filter(Boolean);
    const save = async (body, what) => {
      try {
        await patch('/engagement', body);
        toast(`${what} saved.`, { tone: 'ok', timeout: 2000 });
      } catch (err) { errorToast(err, `Could not save ${what.toLowerCase()}`); }
    };

    const notifyState = 'Notification' in window ? Notification.permission : 'unsupported';

    page.replaceChildren(
      h('div', { class: 'page-head' }, h('h1', null, 'Settings'), h('span', { class: 'small muted mono' }, e.folder)),

      section('Engagement and clock', [
        field('Name', name),
        h('div', { class: 'grid3' },
          field('Start time', start, 'The testing clock counts from here.'),
          field('Testing window (hours)', examHours),
          field('Report window (hours)', reportHours)),
        h('div', { class: 'row end' }, h('button', { class: 'btn primary', onclick: () => save({
          name: name.value, start_time: fromLocalInput(start.value),
          settings: { exam_hours: Number(examHours.value), report_hours: Number(reportHours.value) },
        }, 'Engagement') }, 'Save')),
      ]),

      section('Scope', [
        h('div', { class: 'grid2' },
          field('In scope', scope, 'One per line: IPs, CIDR blocks, ranges (10.0.0.1-50) or domains.'),
          field('Exclusions', excl, 'Never touched. Excluded addresses inside a scope range are still blocked.')),
        h('div', { class: 'row end' }, h('button', { class: 'btn primary', onclick: () => save({ scope: lines(scope), exclusions: lines(excl) }, 'Scope') }, 'Save scope')),
      ]),

      section('Tool defaults', [
        h('div', { class: 'grid2' },
          field('Interface {iface}', iface, 'Usually tun0 for the exam VPN.'),
          field('Your IPs {lhost}', ownIps, 'Comma separated. These never trigger a scope warning.')),
        h('div', { class: 'grid2' }, field('Wordlist {wordlist}', wordlist), field('Domain {domain}', domain)),
        h('div', { class: 'row end' }, h('button', { class: 'btn primary', onclick: () => save({
          settings: { iface: iface.value, own_ips: ownIps.value, wordlist: wordlist.value, domain: domain.value },
        }, 'Tool defaults') }, 'Save')),
      ]),

      section('Notes', [
        field('Notes folder', notesDir, 'Your Markdown or Obsidian folder. It is read, never changed, and re-indexed each time you open the engagement.'),
        h('div', { class: 'row' }, h('span', { class: 'small muted' }, s.notes_imported_at ? `Last imported ${fmtDateTime(s.notes_imported_at)}` : 'Not imported yet.'),
          h('span', { class: 'spacer' }), importBtn),
      ]),

      section('Reminders', [
        h('div', { class: 'grid2' },
          field('Break reminder every (minutes)', breakEvery, '0 turns it off.'),
          field('Sleep reminder at', sleepAt, 'Leave empty to turn it off.')),
        h('div', { class: 'row' },
          h('span', { class: 'small muted' }, `Desktop notifications: ${notifyState}`),
          notifyState === 'default' ? h('button', { class: 'btn sm', onclick: () => Notification.requestPermission().then(draw) }, 'Allow notifications') : null,
          h('span', { class: 'spacer' }),
          h('button', { class: 'btn primary', onclick: () => save({ settings: { break_every_min: Number(breakEvery.value), sleep_at: sleepAt.value } }, 'Reminders') }, 'Save')),
      ]),

      section('Capture hotkeys', hotkeys ? [
        h('p', { class: 'muted' }, 'The global hotkey runs a small command that takes a screenshot (or reads the clipboard) and sends it here, tagged with the current host, phase and item. On Kali (XFCE), run these two lines once in a terminal to bind Ctrl+Alt+S and Ctrl+Alt+C:'),
        h('pre', { class: 'mono', style: { margin: 0, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', background: 'var(--panel-2)', padding: '10px', borderRadius: '6px' } }, hotkeys.xfce.join('\n')),
        h('p', { class: 'small muted' }, 'Screenshots use flameshot if it is installed (sudo apt install flameshot), otherwise xfce4-screenshooter, gnome-screenshot or scrot. Clipboard capture needs xclip.'),
      ] : [h('p', { class: 'muted' }, 'Loading…')]),

      section('Engagement lock', [
        h('p', { class: 'muted' }, 'Closing the engagement forgets the passphrase in memory. You\'ll need it to open the engagement again.'),
        h('div', { class: 'row end' }, h('button', { class: 'btn danger', onclick: closeEngagement }, 'Close engagement')),
      ]));
  }

  function section(title, body) {
    return h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h3', null, title)), h('div', { class: 'panel-body stack' }, body));
  }

  async function closeEngagement() {
    if (!await confirmBox({ title: 'Close this engagement?', message: 'Everything is saved. You\'ll be asked for the passphrase to open it again.', ok: 'Close engagement' })) return;
    try {
      await post('/engagements/close');
      location.hash = '';
      location.reload();
    } catch (err) { errorToast(err); }
  }

  const off = on('changed:engagement', () => {
    const typing = page.contains(document.activeElement) && ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName);
    if (!typing) draw();
  });
  draw();
  get('/hotkeys').then((res) => { hotkeys = res; draw(); }).catch(errorToast);
  return off;
}
