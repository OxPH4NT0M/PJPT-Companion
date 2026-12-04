// A small Markdown renderer for your notes, with the Obsidian extras they use
// ([[wikilinks]], ![[embeds]], callouts). It builds DOM nodes and never uses
// innerHTML, so note content can't inject markup. Remote images are not
// fetched: the app makes no outbound requests.

import { h, toast } from './dom.js';

const LIST_RE = /^(\s*)([*+-]|\d+[.)])\s+(.*)$/;
const FENCE_RE = /^(\s*)(`{3,}|~{3,})\s*([\w+#.-]*)/;
const HEADING_RE = /^(#{1,6})\s+(.*?)\s*#*\s*$/;
const HR_RE = /^\s*([-*_])(\s*\1){2,}\s*$/;
const TABLE_SEP_RE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const IMAGE_EXT = /\.(png|jpe?g|gif|webp|svg|bmp)$/i;
const SHELL_LANGS = new Set(['', 'bash', 'sh', 'shell', 'zsh', 'console']);

const INLINE = new RegExp([
  '(`+)([\\s\\S]*?[^`])\\1(?!`)', // 1,2 code
  '!\\[\\[([^\\]]+)\\]\\]', // 3 embed
  '!\\[([^\\]]*)\\]\\(<?([^)\\s>]+)>?(?:\\s+"[^"]*")?\\)', // 4,5 image
  '\\[\\[([^\\]]+)\\]\\]', // 6 wikilink
  '\\[([^\\]]+)\\]\\(<?([^)\\s>]+)>?(?:\\s+"[^"]*")?\\)', // 7,8 link
  '\\*\\*([\\s\\S]+?)\\*\\*', // 9 bold
  '__([\\s\\S]+?)__', // 10 bold
  '\\*([^*\\s](?:[^*]*?[^*\\s])?)\\*', // 11 em
  '(?<![\\w])_([^_\\s](?:[^_]*?[^_\\s])?)_(?![\\w])', // 12 em
  '~~([\\s\\S]+?)~~', // 13 strike
  '==([\\s\\S]+?)==', // 14 highlight
  '<(https?:\\/\\/[^>\\s]+)>', // 15 autolink
  '(https?:\\/\\/[^\\s<>()]+[^\\s<>().,;:!?\'")\\]])', // 16 bare url
  '(\\n)', // 17 line break
].join('|'), 'g');

const lead = (line) => line.length - line.trimStart().length;

function isBlockStart(line) {
  return FENCE_RE.test(line) || HEADING_RE.test(line) || HR_RE.test(line) || /^\s*>/.test(line) || LIST_RE.test(line);
}

/**
 * opts.asset(src) -> Promise<objectURL> loads a local image.
 * opts.wikilink(target) -> href or null.
 * opts.lineOffset: line number of the first line (for heading anchors).
 * opts.onRunCommand(text): adds a "To runner" button on shell code blocks.
 */
export function renderMarkdown(src, opts = {}) {
  const root = h('div', { class: 'md' });
  const lines = String(src || '').replace(/\r\n?/g, '\n').split('\n');
  let start = 0;
  if (lines[0] === '---') {
    const end = lines.indexOf('---', 1);
    if (end > 0) start = end + 1;
  }
  blocks(lines, start, lines.length, root, opts, opts.lineOffset || 0);
  return root;
}

