import type {
  NotificationCondition,
  NotificationEndpoint,
  NotificationEndpointKind,
  NotificationOperator,
  NotificationPriority,
  NotificationRoute,
} from '@domain/contracts';

/** Settings read by `back/src/controllers/notifications/config.py`. */
export const NOTIFICATIONS_ENABLED_KEY = 'notifications_enabled';
export const NOTIFICATION_ENDPOINTS_KEY = 'notification_endpoints';
export const NOTIFICATION_ROUTES_KEY = 'notification_routes';
export const TASK_LEAD_KEY = 'notification_task_lead_minutes';
export const CALENDAR_LEAD_KEY = 'notification_calendar_lead_minutes';
export const DIGEST_TIME_KEY = 'notification_digest_time';
export const DIGEST_SECTIONS_KEY = 'notification_digest_sections';
export const DIGEST_AI_KEY = 'notification_digest_ai';
export const DIGEST_AI_INSTRUCTION_KEY = 'notification_digest_ai_instruction';
/** Longest digest AI instruction (`MAX_INSTRUCTION_CHARS` in digest_ai.py). */
export const MAX_DIGEST_INSTRUCTION_CHARS = 1000;
export const DISK_THRESHOLD_KEY = 'notification_disk_threshold_percent';
/** Built-in endpoint: the bell of the app (`back/src/controllers/notifications/defaults.py`). */
export const APP_ENDPOINT_KIND = 'app';

/** Route listening to every event but tests. */
export const ALL_EVENTS = '*';
const ID_RADIX = 36;
const URL_PATTERN = /^https?:\/\/\S+$/i;

export const OPERATORS: {
  readonly value: NotificationOperator;
  readonly label: string;
}[] = [
  { value: 'contains', label: 'contains' },
  { value: 'not_contains', label: 'does not contain' },
  { value: 'equals', label: 'is' },
  { value: 'not_equals', label: 'is not' },
  { value: 'starts_with', label: 'starts with' },
  { value: 'regex', label: 'matches regex' },
];

export const PRIORITIES: {
  readonly value: NotificationPriority;
  readonly label: string;
}[] = [
  { value: 'low', label: 'Low' },
  { value: 'normal', label: 'Normal' },
  { value: 'high', label: 'High' },
];

/** Item with an identifier. */
interface Identified {
  readonly id: string;
}

/**
 * Object view of an unknown value.
 *
 * @param item - Stored item.
 * @returns Record, or null when not an object.
 */
function recordOf(item: unknown): Record<string, unknown> | null {
  return typeof item === 'object' && item !== null && !Array.isArray(item)
    ? (item as Record<string, unknown>)
    : null;
}

/**
 * String value of a record.
 *
 * @param record - Record.
 * @param key - Key.
 * @returns String, empty when missing.
 */
function textOf(record: Record<string, unknown>, key: string): string {
  const value = record[key];
  return typeof value === 'string' ? value : '';
}

/**
 * Strings of a list value.
 *
 * @param value - Stored value.
 * @returns Strings.
 */
function stringsOf(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : [];
}

/**
 * Parse a stored list, dropping items without an id.
 *
 * @param value - Setting value.
 * @param read - Reader of one record.
 * @returns Items.
 */
function parseList<T>(value: unknown, read: (record: Record<string, unknown>) => T): T[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value
    .map(recordOf)
    .filter(
      (record): record is Record<string, unknown> => record !== null && textOf(record, 'id') !== '',
    )
    .map(read);
}

/**
 * Read the stored endpoints.
 *
 * @param value - Setting value.
 * @returns Endpoints.
 */
export function parseEndpoints(value: unknown): NotificationEndpoint[] {
  return parseList(value, (record) => {
    const options = recordOf(record['options']) ?? {};
    return {
      id: textOf(record, 'id'),
      name: textOf(record, 'name'),
      kind: textOf(record, 'kind'),
      enabled: record['enabled'] !== false,
      options: Object.fromEntries(Object.keys(options).map((key) => [key, textOf(options, key)])),
    };
  });
}

