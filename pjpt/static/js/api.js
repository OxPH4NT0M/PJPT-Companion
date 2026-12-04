// Talks to the local API. Every call carries the access token from the launch URL.

const KEY = 'pjpt.token';

function readToken() {
  const url = new URL(location.href);
  const fromUrl = url.searchParams.get('t');
  if (fromUrl) {
    try { localStorage.setItem(KEY, fromUrl); } catch { /* private window: keep it in memory */ }
    url.searchParams.delete('t');
    history.replaceState(null, '', url.pathname + url.search + url.hash);
    return fromUrl;
  }
  try { return localStorage.getItem(KEY); } catch { return null; }
}

export const token = readToken();

export class ApiError extends Error {
  constructor(status, detail) {
    let message = 'Request failed';
    if (typeof detail === 'string') message = detail;
    else if (Array.isArray(detail)) message = detail.map((d) => `${(d.loc || []).slice(1).join('.')}: ${d.msg}`).join('; ');
    else if (detail && detail.message) message = detail.message;
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export async function api(method, path, body, { query } = {}) {
  const headers = { 'X-PJPT-Token': token || '' };
  let payload;
  if (body instanceof Blob || body instanceof ArrayBuffer) {
    payload = body;
    headers['Content-Type'] = 'application/octet-stream';
  } else if (body !== undefined) {
    payload = JSON.stringify(body);
    headers['Content-Type'] = 'application/json';
  }
  let url = '/api' + path;
  if (query) {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== '') q.set(k, v);
    const s = q.toString();
    if (s) url += (url.includes('?') ? '&' : '?') + s;
  }
  let res;
  try {
    res = await fetch(url, { method, headers, body: payload });
  } catch {
    throw new ApiError(0, 'Cannot reach PJPT Companion. Is it still running?');
  }
  const type = res.headers.get('content-type') || '';
  const data = type.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok) throw new ApiError(res.status, data && data.detail !== undefined ? data.detail : data);
  return data;
}

export const get = (path, query) => api('GET', path, undefined, { query });
export const post = (path, body, opts) => api('POST', path, body, opts);
export const patch = (path, body) => api('PATCH', path, body);
export const put = (path, body) => api('PUT', path, body);
export const del = (path) => api('DELETE', path);

export async function fetchBlob(path) {
  const res = await fetch('/api' + path, { headers: { 'X-PJPT-Token': token || '' } });
  if (!res.ok) throw new ApiError(res.status, 'Could not load the file');
  return res.blob();
}

export function connect(onMessage, onState) {
  let retry = 0;
  const open = () => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token || '')}`);
    ws.onopen = () => { retry = 0; onState(true); };
    ws.onmessage = (e) => {
      try { onMessage(JSON.parse(e.data)); } catch (err) { console.error(err); }
    };
    ws.onclose = () => {
      onState(false);
      setTimeout(open, Math.min(5000, 400 * 2 ** retry++));
    };
  };
  open();
}
