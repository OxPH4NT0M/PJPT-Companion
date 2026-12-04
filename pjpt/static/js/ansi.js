// Renders terminal output (ANSI colours, \r progress lines) into a <pre>.

const TOKEN = /\x1b\[([0-9;?]*)([@-~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]|\r\n|\r|\n|[^\x1b\r\n]+/g;
const MAX_LINES = 20000;

export class AnsiRenderer {
  constructor(pre) {
    this.pre = pre;
    this.pending = '';
    this.reset();
  }

  reset() {
    this.pre.replaceChildren();
    this.style = {};
    this.lines = 0;
    this.newLine();
  }

  newLine() {
    this.line = document.createElement('div');
    this.line.className = 'line';
    this.pre.append(this.line);
    this.lines++;
    if (this.lines > MAX_LINES) {
      this.pre.firstChild.remove();
      this.lines--;
    }
  }

  write(text) {
    let data = this.pending + text;
    this.pending = '';
    // Hold back an escape sequence cut off at the end of this chunk.
    const esc = data.lastIndexOf('\x1b');
    if (esc !== -1 && esc > data.length - 32) {
      const tail = data.slice(esc);
      if (!/^\x1b(\[[0-9;?]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[@-Z\\-_])/.test(tail)) {
        this.pending = tail;
        data = data.slice(0, esc);
      }
    }
    if (data.endsWith('\r')) {
      this.pending = '\r' + this.pending;
      data = data.slice(0, -1);
    }
    const stick = this.pre.scrollHeight - this.pre.scrollTop - this.pre.clientHeight < 40;
    TOKEN.lastIndex = 0;
    let m;
    while ((m = TOKEN.exec(data))) {
      const tok = m[0];
      if (tok === '\n' || tok === '\r\n') this.newLine();
      else if (tok === '\r') this.line.replaceChildren();
      else if (tok[0] === '\x1b') {
        if (m[2] === 'm') this.sgr(m[1]);
        else if (m[2] === 'K') { /* erase line: ignored */ }
      } else this.text(tok);
    }
    if (stick) this.pre.scrollTop = this.pre.scrollHeight;
  }

  text(t) {
    const s = this.style;
    const cls = [];
    if (s.bold) cls.push('a-b');
    if (s.dim) cls.push('a-d');
    if (s.italic) cls.push('a-i');
    if (s.underline) cls.push('a-u');
    if (typeof s.fg === 'number') cls.push(`fg-${s.fg}`);
    if (typeof s.bg === 'number' && s.bg < 8) cls.push(`bg-${s.bg}`);
    if (!cls.length && !s.fgRgb) {
      this.line.append(t);
      return;
    }
    const span = document.createElement('span');
    span.className = cls.join(' ');
    if (s.fgRgb) span.style.color = s.fgRgb;
    span.textContent = t;
    this.line.append(span);
  }

  sgr(params) {
    const codes = params === '' ? [0] : params.split(';').map((n) => parseInt(n || '0', 10));
    for (let i = 0; i < codes.length; i++) {
      const c = codes[i];
      if (c === 0) this.style = {};
      else if (c === 1) this.style.bold = true;
      else if (c === 2) this.style.dim = true;
      else if (c === 3) this.style.italic = true;
      else if (c === 4) this.style.underline = true;
      else if (c === 22) { this.style.bold = false; this.style.dim = false; }
      else if (c === 23) this.style.italic = false;
      else if (c === 24) this.style.underline = false;
      else if (c >= 30 && c <= 37) { this.style.fg = c - 30; this.style.fgRgb = null; }
      else if (c >= 90 && c <= 97) { this.style.fg = c - 90 + 8; this.style.fgRgb = null; }
      else if (c === 39) { this.style.fg = undefined; this.style.fgRgb = null; }
      else if (c >= 40 && c <= 47) this.style.bg = c - 40;
      else if (c === 49) this.style.bg = undefined;
      else if (c === 38 || c === 48) {
        const fg = c === 38;
        if (codes[i + 1] === 5) {
          const n = codes[i + 2];
          if (fg) { if (n < 16) { this.style.fg = n; this.style.fgRgb = null; } else { this.style.fg = undefined; this.style.fgRgb = xterm256(n); } }
          i += 2;
        } else if (codes[i + 1] === 2) {
          if (fg) { this.style.fg = undefined; this.style.fgRgb = `rgb(${codes[i + 2]},${codes[i + 3]},${codes[i + 4]})`; }
          i += 4;
        }
      }
    }
  }
}

function xterm256(n) {
  if (n >= 232) {
    const v = 8 + (n - 232) * 10;
    return `rgb(${v},${v},${v})`;
  }
  const i = n - 16;
  const steps = [0, 95, 135, 175, 215, 255];
  return `rgb(${steps[Math.floor(i / 36) % 6]},${steps[Math.floor(i / 6) % 6]},${steps[i % 6]})`;
}
