import type { ActivityItem } from '@domain/contracts';

/** Hour the entry of a day stands at in the feed (local). */
const ENTRY_HOUR = 12;
const ID_PREFIX = 'manual:';
/** "YYYY-MM-DD", then ":N" for the Nth timed block of the day. */
const DAY_PATTERN = /^(\d{4})-(\d{2})-(\d{2})(?::\d+)?$/;

/**
 * Two-digit date part.
 *
 * @param value - Whole number.
 * @returns Zero-padded value.
 */
function pad(value: number): string {
  return String(value).padStart(2, '0');
}

/**
 * Stored key of a local day.
 *
 * @param day - Any moment of the day.
 * @returns "YYYY-MM-DD" (local).
 */
export function dayKey(day: Date): string {
  return `${String(day.getFullYear())}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
}

/**
 * Moment the entry of a day stands at in the feed.
 *
 * @param day - Any moment of the day.
 * @returns Local noon of the day.
 */
export function entryMoment(day: Date): Date {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate(), ENTRY_HOUR);
}

/**
 * Day of a manual feed item.
 *
 * @param item - Activity.
 * @returns Local midnight of its day, null when not a manual entry.
 */
export function manualDay(item: ActivityItem): Date | null {
  if (!item.id.startsWith(ID_PREFIX)) {
    return null;
  }
  const match = DAY_PATTERN.exec(item.id.slice(ID_PREFIX.length));
  if (match === null) {
    return null;
  }
  const [, year, month, day] = match.map(Number);
  return new Date(year ?? 0, (month ?? 1) - 1, day ?? 1);
}
