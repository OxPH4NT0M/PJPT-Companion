// Open an existing engagement or create a new one.

import { post } from '../api.js';
import { h, brandMark, field, toast, errorToast, toLocalInput, fromLocalInput, fmtDateTime } from '../dom.js';

export function renderNoToken(root, wrong = false) {
  root.replaceChildren(h('div', { class: 'setup' },
    h('div', { class: 'setup-head' }, brandMark(), h('h1', null, 'PJPT Companion')),
    h('div', { class: 'panel panel-body stack' },
      h('h2', null, wrong ? 'This browser has an old access link' : 'Open the app from its launch link'),
      h('p', { class: 'muted' }, 'The app only answers requests that carry its access token, so other pages in this browser can\'t drive it. Open the link that ',
        h('code', null, 'python3 -m pjpt serve'), ' printed, or print it again with:'),
      h('pre', { class: 'mono', style: { margin: 0 } }, h('code', null, 'python3 -m pjpt url')))));
}

function lines(text) {
  return text.split('\n').map((s) => s.trim()).filter(Boolean);
}

export function renderSetup(root, status, onOpened) {
  // --- open existing ---
  const pass = h('input', { type: 'password', autocomplete: 'current-password', placeholder: 'Engagement passphrase' });
  const choices = status.engagements.map((e, i) => {
    const checked = status.last_folder ? e.folder === status.last_folder : i === 0;
    return h('label', { class: 'eng-option' },
      h('input', { type: 'radio', name: 'eng', value: e.folder, checked }),
      h('div', null,
        h('div', null, h('b', null, e.name), e.practice ? h('span', { class: 'pill violet', style: { marginLeft: '8px' } }, 'Practice') : null),
        h('div', { class: 'small muted' }, `Started ${fmtDateTime(e.start_time)}`),
        h('div', { class: 'small faint mono' }, e.folder)));
  });
  const openBtn = h('button', { class: 'btn primary', type: 'submit' }, 'Unlock and open');
  const openForm = h('form', { class: 'panel', onsubmit: async (ev) => {
    ev.preventDefault();
    const picked = openForm.querySelector('input[name=eng]:checked');
    if (!picked) return;
    openBtn.disabled = true;
    try {
      await post('/engagements/open', { folder: picked.value, passphrase: pass.value });
      pass.value = '';
      await onOpened();
    } catch (err) {
      errorToast(err, err.status === 403 ? 'Wrong passphrase' : 'Could not open the engagement');
      pass.select();
    } finally {
      openBtn.disabled = false;
    }
  } },
  h('div', { class: 'panel-head' }, h('h2', null, 'Open an engagement')),
  h('div', { class: 'panel-body stack' },
    choices.length ? [h('div', { class: 'stack' }, choices), field('Passphrase', pass), h('div', { class: 'row end' }, openBtn)]
      : h('div', { class: 'empty' }, 'No engagements yet. Create one to start.')));

  // --- create new ---
  const name = h('input', { type: 'text', placeholder: 'PJPT exam, or Lab dry run', required: true });
  const start = h('input', { type: 'datetime-local', value: toLocalInput(), required: true });
  const practice = h('input', { type: 'checkbox' });
  const scope = h('textarea', { class: 'mono', rows: 4, placeholder: '10.10.10.0/24\n10.10.20.5-60\ncorp.local' });
  const excl = h('textarea', { class: 'mono', rows: 2, placeholder: '10.10.10.1' });
  const p1 = h('input', { type: 'password', autocomplete: 'new-password', minlength: 8, required: true });
  const p2 = h('input', { type: 'password', autocomplete: 'new-password', minlength: 8, required: true });
  const createBtn = h('button', { class: 'btn primary', type: 'submit' }, 'Create engagement');
  const createForm = h('form', { class: 'panel', onsubmit: async (ev) => {
    ev.preventDefault();
    if (p1.value !== p2.value) { toast('The two passphrases don\'t match.', { tone: 'bad' }); return; }
    createBtn.disabled = true;
    try {
      await post('/engagements', {
        name: name.value, start_time: fromLocalInput(start.value), practice: practice.checked,
        scope: lines(scope.value), exclusions: lines(excl.value), passphrase: p1.value,
      });
      p1.value = ''; p2.value = '';
      await onOpened();
    } catch (err) {
      errorToast(err, 'Could not create the engagement');
    } finally {
      createBtn.disabled = false;
    }
  } },
  h('div', { class: 'panel-head' }, h('h2', null, 'New engagement')),
  h('div', { class: 'panel-body stack' },
    field('Name', name),
    h('div', { class: 'grid2' },
      field('Start time', start, 'The 48-hour clock counts from here. You can change it later.'),
      h('label', { class: 'check', style: { alignSelf: 'center' } }, practice, 'Practice run (AD lab or capstone)')),
    field('In-scope ranges', scope, 'One per line: IPs, CIDR blocks, ranges (10.0.0.1-50) or domains.'),
    field('Exclusions', excl, 'Anything that must not be touched, one per line.'),
    h('div', { class: 'grid2' }, field('Passphrase', p1), field('Repeat passphrase', p2)),
    h('div', { class: 'hint' }, 'The passphrase encrypts the credentials you store. At least 8 characters. It can\'t be recovered, so write it down somewhere safe.'),
    h('div', { class: 'row end' }, createBtn)));

  root.replaceChildren(h('div', { class: 'setup' },
    h('div', { class: 'setup-head' }, brandMark(),
      h('div', null, h('h1', null, 'PJPT Companion'),
        h('p', { class: 'muted small' }, 'Offline. Engagements live in ', h('code', null, status.home)))),
    h('div', { class: 'setup-grid' }, openForm, createForm)));
  (choices.length ? pass : name).focus();
}
