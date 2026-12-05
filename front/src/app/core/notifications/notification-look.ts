/** Icon and accent of one notification kind, matching the phone/chat channels. */
export interface NotificationLook {
  /** PrimeIcons class. */
  readonly icon: string;
  /** Tone name, styled by the bell (`--look-<tone>`). */
  readonly tone: 'blue' | 'purple' | 'orange' | 'red' | 'green' | 'teal' | 'yellow' | 'gray';
}

const FAILURE: NotificationLook = { icon: 'pi pi-exclamation-triangle', tone: 'red' };
const DEFAULT: NotificationLook = { icon: 'pi pi-bell', tone: 'gray' };

const LOOK_BY_EVENT: Readonly<Record<string, NotificationLook>> = {
  'mail.received': { icon: 'pi pi-envelope', tone: 'blue' },
  'mail.rule_matched': { icon: 'pi pi-tag', tone: 'blue' },
  'calendar.event_soon': { icon: 'pi pi-calendar', tone: 'purple' },
  'task.due_soon': { icon: 'pi pi-clock', tone: 'orange' },
  'task.due': { icon: 'pi pi-flag', tone: 'red' },
  'activity.generated': { icon: 'pi pi-chart-bar', tone: 'teal' },
  'job.completed': { icon: 'pi pi-check-circle', tone: 'green' },
  'update.available': { icon: 'pi pi-arrow-circle-up', tone: 'blue' },
  'system.disk_low': { icon: 'pi pi-server', tone: 'red' },
  'digest.daily': { icon: 'pi pi-sun', tone: 'yellow' },
};

/**
 * Look of a notification kind (every failure looks the same).
 *
 * @param event - Event key.
 * @returns Icon and tone, the bell for unknown kinds.
 */
export function notificationLook(event: string): NotificationLook {
  const known = LOOK_BY_EVENT[event];
  if (known) {
    return known;
  }
  return event.endsWith('_failed') || event.endsWith('.failed') ? FAILURE : DEFAULT;
}
