// Accounts and access: the credentials you hold and what each one reaches.

import { get, post, patch, del } from '../api.js';
import {
  h, icon, pill, field, options, modal, confirmBox, toast, errorToast, fmtDateTime, toLocalInput, fromLocalInput,
  ACCOUNT_TYPE, ACCESS_LEVEL,
} from '../dom.js';
import { store, on, context } from '../store.js';

const REVEAL_MS = 20000;

export function render(view, params) {
  let accounts = [];
  let access = [];
  const revealed = new Map();
  const accWrap = h('div', { class: 'table-wrap' });
  const accessWrap = h('div', { class: 'table-wrap' });

  view.append(h('div', { class: 'page' },
    h('div', { class: 'page-head' }, h('h1', null, 'Accounts and Access'),
      h('button', { class: 'btn', onclick: () => editAccount(null) }, icon('plus'), 'Add account'),
      h('button', { class: 'btn primary', onclick: () => addAccess() }, icon('plus'), 'Record access')),
    h('section', { class: 'panel' },
      h('div', { class: 'panel-head' }, h('h3', null, 'Accounts'),
        h('span', { class: 'small muted' }, 'Secrets are encrypted with your engagement passphrase and stay hidden until you reveal them.')),
      accWrap),
    h('section', { class: 'panel' },
      h('div', { class: 'panel-head' }, h('h3', null, 'Access records'),
        h('span', { class: 'small muted' }, 'Each record sends phases 1 and 3 back to re-check.')),
      accessWrap)));

  async function load() {
    try {
      [accounts, access] = await Promise.all([get('/accounts'), get('/access')]);
      draw();
    } catch (e) { errorToast(e); }
  }

  const label = (a) => (a.domain ? `${a.domain}\\${a.username}` : a.username);

  function secretCell(a) {
    if (!a.has_secret) return h('span', { class: 'faint' }, '—');
    const shown = revealed.get(a.id);
    if (shown !== undefined) {
      return h('div', { class: 'row', style: { gap: '6px', flexWrap: 'nowrap' } },
        h('code', { style: { userSelect: 'all' } }, shown),
        h('button', { class: 'btn ghost sm icon-btn', title: 'Copy', 'aria-label': 'Copy secret', onclick: () => copy(shown) }, icon('copy')),
        h('button', { class: 'btn ghost sm', onclick: () => { revealed.delete(a.id); draw(); } }, 'Hide'));
    }
    return h('div', { class: 'row', style: { gap: '6px', flexWrap: 'nowrap' } },
      h('span', { class: 'mono faint' }, '••••••••'),
      h('button', { class: 'btn ghost sm', onclick: () => reveal(a) }, icon('eye'), 'Reveal'));
  }

  async function reveal(a) {
    try {
      const { secret } = await post(`/accounts/${a.id}/reveal`);
      revealed.set(a.id, secret);
      draw();
      setTimeout(() => { if (revealed.delete(a.id)) draw(); }, REVEAL_MS);
    } catch (e) { errorToast(e); }
  }

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast('Copied.', { timeout: 1500 });
    } catch {
      toast('Copy blocked by the browser. Select the text and copy it instead.', { tone: 'warn' });
    }
  }

  function draw() {
    accWrap.replaceChildren(accounts.length ? h('table', { class: 'data' },
      h('thead', null, h('tr', null, ['Account', 'Type', 'Secret', 'Where found', 'Access', 'Added', ''].map((x) => h('th', null, x)))),
      h('tbody', null, accounts.map((a) => h('tr', null,
        h('td', { class: 'mono' }, label(a)),
        h('td', null, pill(ACCOUNT_TYPE[a.type], a.type === 'password' ? 'ok' : '')),
        h('td', null, secretCell(a)),
        h('td', { class: 'small' }, a.where_found),
        h('td', null, a.access_count || ''),
        h('td', { class: 'small faint nowrap' }, fmtDateTime(a.created_at)),
        h('td', { class: 'nowrap' },
          h('button', { class: 'btn ghost sm icon-btn', title: 'Edit', 'aria-label': 'Edit account', onclick: () => editAccount(a) }, icon('edit')),
          h('button', { class: 'btn ghost sm icon-btn', title: 'Delete', 'aria-label': 'Delete account', onclick: () => removeAccount(a) }, icon('trash')))))))
      : h('div', { class: 'empty' }, 'No accounts yet. Add the credentials and hashes you capture here.'));

    accessWrap.replaceChildren(access.length ? h('table', { class: 'data' },
      h('thead', null, h('tr', null, ['When', 'Host', 'Account', 'Level', 'Method', 'Checklist item', ''].map((x) => h('th', null, x)))),
      h('tbody', null, access.map((r) => h('tr', null,
        h('td', { class: 'small nowrap' }, fmtDateTime(r.time)),
        h('td', null, h('a', { href: `#/hosts/${r.host_id}`, class: 'mono' }, r.ip), r.hostname ? h('span', { class: 'muted small' }, ` ${r.hostname}`) : null, r.role === 'dc' ? pill('DC', 'info') : null),
        h('td', { class: 'mono' }, r.username ? (r.domain ? `${r.domain}\\${r.username}` : r.username) : h('span', { class: 'faint' }, '—')),
        h('td', null, pill(ACCESS_LEVEL[r.level], r.level === 'domain_admin' || r.level === 'system' ? 'ok' : 'warn')),
        h('td', null, r.method),
        h('td', { class: 'small' }, r.item_title || ''),
        h('td', null, h('button', { class: 'btn ghost sm icon-btn', 'aria-label': 'Delete record', onclick: () => removeAccess(r) }, icon('trash')))))))
      : h('div', { class: 'empty' }, 'No access recorded yet. When an account gets you onto a host, record it here.'));
  }

  function editAccount(a) {
    const username = h('input', { type: 'text', value: a ? a.username : '', placeholder: 'fcastle' });
    const domain = h('input', { type: 'text', value: a ? a.domain : (store.eng.settings.domain || ''), placeholder: 'MARVEL' });
    const type = h('select', null, options(ACCOUNT_TYPE, a ? a.type : 'password'));
    const secret = h('textarea', { class: 'mono', rows: 2, placeholder: a && a.has_secret ? 'Leave empty to keep the current secret' : 'Password, hash or ticket' });
    const where = h('input', { type: 'text', value: a ? a.where_found : '', placeholder: 'e.g. LLMNR capture, cracked with hashcat' });
    const foundOn = h('select', null, h('option', { value: '' }, '— Captured from the network —'),
      store.hosts.map((x) => h('option', { value: x.id, selected: a && a.found_host_id === x.id }, x.hostname ? `${x.ip} · ${x.hostname}` : x.ip)));
    const notes = h('textarea', { rows: 2 });
    notes.value = a ? a.notes : '';
    const m = modal({
      title: a ? `Edit ${label(a)}` : 'Add account',
      body: [
        h('div', { class: 'grid2' }, field('Username', username), field('Domain', domain)),
        h('div', { class: 'grid2' }, field('Type', type), field('Where found', where)),
        field('Found on host', foundOn, 'If you dumped or found it on a host you already control. This links the steps on the Attack Path.'),
        field('Secret', secret, 'Stored encrypted.'),
        field('Notes', notes),
      ],
      actions: [
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
        h('button', { class: 'btn primary', onclick: async () => {
          if (!username.value.trim()) return;
          const body = { username: username.value, domain: domain.value, type: type.value, where_found: where.value, notes: notes.value,
            found_host_id: foundOn.value ? Number(foundOn.value) : null };
          if (secret.value || !a) body.secret = secret.value;
          try {
            if (a) await patch(`/accounts/${a.id}`, body); else await post('/accounts', body);
            revealed.delete(a && a.id);
            m.close();
          } catch (e) { errorToast(e); }
        } }, 'Save'),
      ],
    });
  }

  async function removeAccount(a) {
    if (!await confirmBox({ title: `Delete ${label(a)}?`, message: 'The account and its secret are removed. Access records stay but lose the account link.', ok: 'Delete', danger: true })) return;
    try { await del(`/accounts/${a.id}`); } catch (e) { errorToast(e); }
  }

  async function removeAccess(r) {
    if (!await confirmBox({ title: 'Delete this access record?', message: 'The host keeps its current status.', ok: 'Delete', danger: true })) return;
    try { await del(`/access/${r.id}`); } catch (e) { errorToast(e); }
  }

  function addAccess(hostId = null) {
    const ctx = context();
    if (!store.hosts.length) {
      toast('Add the host first, on the Hosts screen.', { tone: 'warn' });
      return;
    }
    const host = h('select', null, store.hosts.map((x) => h('option', { value: x.id, selected: x.id === (hostId || ctx.host_id) }, x.hostname ? `${x.ip} · ${x.hostname}` : x.ip)));
    const account = h('select', null, h('option', { value: '' }, '— No account (e.g. unauthenticated exploit) —'),
      accounts.map((a) => h('option', { value: a.id }, label(a))));
    const level = h('select', null, options(ACCESS_LEVEL, 'user'));
    const method = h('input', { type: 'text', placeholder: 'e.g. psexec with captured hash, SMB relay shell' });
    const item = h('select', null, h('option', { value: '' }, '— None —'),
      store.phases.map((p) => h('optgroup', { label: `${p.ord}. ${p.name}` }, p.items.map((i) => h('option', { value: i.id, selected: i.id === ctx.item_id }, i.title)))));
    const when = h('input', { type: 'datetime-local', value: toLocalInput() });
    const notes = h('textarea', { rows: 2 });
    const m = modal({
      title: 'Record access',
      body: [
        h('div', { class: 'grid2' }, field('Host', host), field('Account', account)),
        h('div', { class: 'grid2' }, field('Access level', level, 'Domain admin on a DC marks it fully compromised.'), field('When', when)),
        field('How', method),
        field('Checklist item', item),
        field('Notes', notes),
      ],
      actions: [
        h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
        h('button', { class: 'btn primary', onclick: async () => {
          try {
            await post('/access', {
              host_id: Number(host.value), account_id: account.value ? Number(account.value) : null,
              item_id: item.value ? Number(item.value) : null, level: level.value, method: method.value,
              time: fromLocalInput(when.value), notes: notes.value,
            });
            m.close();
            toast('Access recorded. Phases 1 and 3 are flagged for re-check.', { tone: 'ok' });
          } catch (e) { errorToast(e); }
        } }, 'Record access'),
      ],
    });
  }

  const offs = [on('changed:accounts', load), on('changed:access', load), on('changed:hosts', load)];
  load().then(() => { if (params.host) addAccess(Number(params.host)); });
  return () => offs.forEach((off) => off());
}
