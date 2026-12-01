import type { TimelineEvent, TimelineKind } from '@domain/contracts';

const MONTH_KEY_LENGTH = 7;
const DAY_LENGTH = 10;

/** Label and icon of an event kind. */
export interface KindMeta {
  readonly label: string;
  readonly icon: string;
}

/** Display of each kind, in filter order. */
export const TIMELINE_KINDS: Readonly<Record<TimelineKind, KindMeta>> = {
  file: { label: 'Files', icon: 'pi pi-file' },
  task_due: { label: 'Due', icon: 'pi pi-flag' },
  task_done: { label: 'Done', icon: 'pi pi-check-circle' },
  time: { label: 'Time', icon: 'pi pi-clock' },
  mail: { label: 'Mail', icon: 'pi pi-envelope' },
};

/** Events of one month. */
export interface TimelineMonth {
  /** `YYYY-MM`. */
  readonly key: string;
  readonly events: readonly TimelineEvent[];
}

/**
 * Group events by month, keeping their order and only the wanted kinds.
 *
 * @param events - Events, newest first.
 * @param hidden - Kinds filtered out.
 * @returns Months in event order.
 */
export function groupByMonth(
  events: readonly TimelineEvent[],
  hidden: ReadonlySet<TimelineKind>,
): TimelineMonth[] {
  const months: { key: string; events: TimelineEvent[] }[] = [];
  for (const event of events) {
    if (hidden.has(event.kind)) {
      continue;
    }
    const key = event.date.slice(0, MONTH_KEY_LENGTH);
    const last = months.at(-1);
    if (last?.key === key) {
      last.events.push(event);
    } else {
      months.push({ key, events: [event] });
    }
  }
  return months;
}

/**
 * Count events per kind.
 *
 * @param events - Events.
 * @returns Count per kind present.
 */
export function countByKind(events: readonly TimelineEvent[]): Map<TimelineKind, number> {
  const counts = new Map<TimelineKind, number>();
  for (const event of events) {
    counts.set(event.kind, (counts.get(event.kind) ?? 0) + 1);
  }
  return counts;
}

/**
 * Day of an event.
 *
 * @param event - Event.
 * @returns `YYYY-MM-DD`.
 */
export function eventDay(event: TimelineEvent): string {
  return event.date.slice(0, DAY_LENGTH);
}
