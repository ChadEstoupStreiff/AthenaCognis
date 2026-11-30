/** Scheduled send choice offered next to the Send button. */
export interface SendLaterPreset {
  readonly label: string;
  readonly at: Date;
}

const HOUR_MS = 3_600_000;
const MORNING_HOUR = 8;
const EVENING_HOUR = 18;
/** "This evening" is offered until this long before the evening hour. */
const EVENING_MARGIN_HOURS = 1;
const MONDAY = 1;
const MORNING_TIME = `${String(MORNING_HOUR).padStart(2, '0')}:00`;
const DAYS_PER_WEEK = 7;

/**
 * Copy of a day at a given hour (minutes and seconds cleared).
 *
 * @param day - Day.
 * @param hour - Hour (0-23).
 * @param addDays - Days to add.
 * @returns New date.
 */
function atHour(day: Date, hour: number, addDays = 0): Date {
  const date = new Date(day);
  date.setDate(date.getDate() + addDays);
  date.setHours(hour, 0, 0, 0);
  return date;
}

/**
 * Days until the next Monday (7 when today is Monday).
 *
 * @param now - Today.
 * @returns Days to add.
 */
function daysToMonday(now: Date): number {
  return (DAYS_PER_WEEK + MONDAY - now.getDay()) % DAYS_PER_WEEK || DAYS_PER_WEEK;
}

/**
 * Send-later presets: in one hour, this evening, tomorrow morning, next Monday morning.
 *
 * @param now - Current time.
 * @returns Presets, soonest first (no duplicate of tomorrow when it is Monday).
 */
export function sendLaterPresets(now: Date): SendLaterPreset[] {
  const presets: SendLaterPreset[] = [
    { label: 'In 1 hour', at: new Date(now.getTime() + HOUR_MS) },
  ];
  if (now.getHours() < EVENING_HOUR - EVENING_MARGIN_HOURS) {
    presets.push({
      label: `This evening ${String(EVENING_HOUR)}:00`,
      at: atHour(now, EVENING_HOUR),
    });
  }
  presets.push({ label: `Tomorrow ${MORNING_TIME}`, at: atHour(now, MORNING_HOUR, 1) });
  const mondayOffset = daysToMonday(now);
  if (mondayOffset > 1) {
    presets.push({
      label: `Monday ${MORNING_TIME}`,
      at: atHour(now, MORNING_HOUR, mondayOffset),
    });
  }
  return presets;
}

/**
 * Short local date and time of a scheduled send.
 *
 * @param at - Scheduled time.
 * @returns Like "Mon 2 Dec, 08:00".
 */
export function scheduleLabel(at: Date): string {
  return at.toLocaleString(undefined, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}
