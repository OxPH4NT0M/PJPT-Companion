// Shared app state plus a tiny event bus. The server pushes "changed" events
// over the WebSocket and views re-read what they show.

import { get } from './api.js';

export const store = {
  eng: null,
  phases: [],
  hosts: [],
  connected: false,
  serverOffset: 0,
};

const listeners = new Map();

export function on(event, fn) {
  if (!listeners.has(event)) listeners.set(event, new Set());
  listeners.get(event).add(fn);
  return () => listeners.get(event).delete(fn);
}

export function emit(event, data) {
  for (const fn of listeners.get(event) || []) {
    try { fn(data); } catch (err) { console.error(err); }
  }
}

const loaders = {
  engagement: async () => { store.eng = await get('/engagement'); },
  phases: async () => { store.phases = await get('/phases'); },
  hosts: async () => { store.hosts = await get('/hosts'); },
};

const pending = new Map();

export function refresh(what) {
  // Coalesce bursts of change events into one reload per kind.
  if (!pending.has(what)) {
    pending.set(what, new Promise((resolve) => setTimeout(async () => {
      pending.delete(what);
      try {
        if (loaders[what]) await loaders[what]();
        emit(`changed:${what}`);
        emit('changed:any', what);
      } catch (err) {
        console.error(err);
      }
      resolve();
    }, 60)));
  }
  return pending.get(what);
}

export async function loadAll() {
  await Promise.all(Object.values(loaders).map((fn) => fn()));
}

export const now = () => Date.now() + store.serverOffset;

export const phaseById = (id) => store.phases.find((p) => p.id === id) || null;
export const hostById = (id) => store.hosts.find((h) => h.id === id) || null;
export function itemById(id) {
  for (const p of store.phases) {
    const item = p.items.find((i) => i.id === id);
    if (item) return item;
  }
  return null;
}

export function hostLabel(id) {
  const host = hostById(id);
  if (!host) return '';
  return host.hostname ? `${host.ip} (${host.hostname})` : host.ip;
}

export function phaseLabel(id) {
  const p = phaseById(id);
  return p ? `${p.ord}. ${p.name}` : '';
}

export function context() {
  const e = store.eng || {};
  return { host_id: e.current_host_id || null, phase_id: e.current_phase_id || null, item_id: e.current_item_id || null };
}

export function lsKey(name) {
  return `pjpt.${store.eng ? store.eng.folder : 'none'}.${name}`;
}

export function lsGet(name, fallback) {
  try {
    const raw = localStorage.getItem(lsKey(name));
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function lsSet(name, value) {
  try { localStorage.setItem(lsKey(name), JSON.stringify(value)); } catch { /* storage unavailable */ }
}