function blocks(lines, start, end, parent, opts, offset) {
  let i = start;
  while (i < end) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    let m = line.match(FENCE_RE);
    if (m) {
      const fence = m[2];
      const indent = m[1].length;
      const body = [];
      i++;
      while (i < end && !lines[i].trimStart().startsWith(fence)) {
        body.push(lines[i].slice(Math.min(indent, lead(lines[i]))));
        i++;
      }
      i++;
      parent.append(codeBlock(body.join('\n'), m[3].toLowerCase(), opts));
      continue;
    }

    m = line.match(HEADING_RE);
    if (m) {
      const el = h(`h${m[1].length}`, { class: 'md-h', dataset: Number.isFinite(offset) ? { line: String(i + offset) } : null });
      inline(m[2], el, opts);
      parent.append(el);
      i++;
      continue;
    }

    if (HR_RE.test(line)) { parent.append(h('hr')); i++; continue; }

    if (/^\s*>/.test(line)) {
      const body = [];
      while (i < end && /^\s*>/.test(lines[i])) { body.push(lines[i].replace(/^\s*> ?/, '')); i++; }
      const callout = body[0] && body[0].match(/^\[!(\w+)\][+-]?\s*(.*)$/);
      const quote = h('blockquote', { class: callout ? `callout callout-${callout[1].toLowerCase()}` : null });
      if (callout) {
        const title = h('div', { class: 'callout-title' });
        inline(callout[2] || callout[1], title, opts);
        quote.append(title);
        body.shift();
      }
      blocks(body, 0, body.length, quote, opts, NaN);
      parent.append(quote);
      continue;
    }

    if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < end && TABLE_SEP_RE.test(lines[i + 1])) {
      i = table(lines, i, end, parent, opts);
      continue;
    }

    if (LIST_RE.test(line)) { i = list(lines, i, end, parent, opts); continue; }

    const para = [line.trim()];
    i++;
    while (i < end && lines[i].trim() && !isBlockStart(lines[i])) { para.push(lines[i].trim()); i++; }
    const p = h('p');
    inline(para.join('\n'), p, opts);
    parent.append(p);
  }
}

function splitRow(line) {
  let s = line.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|')) s = s.slice(0, -1);
  return s.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, '|'));
}

function table(lines, i, end, parent, opts) {
  const head = splitRow(lines[i]);
  i += 2;
  const rows = [];
  while (i < end && /^\s*\|.*\|\s*$/.test(lines[i])) { rows.push(splitRow(lines[i])); i++; }
  const cell = (tag, text) => { const el = h(tag); inline(text, el, opts); return el; };
  parent.append(h('div', { class: 'md-table' }, h('table', null,
    h('thead', null, h('tr', null, head.map((c) => cell('th', c)))),
    h('tbody', null, rows.map((r) => h('tr', null, head.map((_, k) => cell('td', r[k] || ''))))))));
  return i;
}

function list(lines, i, end, parent, opts) {
  const first = lines[i].match(LIST_RE);
  const indent = first[1].length;
  const ordered = /\d/.test(first[2]);
  const el = h(ordered ? 'ol' : 'ul', ordered && parseInt(first[2], 10) !== 1 ? { start: parseInt(first[2], 10) } : null);
  while (i < end) {
    const m = lines[i].match(LIST_RE);
    if (!m || m[1].length < indent) break;
    if (m[1].length > indent) break; // shouldn't happen at item start
    const contentCol = indent + m[2].length + 1;
    const body = [m[3]];
    i++;
    while (i < end) {
      const l = lines[i];
      if (!l.trim()) {
        let j = i + 1;
        while (j < end && !lines[j].trim()) j++;
        if (j < end && lead(lines[j]) > indent) { body.push(''); i++; continue; }
        break;
      }
      if (lead(l) > indent) { body.push(l.slice(Math.min(lead(l), contentCol))); i++; continue; }
      if (!isBlockStart(l)) { body.push(l.trim()); i++; continue; } // lazy continuation
      break;
    }
    const li = h('li');
    const task = body[0].match(/^\[([ xX])\]\s+(.*)$/);
    if (task) {
      li.className = 'task';
      li.append(h('input', { type: 'checkbox', checked: task[1] !== ' ', disabled: true }), ' ');
      body[0] = task[2];
    }
    if (body.length === 1) inline(body[0], li, opts);
    else blocks(body, 0, body.length, li, opts, NaN);
    el.append(li);
    // a blank line between items is allowed
    while (i < end && !lines[i].trim()) {
      let j = i + 1;
      while (j < end && !lines[j].trim()) j++;
      const nm = j < end && lines[j].match(LIST_RE);
      if (nm && nm[1].length === indent) i = j; else break;
    }
  }
  parent.append(el);
  return i;
}

