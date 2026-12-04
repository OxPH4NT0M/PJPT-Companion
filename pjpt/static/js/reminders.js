// Break, sleep and checkpoint reminders during the testing window.

import { patch } from './api.js';
import { toast, fmtShortDuration } from './dom.js';
import { store, now, lsGet, lsSet } from './store.js';
import { clockState } from './clock.js';

const active = new Set();

function notify(title, body, tag) {
  if ('Notification' in window && Notification.permission === 'granted') {
    try { new Notification(title, { body, tag }); } catch { /* not supported */ }
  }
}

function remind(id, title, body, actions) {
  if (active.has(id)) return;
  active.add(id);
  notify(title, body, id);
  const last = actions[actions.length - 1];
  toast(body, {
    title, tone: 'warn', timeout: 0,
    actions: actions.map((a) => ({ label: a.label, run: () => { active.delete(id); a.run(); } })),
    onClose: () => { active.delete(id); last.run(); },
  });
}

function check() {
  const e = store.eng;
  const c = clockState();
  if (!e || !c || c.stage !== 'testing') return;
  const s = e.settings;
  const t = now();

  if (Number(s.break_every_min) > 0) {
    const last = Math.max(lsGet('lastBreak', 0), c.start);
    const snoozed = lsGet('breakSnooze', 0);
    if (t - last >= s.break_every_min * 60000 && t >= snoozed) {
      remind('break', 'Time for a break', `${fmtShortDuration(t - last)} since your last break. Stand up, drink some water, look away from the screen.`, [
        { label: 'Took a break', run: () => lsSet('lastBreak', now()) },
        { label: 'Snooze 15 min', run: () => lsSet('breakSnooze', now() + 15 * 60000) },
      ]);
    }
  }

  if (s.sleep_at) {
    const [hh, mm] = s.sleep_at.split(':').map(Number);
    for (const back of [0, 1]) {
      const at = new Date(t);
      at.setDate(at.getDate() - back);
      at.setHours(hh, mm, 0, 0);
      const night = at.toDateString();
      if (t >= at.getTime() && t < at.getTime() + 6 * 3600000 && lsGet('sleepAck', '') !== night && t >= lsGet('sleepSnooze', 0)) {
        remind('sleep', 'Time to sleep', 'Sleep now and test with a clear head tomorrow. Note where you are first.', [
          { label: 'Going to sleep', run: () => lsSet('sleepAck', night) },
          { label: 'Snooze 30 min', run: () => lsSet('sleepSnooze', now() + 30 * 60000) },
        ]);
        break;
      }
    }
  }

  const seen = lsGet('cpSeen', []);
  for (const cp of e.checkpoints || []) {
    if (cp.done || seen.includes(cp.id) || t < c.start + cp.hour * 3600000) continue;
    remind(`cp-${cp.id}`, `Checkpoint: ${cp.label}`, `Hour ${cp.hour} of the exam has arrived. Is this done?`, [
      {
        label: 'Mark done',
        run: () => patch('/engagement', { checkpoints: e.checkpoints.map((x) => (x.id === cp.id ? { ...x, done: true } : x)) }),
      },
      { label: 'Dismiss', run: () => lsSet('cpSeen', [...lsGet('cpSeen', []), cp.id]) },
    ]);
  }
}

export function startReminders() {
  setTimeout(check, 4000);
  setInterval(check, 20000);
}
