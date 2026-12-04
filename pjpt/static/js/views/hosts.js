// Hosts: a sortable table, and a detail page per host with its services.

import { get, post, patch, put, del } from '../api.js';
import {
  h, icon, pill, field, options, confirmBox, toast, errorToast, fmtDateTime, verdictList,
  HOST_STATUS, HOST_TONE, HOST_ROLE, ACCESS_LEVEL, RUN_TONE,
} from '../dom.js';
import { store, on, refresh, context, lsGet, lsSet, phaseLabel } from '../store.js';
import { openCapture } from '../capture.js';

export function render(view, params) {
  return params.id ? renderDetail(view, Number(params.id)) : renderList(view);
}

const setCurrent = (id) => put('/context', { host_id: id }).then(() => refresh('engagement')).catch((e) => errorToast(e));

export async function addHost(body) {
  try {
    return await post('/hosts', body);
  } catch (err) {
    if (err.status === 409 && err.detail && err.detail.code === 'out_of_scope') {
      const ok = await confirmBox({
        title: 'This host is not in scope',
        message: `${body.ip} is outside the scope you entered or is excluded. Add it anyway? It will be marked as out of scope.`,
        ok: 'Add anyway', danger: true, details: verdictList(err.detail.verdicts),
      });
      return ok ? post('/hosts', { ...body, confirm_out_of_scope: true }) : null;
    }
    throw err;
  }
}

function ipKey(ip) {
  const parts = ip.split('.');
  return parts.length === 4 ? parts.reduce((acc, p) => acc * 256 + Number(p), 0) : Number.MAX_SAFE_INTEGER;
}

function renderList(view) {
  let sort = lsGet('hostSort', { key: 'ip', dir: 1 });
  let filterText = '';
  const tableWrap = h('div', { class: 'table-wrap' });

  const ip = h('input', { type: 'text', placeholder: '10.0.0.5', class: 'mono', style: { width: '150px' } });
  const hostname = h('input', { type: 'text', placeholder: 'Hostname (optional)', style: { width: '200px' } });
  const role = h('select', { style: { width: '170px' } }, options(HOST_ROLE, ''));
  const addForm = h('form', { class: 'row', onsubmit: async (e) => {
    e.preventDefault();
    if (!ip.value.trim()) return;
    try {
      const host = await addHost({ ip: ip.value.trim(), hostname: hostname.value.trim(), role: role.value });
      if (host) { ip.value = ''; hostname.value = ''; role.value = ''; toast(`Added ${host.ip}.`, { tone: 'ok', timeout: 2000 }); }
    } catch (err) { errorToast(err, 'Could not add the host'); }
  } }, ip, hostname, role, h('button', { class: 'btn primary', type: 'submit' }, icon('plus'), 'Add host'));

  const search = h('input', { type: 'text', placeholder: 'Filter hosts, OS, ports…', style: { width: '240px' }, oninput: () => { filterText = search.value.toLowerCase(); draw(); } });

  view.append(h('div', { class: 'page' },
    h('div', { class: 'page-head' }, h('h1', null, 'Hosts'), search),
    h('section', { class: 'panel' },
      h('div', { class: 'panel-body' }, addForm,
        h('div', { class: 'hint', style: { marginTop: '8px' } }, 'Every host is checked against your scope before it is saved. Nmap runs from the Tool Runner add hosts automatically.'))),
    h('section', { class: 'panel' }, tableWrap)));

  const COLS = [
    ['ip', 'IP'], ['hostname', 'Hostname'], ['os', 'OS'], ['role', 'Role'], ['status', 'Status'],
    ['ports', 'Open ports'], ['access_count', 'Access'], ['evidence_count', 'Evidence'],
  ];

  function draw() {
    const ctx = context();
    let rows = store.hosts.filter((x) => !filterText || `${x.ip} ${x.hostname} ${x.os} ${x.role} ${x.status} ${x.ports || ''} ${x.notes}`.toLowerCase().includes(filterText));
    const statusOrder = Object.keys(HOST_STATUS);
    rows = rows.slice().sort((a, b) => {
      let va = a[sort.key]; let vb = b[sort.key];
      if (sort.key === 'ip') { va = ipKey(a.ip); vb = ipKey(b.ip); }
      if (sort.key === 'status') { va = statusOrder.indexOf(a.status); vb = statusOrder.indexOf(b.status); }
      if (sort.key === 'ports') { va = (a.ports || '').split(',').filter(Boolean).length; vb = (b.ports || '').split(',').filter(Boolean).length; }
      if (va === vb) return ipKey(a.ip) - ipKey(b.ip);
      return (va > vb ? 1 : -1) * sort.dir;
    });
    if (!store.hosts.length) {
      tableWrap.replaceChildren(h('div', { class: 'empty' }, 'No hosts yet. Add one above or run an Nmap profile.'));
      return;
    }
    tableWrap.replaceChildren(h('table', { class: 'data' },
      h('thead', null, h('tr', null, COLS.map(([key, label]) => h('th', {
        class: 'sortable', 'aria-sort': sort.key === key ? (sort.dir > 0 ? 'ascending' : 'descending') : null,
        onclick: () => { sort = { key, dir: sort.key === key ? -sort.dir : 1 }; lsSet('hostSort', sort); draw(); },
      }, label, sort.key === key ? (sort.dir > 0 ? ' ↑' : ' ↓') : '')), h('th', null, ''))),
      h('tbody', null, rows.map((x) => h('tr', {
        class: `clickable ${x.id === ctx.host_id ? 'is-current' : ''}`,
        onclick: () => { location.hash = `#/hosts/${x.id}`; },
      },
      h('td', { class: 'mono' }, x.ip, x.scope_status !== 'in' ? h('span', { class: 'pill bad', style: { marginLeft: '6px' }, title: 'Added after an out-of-scope warning' }, 'scope') : null),
      h('td', null, x.hostname),
      h('td', { class: 'small' }, x.os),
      h('td', null, x.role === 'dc' ? pill('DC', 'info') : HOST_ROLE[x.role] === 'Unknown' ? h('span', { class: 'faint' }, '—') : HOST_ROLE[x.role]),
      h('td', null, pill(HOST_STATUS[x.status], HOST_TONE[x.status])),
      h('td', { class: 'mono small' }, (x.ports || '').split(',').filter(Boolean).slice(0, 12).join(', ') + ((x.ports || '').split(',').length > 12 ? ' …' : '')),
      h('td', null, x.access_count || ''),
      h('td', null, x.evidence_count || ''),
      h('td', null, x.id === ctx.host_id ? pill('Current', 'info') : h('button', {
        class: 'btn sm ghost', onclick: (e) => { e.stopPropagation(); setCurrent(x.id); },
      }, 'Set current')))))));
  }

  const offs = [on('changed:hosts', draw), on('changed:engagement', draw)];
  draw();
  ip.focus();
  return () => offs.forEach((off) => off());
}