function codeBlock(text, lang, opts) {
  const copy = h('button', { class: 'btn sm ghost', onclick: async () => {
    try { await navigator.clipboard.writeText(text); toast('Copied.', { timeout: 1200 }); }
    catch { toast('Copy blocked. Select the text instead.', { tone: 'warn' }); }
  } }, 'Copy');
  const run = opts.onRunCommand && SHELL_LANGS.has(lang)
    ? h('button', { class: 'btn sm ghost', title: 'Open in the Tool Runner as a custom command', onclick: () => opts.onRunCommand(text) }, 'To runner')
    : null;
  return h('div', { class: 'md-code' },
    h('div', { class: 'md-code-bar' }, h('span', null, lang || 'text'), h('span', { class: 'spacer' }), run, copy),
    h('pre', null, h('code', null, text)));
}

function safeHref(url) {
  return /^(https?:|mailto:)/i.test(url) ? url : null;
}

function image(src, alt, opts) {
  if (/^https?:/i.test(src)) {
    return h('a', { href: src, target: '_blank', rel: 'noopener noreferrer', class: 'md-remote' }, `[remote image: ${alt || src}]`);
  }
  const img = h('img', { alt: alt || '', loading: 'lazy' });
  if (opts.asset) {
    opts.asset(src).then((url) => { img.src = url; }).catch(() => {
      img.replaceWith(h('span', { class: 'md-missing' }, `[missing image: ${alt || src}]`));
    });
  }
  return img;
}

function inline(text, parent, opts) {
  // A fresh regex per call: inline() recurses (bold, links), and a shared
  // global regex would have its position reset by the inner call.
  const re = new RegExp(INLINE.source, 'g');
  let last = 0;
  let m;
  while ((m = re.exec(text))) {
    if (m.index > last) parent.append(text.slice(last, m.index));
    last = re.lastIndex;
    if (m[1]) parent.append(h('code', null, m[2]));
    else if (m[3] !== undefined) {
      const [target, size] = m[3].split('|');
      if (IMAGE_EXT.test(target.trim())) {
        const img = image(target.trim(), '', opts);
        if (size && /^\d+$/.test(size.trim()) && img.tagName === 'IMG') img.style.width = `${size.trim()}px`;
        parent.append(img);
      } else parent.append(wikilink(target, null, opts));
    } else if (m[5] !== undefined) parent.append(image(m[5], m[4], opts));
    else if (m[6] !== undefined) {
      const [target, label] = m[6].split('|');
      parent.append(wikilink(target, label, opts));
    } else if (m[8] !== undefined) {
      const href = safeHref(m[8]);
      if (href) {
        const a = h('a', { href, target: '_blank', rel: 'noopener noreferrer' });
        inline(m[7], a, opts);
        parent.append(a);
      } else if (/\.md(#.*)?$/i.test(m[8]) && opts.wikilink) {
        parent.append(wikilink(decodeURIComponent(m[8]).replace(/\.md(#.*)?$/i, '').split('/').pop(), m[7], opts));
      } else {
        const span = h('span');
        inline(m[7], span, opts);
        parent.append(span);
      }
    } else if (m[9] !== undefined || m[10] !== undefined) {
      const el = h('strong');
      inline(m[9] ?? m[10], el, opts);
      parent.append(el);
    } else if (m[11] !== undefined || m[12] !== undefined) {
      const el = h('em');
      inline(m[11] ?? m[12], el, opts);
      parent.append(el);
    } else if (m[13] !== undefined) {
      const el = h('del');
      inline(m[13], el, opts);
      parent.append(el);
    } else if (m[14] !== undefined) {
      const el = h('mark');
      inline(m[14], el, opts);
      parent.append(el);
    } else if (m[15] !== undefined || m[16] !== undefined) {
      const url = m[15] ?? m[16];
      parent.append(h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, url));
    } else if (m[17] !== undefined) parent.append(h('br'));
  }
  if (last < text.length) parent.append(text.slice(last));
}

function wikilink(target, label, opts) {
  const clean = target.trim();
  const shown = (label || clean.split('#')[0] || clean).trim();
  const href = opts.wikilink ? opts.wikilink(clean) : null;
  return href ? h('a', { href, class: 'wikilink' }, shown) : h('span', { class: 'wikilink missing' }, shown);
}
