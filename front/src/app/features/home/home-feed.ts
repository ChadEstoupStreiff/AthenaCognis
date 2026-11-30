import type {
  ActivityItem,
  CalendarRecord,
  DayState,
  DayStatus,
  MailSummary,
  Project,
} from '@domain/contracts';
import { addDays, daysBetween, formatLocalDate, parseLocalDate } from '@domain/time';

/** One line of the day schedule: an agenda event or a logged time record. */
export interface AgendaEntry {
  readonly id: string;
  /** Local `HH:MM`, null for all-day events and records without a start. */
  readonly time: string | null;
  /** Minutes since midnight (sort key), -1 when without time. */
  readonly minutes: number;
  readonly title: string;
  /** Duration, location or logged hours. */
  readonly detail: string;
  readonly kind: 'event' | 'record';
  /** Project of a time record, null for events. */
  readonly project: string | null;
  readonly tentative: boolean;
}

/** Open to-do item of a project. */
export interface ProjectTodo {
  readonly project: string;
  readonly color: string;
  readonly task: string;
}

/** State of one day of the activity strip. */
export type StripState = DayState | 'missing' | 'off' | 'pending';

/** One day of the activity strip. */
export interface StripDay {
  readonly day: string;
  /** Short weekday. */
  readonly label: string;
  readonly state: StripState;
  readonly title: string;
}

/** Quick action of the hero. */
export interface QuickAction {
  readonly label: string;
  readonly icon: string;
  readonly route: string;
  readonly query: Readonly<Record<string, string>>;
}

const MINUTES_PER_HOUR = 60;
const TIME_LENGTH = 5;
const ISO_DATE_LENGTH = 10;
const NO_TIME = -1;
const ALL_DAY_KIND = 'all_day';
const UTC_SUFFIX = 'Z';
const STRIP_DAYS = 14;
const WEEKDAY_FORMAT = new Intl.DateTimeFormat(undefined, { weekday: 'narrow' });
const DAY_FORMAT = new Intl.DateTimeFormat(undefined, {
  weekday: 'long',
  day: 'numeric',
  month: 'short',
});
const SHORT_DATE_FORMAT = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short' });
const STATE_TITLES: Readonly<Record<StripState, string>> = {
  generated: 'Activity generated',
  failed: 'Generation failed',
  running: 'Generating…',
  skipped: 'Skipped',
  missing: 'Not generated yet',
  off: 'Day off',
  pending: 'Today: generated after the day ends',
};

/** Shortcuts shown under the greeting. */
export const QUICK_ACTIONS: readonly QuickAction[] = [
  { label: 'Post-it', icon: 'pi pi-pen-to-square', route: '/notes', query: { create: '1' } },
  { label: 'Log time', icon: 'pi pi-clock', route: '/time', query: { log: '1' } },
  { label: 'Task', icon: 'pi pi-check-square', route: '/work', query: { newTask: '1' } },
  { label: 'Upload', icon: 'pi pi-cloud-upload', route: '/upload', query: {} },
  { label: 'Ask', icon: 'pi pi-comments', route: '/assistant', query: {} },
];

/**
 * Parse a naive UTC datetime from the backend.
 *
 * @param iso - ISO datetime without zone (UTC).
 * @returns Date.
 */
