// Evidence capture dialog: paste or drop a screenshot, or paste text output.

import { post } from './api.js';
import { h, modal, field, toast, errorToast, icon } from './dom.js';
import { store, context } from './store.js';

export function tagSelects(initial = context()) {
  const host = h('select', null,
    h('option', { value: '' }, '— No host —'),
    store.hosts.map((x) => h('option', { value: x.id, selected: x.id === initial.host_id }, x.hostname ? `${x.ip} · ${x.hostname}` : x.ip)));
  const phase = h('select', null,
    h('option', { value: '' }, '— No phase —'),
    store.phases.map((p) => h('option', { value: p.id, selected: p.id === initial.phase_id }, `${p.ord}. ${p.name}`)));
  const item = h('select');
  const fillItems = (selected) => {
    const p = store.phases.find((x) => String(x.id) === phase.value);
    item.replaceChildren(h('option', { value: '' }, '— No checklist item —'),
      (p ? p.items : []).map((i) => h('option', { value: i.id, selected: i.id === selected }, i.title)));
  };
  fillItems(initial.item_id);
  phase.addEventListener('change', () => fillItems(null));
  const values = () => ({
    host_id: host.value ? Number(host.value) : null,
    phase_id: phase.value ? Number(phase.value) : null,
    item_id: item.value ? Number(item.value) : null,
  });
  return { host, phase, item, values };
}

export function openCapture({ file = null, text = '', tags = null } = {}) {
  let blob = file;
  const preview = h('div', { class: 'dropzone' });
  const textArea = h('textarea', { class: 'mono', rows: 6, placeholder: 'Or paste command output, a hash or notes here' }, text);
  textArea.value = text;
  const caption = h('input', { type: 'text', placeholder: 'What does this show? (optional)' });
  const sel = tagSelects(tags || context());

  const showPreview = () => {
    preview.replaceChildren();
    if (blob && blob.type && blob.type.startsWith('image/')) {
      const url = URL.createObjectURL(blob);
      preview.append(h('img', { src: url, alt: 'Pasted screenshot' }),
        h('button', { class: 'btn sm', onclick: () => { blob = null; showPreview(); } }, 'Remove image'));
    } else if (blob) {
      preview.append(h('div', null, `File: ${blob.name || 'attachment'} (${Math.ceil(blob.size / 1024)} KB)`),
        h('button', { class: 'btn sm', onclick: () => { blob = null; showPreview(); } }, 'Remove file'));
    } else {
      const input = h('input', { type: 'file', class: 'hidden', onchange: () => { blob = input.files[0] || null; showPreview(); } });
      preview.append(icon('camera'), h('div', null, 'Paste a screenshot with ', h('kbd', null, 'Ctrl'), ' ', h('kbd', null, 'V'), ', drop an image here, or ',
        h('a', { href: '#', onclick: (e) => { e.preventDefault(); input.click(); } }, 'choose a file')), input);
    }
  };
  showPreview();

  preview.addEventListener('dragover', (e) => { e.preventDefault(); preview.classList.add('drag'); });
  preview.addEventListener('dragleave', () => preview.classList.remove('drag'));
  preview.addEventListener('drop', (e) => {
    e.preventDefault();
    preview.classList.remove('drag');
    if (e.dataTransfer.files[0]) { blob = e.dataTransfer.files[0]; showPreview(); }
  });

  const onPaste = (e) => {
    const f = [...(e.clipboardData?.files || [])].find((x) => x.type.startsWith('image/'));
    if (f) { e.preventDefault(); blob = f; showPreview(); }
  };
  document.addEventListener('paste', onPaste);

  const save = async () => {
    const tagsNow = sel.values();
    try {
      if (blob) {
        const isImage = blob.type && blob.type.startsWith('image/');
        const ext = isImage ? '' : (blob.name || '').split('.').pop();
        await post('/evidence/raw', blob, { query: { kind: isImage ? 'screenshot' : 'file', ext, caption: caption.value, use_context: false, source: 'app', ...tagsNow } });
      }
      if (textArea.value.trim()) {
        await post('/evidence/text', { text: textArea.value, caption: caption.value, use_context: false, source: 'app', ...tagsNow });
      }
      if (!blob && !textArea.value.trim()) {
        toast('Paste an image or some text first.', { tone: 'warn' });
        return;
      }
      m.close();
      toast('Saved to evidence.', { tone: 'ok', timeout: 2500 });
    } catch (err) {
      errorToast(err, 'Could not save evidence');
    }
  };

  const m = modal({
    title: 'Capture evidence',
    wide: true,
    onClose: () => document.removeEventListener('paste', onPaste),
    body: [
      preview,
      textArea,
      field('Caption', caption),
      h('div', { class: 'grid3' }, field('Host', sel.host), field('Phase', sel.phase), field('Checklist item', sel.item)),
    ],
    actions: [
      h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
      h('button', { class: 'btn primary', onclick: save }, 'Save evidence'),
    ],
  });
  caption.focus();
}
