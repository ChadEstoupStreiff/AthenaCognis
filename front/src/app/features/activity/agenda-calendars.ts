import type { AgendaCalendar } from '@domain/contracts';

/** Entry added by "Add calendar": unnamed, no link, all-day kept, people shared. */
export const NEW_CALENDAR: AgendaCalendar = {
  name: '',
  link: '',
  skip_all_day: false,
  share_people: true,
};

/**
 * Read one stored calendar entry.
 *
 * @param item - Stored item.
 * @returns Calendar, null when not an object.
 */
function calendarOf(item: unknown): AgendaCalendar | null {
  if (typeof item !== 'object' || item === null || Array.isArray(item)) {
    return null;
  }
  const entry = item as Readonly<Record<string, unknown>>;
  return {
    name: typeof entry['name'] === 'string' ? entry['name'] : '',
    link: typeof entry['link'] === 'string' ? entry['link'] : '',
    skip_all_day: entry['skip_all_day'] === true,
    share_people: entry['share_people'] !== false,
  };
}

/**
 * Calendars of a stored "calendars" setting.
 *
 * @param value - Stored value (any shape).
 * @returns Valid entries, in order; empty when not a list.
 */
export function calendarsOf(value: unknown): AgendaCalendar[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.map(calendarOf).filter((calendar): calendar is AgendaCalendar => calendar !== null);
}

/**
 * Change one calendar of a list.
 *
 * @param calendars - Current list.
 * @param index - Position of the calendar.
 * @param change - Fields to set.
 * @returns New list.
 */
export function updateCalendar(
  calendars: readonly AgendaCalendar[],
  index: number,
  change: Partial<AgendaCalendar>,
): AgendaCalendar[] {
  return calendars.map((calendar, position) =>
    position === index ? { ...calendar, ...change } : calendar,
  );
}

/**
 * Drop one calendar of a list.
 *
 * @param calendars - Current list.
 * @param index - Position of the calendar.
 * @returns New list.
 */
export function removeCalendar(
  calendars: readonly AgendaCalendar[],
  index: number,
): AgendaCalendar[] {
  return calendars.filter((_, position) => position !== index);
}