export function parseNaiveUtc(iso: string): Date {
  const zoned = /[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}${UTC_SUFFIX}`;
  return new Date(zoned);
}

/**
 * Local `HH:MM` of a date.
 *
 * @param date - Date.
 * @returns Time label.
 */
function clock(date: Date): string {
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
}

/**
 * Minutes since midnight of an `HH:MM` label.
 *
 * @param time - `HH:MM`, or null.
 * @returns Minutes, -1 when null or malformed.
 */
function minutesOf(time: string | null): number {
  const match = /^(\d{1,2}):(\d{2})/.exec(time ?? '');
  return match === null ? NO_TIME : Number(match[1]) * MINUTES_PER_HOUR + Number(match[2]);
}

/**
 * Agenda event as a schedule entry.
 *
 * @param item - Agenda activity.
 * @returns Entry.
 */
function eventEntry(item: ActivityItem): AgendaEntry {
  const allDay = item.kind === ALL_DAY_KIND;
  const time = allDay ? null : clock(parseNaiveUtc(item.occurred_at));
  const detail = [allDay ? 'All day' : item.details['duration'], item.details['location']]
    .filter((part): part is string => part !== undefined && part !== '')
    .join(' · ');
  return {
    id: item.id,
    time,
    minutes: minutesOf(time),
    title: item.title,
    detail,
    kind: 'event',
    project: null,
    tentative: item.details['status'] === 'tentative',
  };
}

/**
 * Logged time record as a schedule entry.
 *
 * @param record - Calendar record.
 * @returns Entry.
 */
function recordEntry(record: CalendarRecord): AgendaEntry {
  const time = record.startTime?.slice(0, TIME_LENGTH) ?? null;
  return {
    id: `record:${record.id}`,
    time,
    minutes: minutesOf(time),
    title: record.title,
    detail: `${String(record.hours)}h logged`,
    kind: 'record',
    project: record.project === '' ? null : record.project,
    tentative: false,
  };
}

/**
 * Tell whether an agenda event belongs to a day.
 *
 * All-day events carry their first day (no zone); the feed only returns events overlapping its
 * window, so an earlier all-day event is still ongoing on the window's first day.
 *
 * @param item - Agenda activity.
 * @param day - Local day `YYYY-MM-DD`.
 * @param includeOngoing - Keep all-day events that started before the day.
 * @returns True when shown on that day.
 */
function onDay(item: ActivityItem, day: string, includeOngoing: boolean): boolean {
  if (item.kind !== ALL_DAY_KIND) {
    return formatLocalDate(parseNaiveUtc(item.occurred_at)) === day;
  }
  const first = item.occurred_at.slice(0, ISO_DATE_LENGTH);
  return first === day || (includeOngoing && first < day);
}

/**
 * Schedule of one day: agenda events of that day and logged records, by start time.
 *
 * @param events - Agenda activities (any day of the feed window).
 * @param records - Time records of the day.
 * @param day - Local day `YYYY-MM-DD`.
 * @param includeOngoing - Keep all-day events that started before the day (first day of the window).
 * @returns Entries, all-day and untimed first.
 */
export function daySchedule(
  events: readonly ActivityItem[],
  records: readonly CalendarRecord[],
  day: string,
  includeOngoing: boolean,
): AgendaEntry[] {
  const dayEvents = events.filter((item) => onDay(item, day, includeOngoing));
  return [...dayEvents.map(eventEntry), ...records.map(recordEntry)].sort(
    (left, right) => left.minutes - right.minutes || left.title.localeCompare(right.title),
  );
}

/**
 * Position of the "now" marker in a schedule.
 *
 * @param entries - Sorted entries.
 * @param now - Current time.
 * @returns Index of the first entry after now (entries.length when all are past).
 */
export function nowIndex(entries: readonly AgendaEntry[], now: Date): number {
  const current = now.getHours() * MINUTES_PER_HOUR + now.getMinutes();
  const index = entries.findIndex((entry) => entry.minutes > current);
  return index === -1 ? entries.length : index;
}

/**
 * Mail worth handling: unread, needing a reply or flagged, in list order.
 *
 * @param messages - Priority view, newest first.
 * @param limit - Maximum rows.
 * @returns Messages.
 */
export function mailToHandle(messages: readonly MailSummary[], limit: number): MailSummary[] {
  return messages
    .filter((mail) => !mail.is_read || mail.needs_reply === true || mail.is_flagged)
    .slice(0, limit);
}

/**
 * Time of a message relative to now: `HH:MM` today, else a short date.
 *
 * @param iso - Message date.
 * @param now - Reference time.
 * @returns Label.
 */
export function mailWhen(iso: string, now: Date): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  return formatLocalDate(date) === formatLocalDate(now)
    ? clock(date)
    : SHORT_DATE_FORMAT.format(date);
}

/**
 * Open to-do items across projects, in project order.
 *
 * @param projects - Projects.
 * @param colorOf - Color per project.
 * @returns Items.
 */
export function openTodos(
  projects: readonly Project[],
  colorOf: (name: string) => string,
): ProjectTodo[] {
  return projects.flatMap((project) =>
    project.todo
      .filter((item) => !item.done && item.task.trim() !== '')
      .map((item) => ({ project: project.name, color: colorOf(project.name), task: item.task })),
  );
}

/**
 * First and last day of the activity strip.
 *
 * @param today - Reference day.
 * @returns `YYYY-MM-DD` bounds, today included.
 */
export function stripSpan(today: Date): { readonly first: string; readonly last: string } {
  return { first: formatLocalDate(addDays(today, 1 - STRIP_DAYS)), last: formatLocalDate(today) };
}

/**
 * State of one day of the strip.
 *
 * @param status - Backend status.
 * @param isToday - Day is today.
 * @returns State.
 */
function stripState(status: DayStatus, isToday: boolean): StripState {
  if (status.state !== null) {
    return status.state;
  }
  if (status.off !== null) {
    return 'off';
  }
  return isToday ? 'pending' : 'missing';
}

/**
 * Activity generation strip of the last two weeks.
 *
 * @param statuses - Statuses of the span.
 * @param today - Reference day.
 * @returns Days, oldest first.
 */
export function activityStrip(statuses: readonly DayStatus[], today: Date): StripDay[] {
  return statuses.flatMap((status) => {
    const date = parseLocalDate(status.day);
    if (date === null) {
      return [];
    }
    const state = stripState(status, daysBetween(date, today) === 0);
    const reason = status.reason ?? status.off;
    const title = `${DAY_FORMAT.format(date)} · ${STATE_TITLES[state]}${reason ? ` (${reason})` : ''}`;
    return [{ day: status.day, label: WEEKDAY_FORMAT.format(date), state, title }];
  });
}

/**
 * Count of past working days without generated activity.
 *
 * @param days - Strip days.
 * @returns Missing or failed days.
 */
export function missingDays(days: readonly StripDay[]): number {
  return days.filter((day) => day.state === 'missing' || day.state === 'failed').length;
}
