// Exam clock: 48 hours of testing from your start time, then the report window.

import { store, now } from './store.js';

export function clockState() {
  const e = store.eng;
  if (!e) return null;
  const t = now();
  const start = Date.parse(e.start_time);
  const end = Date.parse(e.exam_end);
  const report = Date.parse(e.report_deadline);
  const total = end - start;
  if (t < start) return { stage: 'before', label: 'Starts in', remaining: start - t, total, elapsed: 0, report: report - t, start, end };
  if (t < end) return { stage: 'testing', label: 'Testing time left', remaining: end - t, total, elapsed: t - start, report: report - t, start, end };
  if (t < report) return { stage: 'reporting', label: 'Report due in', remaining: report - t, total, elapsed: total, report: report - t, start, end };
  return { stage: 'over', label: 'Report deadline passed', remaining: 0, total, elapsed: total, report: 0, start, end };
}
