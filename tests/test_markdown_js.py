"""Runs the browser Markdown renderer under Node with a tiny DOM stand-in.

Skipped when Node isn't installed (Node is only needed for this test, not the app).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SHIM = """
class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.dataset = {}; this.style = {}; }
  append(...xs) { this.children.push(...xs); }
  addEventListener() {}
  replaceWith() {}
  get text() { return this.children.map((c) => (typeof c === 'string' ? c : c.text)).join(''); }
}
globalThis.Node = El;
export function h(tag, props, ...children) {
  const el = new El(tag);
  if (props) for (const [k, v] of Object.entries(props)) if (v != null && v !== false) el.attrs[k] = v;
  for (const c of children.flat(Infinity)) if (c != null && c !== false) el.children.push(c);
  return el;
}
export function toast() {}
"""
CHECK = r"""
import { renderMarkdown } from './markdown.mjs';
const find = (n, tag, out = []) => { if (typeof n !== 'string') { if (n.tagName === tag) out.push(n); n.children.forEach((c) => find(c, tag, out)); } return out; };
const md = [
  '# Title',
  '## [LLMNR Poisoning](https://example.com)',
  '* **Bold with *italic* inside** and `code`',
  '  * nested **twice** **bold**',
  '1. one',
  '2. two',
  '',
  '```bash',
  '# comment, not a heading',
  'responder -I tun0',
  '```',
  '',
  '> [!warning] Careful',
  '> quoted **text**',
  '',
  '| a | b |',
  '|---|---|',
  '| 1 | 2 |',
  '',
  '![shot](../assets/x.png) and ![remote](https://example.com/x.png) and [[4.2 AD|wiki]]',
].join('\n');
const el = renderMarkdown(md, { asset: () => Promise.resolve('blob:x'), wikilink: () => '#/notes?note=1', onRunCommand: () => {} });
const out = {
  h: find(el, 'H1').length + find(el, 'H2').length,
  strong: find(el, 'STRONG').length,
  em: find(el, 'EM').length,
  li: find(el, 'LI').length,
  pre: find(el, 'PRE').length,
  quote: find(el, 'BLOCKQUOTE').length,
  table: find(el, 'TABLE').length,
  img: find(el, 'IMG').length,
  links: find(el, 'A').map((a) => a.attrs.href),
  buttons: find(el, 'BUTTON').map((b) => b.text),
};
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_markdown_renderer(tmp_path):
    src = (ROOT / "pjpt/static/js/markdown.js").read_text().replace("from './dom.js'", "from './dom-shim.mjs'")
    (tmp_path / "markdown.mjs").write_text(src)
    (tmp_path / "dom-shim.mjs").write_text(SHIM)
    (tmp_path / "check.mjs").write_text(CHECK)
    res = subprocess.run(["node", "check.mjs"], cwd=tmp_path, capture_output=True, text=True, timeout=20)
    assert res.returncode == 0, res.stderr
    import json

    out = json.loads(res.stdout)
    assert out["h"] == 2
    assert out["strong"] == 4 and out["em"] == 1  # three in the list, one in the quote
    assert out["li"] == 4 and out["pre"] == 1 and out["quote"] == 1 and out["table"] == 1
    assert out["img"] == 1  # the remote image is a link, never fetched
    assert "https://example.com" in out["links"] and "#/notes?note=1" in out["links"]
    assert out["buttons"] == ["To runner", "Copy"]
