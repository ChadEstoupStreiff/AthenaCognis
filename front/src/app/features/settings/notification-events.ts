import type { NotificationEventType } from '@domain/contracts';
import { ALL_EVENTS } from './notifications';

/** Category of the event picker: events whose key starts with one of its groups. */
export interface EventCategory {
  readonly label: string;
  readonly icon: string;
  /** Key prefixes before the first dot (`mail` for `mail.received`). */
  readonly groups: readonly string[];
}

/** Box of the event picker. */
export interface EventBox {
  readonly key: string;
  readonly label: string;
  readonly caption: string;
  readonly icon: string;
}

/** Category with its boxes, as shown. */
export interface EventSection {
  readonly category: EventCategory;
  /** Wildcards selecting the whole category (`mail.*`). */
  readonly wildcards: readonly string[];
  readonly boxes: readonly EventBox[];
}

const OTHER_CATEGORY: EventCategory = { label: 'Other', icon: 'pi pi-ellipsis-h', groups: [] };

export const EVENT_CATEGORIES: readonly EventCategory[] = [
  { label: 'Mail', icon: 'pi pi-envelope', groups: ['mail'] },
  { label: 'Agenda & tasks', icon: 'pi pi-calendar', groups: ['calendar', 'task'] },
  { label: 'Activity', icon: 'pi pi-chart-line', groups: ['activity'] },
  { label: 'Jobs', icon: 'pi pi-cog', groups: ['job'] },
  { label: 'System', icon: 'pi pi-server', groups: ['update', 'system', 'digest'] },
];

const EVENT_ICONS: Readonly<Record<string, string>> = {
  'mail.received': 'pi pi-inbox',
  'mail.rule_matched': 'pi pi-filter',
  'mail.send_failed': 'pi pi-send',
  'mail.sync_failed': 'pi pi-sync',
  'calendar.event_soon': 'pi pi-calendar-clock',
  'task.due_soon': 'pi pi-clock',
  'task.due': 'pi pi-flag',
  'activity.generated': 'pi pi-file-check',
  'activity.failed': 'pi pi-exclamation-triangle',
  'job.completed': 'pi pi-check-circle',
  'job.failed': 'pi pi-times-circle',
  'update.available': 'pi pi-cloud-download',
  'system.disk_low': 'pi pi-database',
  'digest.daily': 'pi pi-sun',
};

/**
 * Group of an event key.
 *
 * @param key - Event key.
 * @returns Text before the first dot.
 */
function groupOf(key: string): string {
  return key.split('.')[0] ?? key;
}

/**
 * Category of an event key.
 *
 * @param key - Event key.
 * @returns Its category, Other when none claims its group.
 */
function categoryOf(key: string): EventCategory {
  const group = groupOf(key);
  return EVENT_CATEGORIES.find((category) => category.groups.includes(group)) ?? OTHER_CATEGORY;
}

/**
 * Sort the catalog events into categories, in category order, empty categories dropped.
 *
 * @param events - Catalog events.
 * @returns Sections with their boxes.
 */
export function eventSections(events: readonly NotificationEventType[]): EventSection[] {
  return [...EVENT_CATEGORIES, OTHER_CATEGORY]
    .map((category) => {
      const listed = events.filter((event) => categoryOf(event.key) === category);
      const groups = [...new Set(listed.map((event) => groupOf(event.key)))];
      return {
        category,
        wildcards: groups.map((group) => `${group}.*`),
        boxes: listed.map((event) => ({
          key: event.key,
          label: event.label,
          caption: event.description,
          icon: EVENT_ICONS[event.key] ?? category.icon,
        })),
      };
    })
    .filter((section) => section.boxes.length > 0);
}

/**
 * Tell whether a wildcard of the selection already covers an event.
 *
 * @param selection - Selected keys and wildcards.
 * @param key - Event key.
 * @returns True when `*` or its `group.*` is selected.
 */
export function coveredByWildcard(selection: readonly string[], key: string): boolean {
  return selection.includes(ALL_EVENTS) || selection.includes(`${groupOf(key)}.*`);
}

/**
 * Tell whether every wildcard of a section is selected.
 *
 * @param selection - Selected keys and wildcards.
 * @param section - Section.
 * @returns True when the whole category is picked.
 */
export function sectionSelected(selection: readonly string[], section: EventSection): boolean {
  return section.wildcards.every((wildcard) => selection.includes(wildcard));
}

/**
 * Add or remove one event.
 *
 * @param selection - Selected keys and wildcards.
 * @param key - Event key.
 * @returns New selection.
 */
export function toggleEvent(selection: readonly string[], key: string): string[] {
  return selection.includes(key) ? selection.filter((item) => item !== key) : [...selection, key];
}

/**
 * Pick or unpick a whole category; picking it drops its single events.
 *
 * @param selection - Selected keys and wildcards.
 * @param section - Section.
 * @returns New selection.
 */
export function toggleSection(selection: readonly string[], section: EventSection): string[] {
  const owned = new Set([...section.wildcards, ...section.boxes.map((box) => box.key)]);
  const rest = selection.filter((item) => !owned.has(item));
  return sectionSelected(selection, section) ? rest : [...rest, ...section.wildcards];
}

/**
 * Pick or unpick every event; picking it drops everything else.
 *
 * @param selection - Selected keys and wildcards.
 * @returns New selection.
 */
export function toggleAll(selection: readonly string[]): string[] {
  return selection.includes(ALL_EVENTS) ? [] : [ALL_EVENTS];
}

/**
 * Human label of a selected key or wildcard.
 *
 * @param item - Key, `group.*` or `*`.
 * @param events - Catalog events.
 * @returns Label.
 */
export function selectionLabel(item: string, events: readonly NotificationEventType[]): string {
  if (item === ALL_EVENTS) {
    return 'Every event';
  }
  if (item.endsWith('.*')) {
    return `Every ${categoryOf(item.slice(0, -1)).label} event (${item})`;
  }
  return events.find((event) => event.key === item)?.label ?? item;
}
