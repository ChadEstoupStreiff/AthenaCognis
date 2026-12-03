import type { NotificationEventType } from '@domain/contracts';
import {
  coveredByWildcard,
  eventSections,
  selectionLabel,
  toggleAll,
  toggleEvent,
  toggleSection,
} from './notification-events';

/**
 * Catalog event with only a key and a label.
 *
 * @param key - Event key.
 * @param label - Label.
 * @returns Event type.
 */
function event(key: string, label: string): NotificationEventType {
  return {
    key,
    label,
    description: `${label} caption`,
    fields: [],
    default_title: '',
    default_message: '',
  };
}

const EVENTS = [
  event('task.due', 'Task due'),
  event('mail.received', 'Mail received'),
  event('calendar.event_soon', 'Meeting soon'),
  event('custom.thing', 'Custom'),
];

describe('Notification event picker', () => {
  it('sorts events into ordered categories with icons and wildcards', () => {
    const sections = eventSections(EVENTS);
    expect(sections.map((section) => section.category.label)).toEqual([
      'Mail',
      'Agenda & tasks',
      'Other',
    ]);
    expect(sections[1]?.wildcards).toEqual(['task.*', 'calendar.*']);
    expect(sections[0]?.boxes[0]).toEqual({
      key: 'mail.received',
      label: 'Mail received',
      caption: 'Mail received caption',
      icon: 'pi pi-inbox',
    });
    expect(sections[2]?.boxes[0]?.icon).toBe('pi pi-ellipsis-h');
  });

  it('toggles events, whole categories and every event', () => {
    const agenda = eventSections(EVENTS)[1];
    if (agenda === undefined) {
      throw new Error('Agenda section missing');
    }
    expect(toggleEvent([], 'task.due')).toEqual(['task.due']);
    expect(toggleEvent(['task.due'], 'task.due')).toEqual([]);
    const picked = toggleSection(['task.due', 'mail.received'], agenda);
    expect(picked).toEqual(['mail.received', 'task.*', 'calendar.*']);
    expect(coveredByWildcard(picked, 'task.due')).toBe(true);
    expect(coveredByWildcard(picked, 'custom.thing')).toBe(false);
    expect(toggleSection(picked, agenda)).toEqual(['mail.received']);
    expect(toggleAll(picked)).toEqual(['*']);
    expect(toggleAll(['*'])).toEqual([]);
    expect(coveredByWildcard(['*'], 'custom.thing')).toBe(true);
  });

  it('labels picked keys and wildcards', () => {
    expect(selectionLabel('*', EVENTS)).toBe('Every event');
    expect(selectionLabel('task.*', EVENTS)).toBe('Every Agenda & tasks event (task.*)');
    expect(selectionLabel('mail.received', EVENTS)).toBe('Mail received');
    expect(selectionLabel('gone.event', EVENTS)).toBe('gone.event');
  });
});
