/** One part of the morning digest (`DIGEST_SECTIONS` in back/.../notifications/defaults.py). */
export interface DigestPart {
  readonly key: string;
  readonly label: string;
  readonly caption: string;
  readonly icon: string;
}

/** Category of the part picker, with its parts in display order. */
export interface DigestPartCategory {
  readonly label: string;
  readonly icon: string;
  readonly parts: readonly DigestPart[];
}

export const DIGEST_PART_CATEGORIES: readonly DigestPartCategory[] = [
  {
    label: 'Mail',
    icon: 'pi pi-envelope',
    parts: [
      {
        key: 'mail',
        label: 'Unread mail',
        caption: 'Unread counts and the most important senders.',
        icon: 'pi pi-inbox',
      },
      {
        key: 'mail_reply',
        label: 'To answer',
        caption: 'Mail of the last 2 weeks waiting for your reply.',
        icon: 'pi pi-reply',
      },
      {
        key: 'outbox',
        label: 'Outbox',
        caption: 'Mail scheduled to leave today and failed sends.',
        icon: 'pi pi-send',
      },
    ],
  },
  {
    label: 'Planning',
    icon: 'pi pi-calendar',
    parts: [
      {
        key: 'agenda',
        label: 'Agenda',
        caption: "Today's events of the linked calendars.",
        icon: 'pi pi-calendar-clock',
      },
      {
        key: 'tasks',
        label: 'Tasks',
        caption: 'Due today, overdue, and counts of what comes next.',
        icon: 'pi pi-flag',
      },
      {
        key: 'week',
        label: 'Week ahead',
        caption: 'Deadlines of the next 7 days, one line per day.',
        icon: 'pi pi-calendar-plus',
      },
    ],
  },
  {
    label: 'Work',
    icon: 'pi pi-briefcase',
    parts: [
      {
        key: 'boards',
        label: 'Boards',
        caption: 'Top 4 cards of each column by priority, yesterday’s moves.',
        icon: 'pi pi-th-large',
      },
      {
        key: 'projects',
        label: 'Project to-dos',
        caption: 'Open to-do items of each project.',
        icon: 'pi pi-list-check',
      },
      {
        key: 'notes',
        label: 'Notes',
        caption: 'File notes written yesterday.',
        icon: 'pi pi-pen-to-square',
      },
    ],
  },
  {
    label: 'Activity',
    icon: 'pi pi-chart-line',
    parts: [
      {
        key: 'activity',
        label: 'Time tracked',
        caption: 'Hours tracked yesterday and over the last 7 days, top projects.',
        icon: 'pi pi-stopwatch',
      },
      {
        key: 'activity_summary',
        label: "Yesterday's summary",
        caption: 'Start of the daily note the Activity page generated for yesterday.',
        icon: 'pi pi-sparkles',
      },
      {
        key: 'activity_status',
        label: 'Generation status',
        caption: 'Days generated, failed or missing over the last week, with reasons.',
        icon: 'pi pi-sync',
      },
      {
        key: 'activity_journal',
        label: 'Journal reminder',
        caption: 'Whether you wrote yesterday’s manual journal entry.',
        icon: 'pi pi-book',
      },
      {
        key: 'activity_sources',
        label: 'Sources',
        caption: 'Activity sources turned on and off.',
        icon: 'pi pi-link',
      },
    ],
  },
  {
    label: 'System',
    icon: 'pi pi-server',
    parts: [
      {
        key: 'jobs',
        label: 'Background jobs',
        caption: 'OCR, summaries, transcriptions waiting or failed yesterday.',
        icon: 'pi pi-cog',
      },
      {
        key: 'ai_usage',
        label: 'AI usage',
        caption: 'Requests and tokens of yesterday, busiest features.',
        icon: 'pi pi-microchip-ai',
      },
      {
        key: 'system',
        label: 'Disk & updates',
        caption: 'Storage used and whether a new version is out.',
        icon: 'pi pi-database',
      },
    ],
  },
  {
    label: 'Extras',
    icon: 'pi pi-star',
    parts: [
      {
        key: 'daily_text',
        label: 'Text of the day',
        caption: 'Quote, motivation or joke (kind and language of Settings → Home).',
        icon: 'pi pi-comment',
      },
    ],
  },
];

/** Every part, in display order. */
export const DIGEST_PARTS: readonly DigestPart[] = DIGEST_PART_CATEGORIES.flatMap(
  (category) => category.parts,
);

/** Parts picked when the setting is unset (`DEFAULT_DIGEST_SECTIONS` in defaults.py). */
export const DEFAULT_DIGEST_PARTS: readonly string[] = ['mail', 'agenda', 'tasks'];

/**
 * Keep known parts, once each, in display order.
 *
 * @param keys - Picked keys.
 * @returns Clean selection.
 */
export function orderParts(keys: readonly string[]): string[] {
  return DIGEST_PARTS.map((part) => part.key).filter((key) => keys.includes(key));
}

/**
 * Pick or unpick one part.
 *
 * @param selection - Picked keys.
 * @param key - Part key.
 * @returns New selection.
 */
export function togglePart(selection: readonly string[], key: string): string[] {
  const next = selection.includes(key)
    ? selection.filter((item) => item !== key)
    : [...selection, key];
  return orderParts(next);
}

/**
 * Tell whether every part of a category is picked.
 *
 * @param selection - Picked keys.
 * @param category - Category.
 * @returns True when all are picked.
 */
export function categoryPicked(
  selection: readonly string[],
  category: DigestPartCategory,
): boolean {
  return category.parts.every((part) => selection.includes(part.key));
}

/**
 * Pick a whole category, or unpick it when it is already fully picked.
 *
 * @param selection - Picked keys.
 * @param category - Category.
 * @returns New selection.
 */
export function toggleCategory(
  selection: readonly string[],
  category: DigestPartCategory,
): string[] {
  const keys = category.parts.map((part) => part.key);
  return categoryPicked(selection, category)
    ? orderParts(selection.filter((key) => !keys.includes(key)))
    : orderParts([...selection, ...keys]);
}

/**
 * Pick every part, or none when all are already picked.
 *
 * @param selection - Picked keys.
 * @returns New selection.
 */
export function toggleEveryPart(selection: readonly string[]): string[] {
  return orderParts(selection).length === DIGEST_PARTS.length
    ? []
    : DIGEST_PARTS.map((part) => part.key);
}

/**
 * Label of a part key.
 *
 * @param key - Part key.
 * @returns Label, the key when unknown.
 */
export function partLabel(key: string): string {
  return DIGEST_PARTS.find((part) => part.key === key)?.label ?? key;
}