function renderDetail(view, id) {
  const page = h('div', { class: 'page' });
  view.append(page);
  let host = null;

  async function load() {
    try {
      host = await get(`/hosts/${id}`);
      draw();
    } catch (err) {
      page.replaceChildren(h('div', { class: 'empty' }, err.status === 404 ? 'This host no longer exists. ' : err.message, h('a', { href: '#/hosts' }, 'Back to hosts')));
    }
  }

  function draw() {
    const ctx = context();
    const hostname = h('input', { type: 'text', value: host.hostname });
    const os = h('input', { type: 'text', value: host.os });
    const role = h('select', null, options(HOST_ROLE, host.role));
    const status = h('select', null, options(HOST_STATUS, host.status));
    const notes = h('textarea', { rows: 5, placeholder: 'Shares, users, interesting files, what to try next…' });
    notes.value = host.notes;
    const save = async () => {
      try {
        await patch(`/hosts/${id}`, { hostname: hostname.value, os: os.value, role: role.value, status: status.value, notes: notes.value });
        toast('Host saved.', { tone: 'ok', timeout: 2000 });
      } catch (err) { errorToast(err); }
    };

    const port = h('input', { type: 'number', min: 0, max: 65535, placeholder: 'Port', style: { width: '90px' } });
    const proto = h('select', { style: { width: '80px' } }, h('option', { value: 'tcp' }, 'tcp'), h('option', { value: 'udp' }, 'udp'));
    const svcName = h('input', { type: 'text', placeholder: 'Service' });
    const product = h('input', { type: 'text', placeholder: 'Product' });
    const version = h('input', { type: 'text', placeholder: 'Version' });
    const addSvc = h('form', { class: 'row', style: { flexWrap: 'nowrap' }, onsubmit: async (e) => {
      e.preventDefault();
      if (port.value === '') return;
      try {
        await post(`/hosts/${id}/services`, { port: Number(port.value), protocol: proto.value, name: svcName.value, product: product.value, version: version.value });
        port.value = ''; svcName.value = ''; product.value = ''; version.value = '';
      } catch (err) { errorToast(err); }
    } }, port, proto, svcName, product, version, h('button', { class: 'btn', type: 'submit' }, 'Add'));

    page.replaceChildren(
      h('div', null, h('a', { href: '#/hosts', class: 'small' }, '← All hosts')),
      h('div', { class: 'page-head' },
        h('h1', { class: 'mono' }, host.ip),
        host.hostname ? h('span', { class: 'muted' }, host.hostname) : null,
        pill(HOST_STATUS[host.status], HOST_TONE[host.status]),
        host.role === 'dc' ? pill('Domain Controller', 'info') : null,
        host.scope_status !== 'in' ? pill(`Scope: ${host.scope_status}`, 'bad') : null,
        h('span', { class: 'spacer' }),
        host.id === ctx.host_id ? pill('Current host', 'info') : h('button', { class: 'btn primary', onclick: () => setCurrent(id) }, icon('target'), 'Set as current'),
        h('a', { class: 'btn', href: `#/runner?target=${encodeURIComponent(host.ip)}` }, icon('play'), 'Run a tool'),
        h('button', { class: 'btn', onclick: () => openCapture({ tags: { ...ctx, host_id: id } }) }, icon('camera'), 'Capture'),
        h('button', { class: 'btn ghost icon-btn danger', title: 'Delete host', 'aria-label': 'Delete host', onclick: remove }, icon('trash'))),
      h('div', { class: 'grid2', style: { alignItems: 'start' } },
        h('section', { class: 'panel' },
          h('div', { class: 'panel-head' }, h('h3', null, 'Details')),
          h('div', { class: 'panel-body stack' },
            h('div', { class: 'grid2' }, field('Hostname', hostname), field('Operating system', os)),
            h('div', { class: 'grid2' }, field('Role', role), field('Status', status, 'Moving to Access gained flags phases 1 and 3 for re-check.')),
            field('Notes', notes),
            h('div', { class: 'row end' }, h('span', { class: 'small faint' }, `Added ${fmtDateTime(host.created_at)}`), h('span', { class: 'spacer' }),
              h('button', { class: 'btn primary', onclick: save }, 'Save')))),
        h('section', { class: 'panel' },
          h('div', { class: 'panel-head' }, h('h3', null, `Services (${host.services.length})`)),
          h('div', { class: 'table-wrap' }, host.services.length ? h('table', { class: 'data' },
            h('thead', null, h('tr', null, ['Port', 'Service', 'Product', 'Version', ''].map((x) => h('th', null, x)))),
            h('tbody', null, host.services.map((s) => h('tr', null,
              h('td', { class: 'mono' }, `${s.port}/${s.protocol}`),
              h('td', null, s.name),
              h('td', { class: 'small' }, s.product),
              h('td', { class: 'small' }, s.version),
              h('td', null, h('button', { class: 'btn ghost sm', 'aria-label': 'Remove service', onclick: () => removeService(s) }, '×')))))) : h('div', { class: 'empty small' }, 'No services recorded yet.')),
          h('div', { class: 'panel-body', style: { borderTop: '1px solid var(--border)' } }, addSvc))),
      h('div', { class: 'grid2', style: { alignItems: 'start' } },
        h('section', { class: 'panel' },
          h('div', { class: 'panel-head' }, h('h3', null, 'Access'), h('a', { class: 'btn sm', href: `#/accounts?host=${id}` }, 'Record access')),
          h('div', { class: 'panel-body list' }, host.access.length ? host.access.map((a) => h('div', { class: 'list-row' },
            pill(ACCESS_LEVEL[a.level], a.level === 'domain_admin' || a.level === 'system' ? 'ok' : 'warn'),
            h('span', { class: 'grow' }, a.username ? `${a.domain ? a.domain + '\\' : ''}${a.username}` : 'No account', a.method ? h('span', { class: 'muted' }, ` via ${a.method}`) : null),
            h('span', { class: 'faint small nowrap' }, fmtDateTime(a.time)))) : h('div', { class: 'small faint' }, 'No access recorded on this host.'))),
        h('section', { class: 'panel' },
          h('div', { class: 'panel-head' }, h('h3', null, 'Runs and evidence'), h('a', { class: 'small', href: `#/timeline?tab=evidence&host=${id}` }, 'All evidence')),
          h('div', { class: 'panel-body list' },
            host.runs.slice(0, 10).map((r) => h('a', { class: 'list-row', href: `#/runner?run=${r.id}` },
              h('span', { class: `dot ${RUN_TONE[r.status]}` }), h('span', { class: 'grow mono small' }, `#${r.id} ${r.command}`))),
            host.evidence.filter((e) => e.kind !== 'tool_output').slice(0, 10).map((e) => h('a', { class: 'list-row', href: `#/timeline?tab=evidence&host=${id}` },
              pill(e.kind, e.kind === 'screenshot' ? 'violet' : ''), h('span', { class: 'grow' }, e.caption || (e.text || '').slice(0, 80)),
              h('span', { class: 'faint small nowrap' }, phaseLabel(e.phase_id)))),
            !host.runs.length && !host.evidence.length ? h('div', { class: 'small faint' }, 'Nothing yet.') : null))));
  }

  async function removeService(s) {
    try { await del(`/services/${s.id}`); } catch (err) { errorToast(err); }
  }

  async function remove() {
    if (!await confirmBox({ title: `Delete ${host.ip}?`, message: 'Its services and access records go with it. Evidence stays but is no longer tagged with this host.', ok: 'Delete host', danger: true })) return;
    try {
      await del(`/hosts/${id}`);
      location.hash = '#/hosts';
    } catch (err) { errorToast(err); }
  }

  const reload = () => {
    const typing = page.contains(document.activeElement) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
    if (!typing) load();
  };
  const offs = [on('changed:hosts', reload), on('changed:engagement', reload), on('changed:evidence', reload), on('changed:runs', reload), on('changed:access', reload)];
  load();
  return () => offs.forEach((off) => off());
}