/**
 * Read one stored condition.
 *
 * @param item - Stored item.
 * @returns Condition, null when invalid.
 */
function parseCondition(item: unknown): NotificationCondition | null {
  const record = recordOf(item);
  const operator =
    record === null ? undefined : OPERATORS.find((op) => op.value === record['operator']);
  if (record === null || operator === undefined) {
    return null;
  }
  return {
    field: textOf(record, 'field'),
    operator: operator.value,
    value: textOf(record, 'value'),
  };
}

/**
 * Read the stored routes.
 *
 * @param value - Setting value.
 * @returns Routes.
 */
export function parseRoutes(value: unknown): NotificationRoute[] {
  return parseList(value, (record) => {
    const priority = PRIORITIES.find((item) => item.value === record['priority']);
    const conditions = Array.isArray(record['conditions']) ? record['conditions'] : [];
    return {
      id: textOf(record, 'id'),
      name: textOf(record, 'name'),
      enabled: record['enabled'] !== false,
      events: stringsOf(record['events']),
      conditions: conditions
        .map(parseCondition)
        .filter((condition): condition is NotificationCondition => condition !== null),
      match: record['match'] === 'any' ? 'any' : 'all',
      endpoints: stringsOf(record['endpoints']),
      priority: priority?.value ?? 'normal',
      title: textOf(record, 'title'),
      message: textOf(record, 'message'),
    };
  });
}

/**
 * Identifier of a new item (never reused).
 *
 * @param prefix - Item kind.
 * @param now - Timestamp in milliseconds.
 * @returns Identifier.
 */
export function newId(prefix: string, now: number): string {
  return `${prefix}-${now.toString(ID_RADIX)}`;
}

/**
 * Add an item, or replace the one with the same id.
 *
 * @param items - Current items.
 * @param saved - Item.
 * @returns New list.
 */
export function upsertById<T extends Identified>(items: readonly T[], saved: T): T[] {
  return items.some((item) => item.id === saved.id)
    ? items.map((item) => (item.id === saved.id ? saved : item))
    : [...items, saved];
}

/**
 * Drop a deleted endpoint from every route.
 *
 * @param routes - Routes.
 * @param endpointId - Deleted endpoint.
 * @returns Routes without it.
 */
export function withoutEndpoint(
  routes: readonly NotificationRoute[],
  endpointId: string,
): NotificationRoute[] {
  return routes.map((route) => ({
    ...route,
    endpoints: route.endpoints.filter((id) => id !== endpointId),
  }));
}

/**
 * First problem of an endpoint.
 *
 * @param endpoint - Endpoint.
 * @param kind - Its kind.
 * @returns Message, or null when it can be saved.
 */
export function endpointError(
  endpoint: NotificationEndpoint,
  kind: NotificationEndpointKind | undefined,
): string | null {
  if (kind === undefined) {
    return 'Pick a kind.';
  }
  if (endpoint.name.trim() === '') {
    return 'A name is required.';
  }
  const missing = kind.fields.find(
    (field) => field.required && (endpoint.options[field.key] ?? '').trim() === '',
  );
  if (missing !== undefined) {
    return `${missing.label} is required.`;
  }
  const badUrl = kind.fields.find((field) => {
    const value = (endpoint.options[field.key] ?? '').trim();
    return field.is_url && value !== '' && !URL_PATTERN.test(value);
  });
  return badUrl === undefined ? null : `${badUrl.label} must start with http:// or https://.`;
}

/**
 * First problem of a route.
 *
 * @param route - Route.
 * @returns Message, or null when it can be saved.
 */
export function routeError(route: NotificationRoute): string | null {
  if (route.name.trim() === '') {
    return 'A name is required.';
  }
  if (route.events.length === 0) {
    return 'Pick at least one event.';
  }
  if (route.endpoints.length === 0) {
    return 'Pick at least one endpoint.';
  }
  const empty = route.conditions.find((condition) => condition.field.trim() === '');
  return empty === undefined ? null : 'Every condition needs a field.';
}
