// Attack path: a graph from your access records, from your first foothold to the DC.

import { get } from '../api.js';
import { h, icon, errorToast, HOST_STATUS, ACCESS_LEVEL, ACCOUNT_TYPE } from '../dom.js';
import { on } from '../store.js';

const NS = 'http://www.w3.org/2000/svg';
const NODE_W = 178;
const NODE_H = 52;
const COL_GAP = 96;
const ROW_GAP = 22;
const PAD = 28;

function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) el.setAttribute(k, String(v));
  for (const c of children.flat()) if (c !== null && c !== undefined) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return el;
}

const STATUS_TEXT = {
  dc_compromised: ['ok', 'Path complete: the Domain Controller is fully compromised.'],
  dc_reached: ['warn', 'You have access to the Domain Controller, but it isn\'t marked fully compromised yet.'],
  open: ['bad', 'No path to the Domain Controller yet.'],
  no_dc: ['info', 'No Domain Controller identified yet. Set a host\'s role to Domain Controller, or run an Nmap service scan.'],
};

const HOST_CLASS = { unexplored: 'n-unexplored', enumerated: 'n-enumerated', access_gained: 'n-access', fully_compromised: 'n-owned' };

function clip(text, max = 24) {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

export function render(view) {
  const page = h('div', { class: 'page' });
  view.append(page);

  async function load() {
    let data;
    try { data = await get('/attack-path'); } catch (err) { errorToast(err); return; }
    draw(data);
  }

  function draw(data) {
    const [tone, text] = STATUS_TEXT[data.status];
    const reachable = data.nodes.filter((n) => n.depth !== null && n.depth !== undefined);
    const maxDepth = Math.max(0, ...reachable.map((n) => n.depth));
    const columns = [];
    for (const n of reachable) (columns[n.depth] ||= []).push(n);
    const unreached = data.nodes.filter((n) => n.kind === 'host' && (n.depth === null || n.depth === undefined));
    const rank = (n) => (n.kind === 'host' && n.role === 'dc' ? 1 : 0);
    columns.forEach((col) => col.sort((a, b) => rank(a) - rank(b) || a.label.localeCompare(b.label)));
    unreached.sort((a, b) => rank(b) - rank(a) || a.label.localeCompare(b.label));
    if (unreached.length) columns[maxDepth + 1] = unreached;

    const tallest = Math.max(1, ...columns.map((c) => (c ? c.length : 0)));
    const width = PAD * 2 + columns.length * NODE_W + (columns.length - 1) * COL_GAP;
    const height = PAD * 2 + 22 + tallest * NODE_H + (tallest - 1) * ROW_GAP;
    const pos = new Map();
    columns.forEach((col, c) => {
      if (!col) return;
      const colHeight = col.length * NODE_H + (col.length - 1) * ROW_GAP;
      const top = PAD + 22 + (height - PAD * 2 - 22 - colHeight) / 2;
      col.forEach((n, r) => pos.set(n.id, { x: PAD + c * (NODE_W + COL_GAP), y: top + r * (NODE_H + ROW_GAP) }));
    });

    const onPath = new Set(data.path.map(([a, b]) => `${a}>${b}`));
    const edgeEls = data.edges.filter((e) => pos.has(e.from) && pos.has(e.to)).map((e) => {
      const a = pos.get(e.from);
      const b = pos.get(e.to);
      const x1 = a.x + NODE_W; const y1 = a.y + NODE_H / 2;
      const x2 = b.x; const y2 = b.y + NODE_H / 2;
      const mx = (x1 + x2) / 2;
      const path = onPath.has(`${e.from}>${e.to}`);
      const label = e.kind === 'access' ? ACCESS_LEVEL[e.level] : clip(e.label || 'captured', 18);
      const tip = e.kind === 'access'
        ? `${ACCESS_LEVEL[e.level]}${e.methods.length ? ` via ${e.methods.join(', ')}` : ''}`
        : `Found: ${e.label || 'captured'}`;
      return svg('g', { class: `edge ${path ? 'on-path' : ''} ${e.kind}` },
        svg('title', {}, tip),
        svg('path', { d: `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`, 'marker-end': `url(#${path ? 'arrow-path' : 'arrow'})` }),
        svg('text', { x: mx, y: (y1 + y2) / 2 - 6, 'text-anchor': 'middle', class: 'edge-label' }, label));
    });

    const nodeEls = [...pos.entries()].map(([id, p]) => {
      const n = data.nodes.find((x) => x.id === id);
      let cls = 'node';
      let title = n.label;
      let sub = '';
      let href = null;
      if (n.kind === 'start') { cls += ' n-start'; sub = 'Your attacking machine'; }
      else if (n.kind === 'account') { cls += ' n-account'; sub = ACCOUNT_TYPE[n.type] || 'Account'; href = '#/accounts'; }
      else {
        cls += ` ${HOST_CLASS[n.status]}`;
        if (n.role === 'dc') cls += ' n-dc';
        if (n.depth === null || n.depth === undefined) cls += ' n-unreached';
        sub = `${n.role === 'dc' ? 'DC · ' : ''}${HOST_STATUS[n.status]}`;
        if (n.label !== n.ip) title = n.label;
        href = `#/hosts/${n.ref}`;
      }
      const g = svg('g', { class: cls, transform: `translate(${p.x},${p.y})`, tabindex: href ? 0 : null, role: href ? 'link' : null },
        svg('title', {}, n.kind === 'host' ? `${n.ip}${n.label !== n.ip ? ` (${n.label})` : ''} · ${HOST_STATUS[n.status]}` : n.label),
        svg('rect', { width: NODE_W, height: NODE_H, rx: 8 }),
        svg('text', { x: 12, y: 21, class: 'node-title' }, clip(title)),
        svg('text', { x: 12, y: 39, class: 'node-sub' }, clip(n.kind === 'host' && n.label !== n.ip ? `${n.ip} · ${sub}` : sub, 30)));
      if (href) {
        g.addEventListener('click', () => { location.hash = href; });
        g.addEventListener('keydown', (e) => { if (e.key === 'Enter') location.hash = href; });
      }
      return g;
    });

    const headers = [];
    if (unreached.length) {
      const x = PAD + (columns.length - 1) * (NODE_W + COL_GAP);
      headers.push(svg('text', { x, y: PAD + 6, class: 'col-label' }, 'Not reached yet'));
    }

    const graph = svg('svg', { class: 'attack-svg', width, height, viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': 'Attack path graph' },
      svg('defs', {},
        svg('marker', { id: 'arrow', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' }, svg('path', { d: 'M0,0 L10,5 L0,10 z', class: 'arrow' })),
        svg('marker', { id: 'arrow-path', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' }, svg('path', { d: 'M0,0 L10,5 L0,10 z', class: 'arrow-path' }))),
      headers, edgeEls, nodeEls);

    const accessCount = data.edges.filter((e) => e.kind === 'access').length;
    page.replaceChildren(
      h('div', { class: 'page-head' }, h('h1', null, 'Attack Path'),
        h('a', { class: 'btn', href: '#/accounts' }, icon('plus'), 'Record access')),
      h('div', { class: `callout ${tone}` }, text,
        data.unreached.length && data.status !== 'dc_compromised' ? ` ${data.unreached.length} host${data.unreached.length === 1 ? '' : 's'} not reached.` : ''),
      accessCount || data.nodes.length > 1
        ? h('section', { class: 'panel attack-wrap' }, graph)
        : h('div', { class: 'panel empty' }, 'Nothing to draw yet. Add hosts, then record access on the Accounts and Access screen.'),
      h('div', { class: 'legend' },
        h('span', null, h('span', { class: 'swatch n-start' }), 'You'),
        h('span', null, h('span', { class: 'swatch n-account' }), 'Account'),
        h('span', null, h('span', { class: 'swatch n-access' }), 'Access gained'),
        h('span', null, h('span', { class: 'swatch n-owned' }), 'Fully compromised'),
        h('span', null, h('span', { class: 'swatch n-unreached' }), 'Not reached'),
        h('span', null, h('span', { class: 'swatch-line' }), 'Path to the DC')),
      h('p', { class: 'small muted' }, 'Arrows come from your access records. Set "Found on host" on an account to show which host you took it from, so the path chains host → account → host. Hover over an arrow for how you got in.'));
  }

  const offs = [on('changed:access', load), on('changed:hosts', load), on('changed:accounts', load)];
  load();
  return () => offs.forEach((off) => off());
}
