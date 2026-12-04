/**
 * Time formatting. Storage is UTC; the UI always shows Bangladesh Standard Time
 * (UTC+06:00, no daylight saving), so the offset is fixed rather than taken
 * from the browser's locale.
 */
export type TimeInput = string | number | Date;

const BST_OFFSET_MS = 6 * 60 * 60 * 1000;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const pad = (n: number) => String(n).padStart(2, "0");

export function toDate(value: TimeInput): Date {
  return value instanceof Date ? value : new Date(value);
}

function isValid(d: Date): boolean {
  return !Number.isNaN(d.getTime());
}

/** Shifted copy whose UTC fields read as BST wall-clock fields. */
function bstFields(d: Date) {
  const s = new Date(d.getTime() + BST_OFFSET_MS);
  return {
    day: pad(s.getUTCDate()),
    month: MONTHS[s.getUTCMonth()],
    year: s.getUTCFullYear(),
    hh: pad(s.getUTCHours()),
    mm: pad(s.getUTCMinutes()),
    ss: pad(s.getUTCSeconds()),
  };
}

/** "03 Dec 02:01:00 BST" */
export function formatBst(value: TimeInput): string {
  const d = toDate(value);
  if (!isValid(d)) return String(value);
  const f = bstFields(d);
  return `${f.day} ${f.month} ${f.hh}:${f.mm}:${f.ss} BST`;
}

/** "02:01:00" (BST), for dense tables where the date is shown elsewhere. */
export function formatBstTime(value: TimeInput, withSeconds = true): string {
  const d = toDate(value);
  if (!isValid(d)) return String(value);
  const f = bstFields(d);
  return withSeconds ? `${f.hh}:${f.mm}:${f.ss}` : `${f.hh}:${f.mm}`;
}

/** "2026-12-02 20:01:00 UTC" */
export function formatUtc(value: TimeInput): string {
  const d = toDate(value);
  if (!isValid(d)) return String(value);
  const iso = d.toISOString();
  return `${iso.slice(0, 10)} ${iso.slice(11, 19)} UTC`;
}

/** Compact duration: "45 s", "4 min", "2 h 5 min", "3 d". */
export function formatDuration(ms: number): string {
  const abs = Math.abs(ms);
  const s = Math.round(abs / 1000);
  if (s < 60) return `${s} s`;
  const min = Math.floor(s / 60);
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  const remMin = min % 60;
  if (h < 48) return remMin ? `${h} h ${remMin} min` : `${h} h`;
  return `${Math.floor(h / 24)} d`;
}

/**
 * "4 min ago" / "in 3 min", measured against `now`. Pass the simulation
 * clock as `now`: fixtures live in December 2026 and the wall clock would
 * give a meaningless age.
 */
export function formatRelative(value: TimeInput, now: TimeInput): string {
  const d = toDate(value);
  const n = toDate(now);
  if (!isValid(d) || !isValid(n)) return "";
  const diff = n.getTime() - d.getTime();
  if (Math.abs(diff) < 1000) return "just now";
  const dur = formatDuration(diff);
  return diff > 0 ? `${dur} ago` : `in ${dur}`;
}
