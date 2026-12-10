import {
  type SettingValue,
  TASK_PRIORITIES,
  type TaskDetail,
  type TaskSummary,
  type TaskUpsert,
} from '@domain/contracts';
import { daysBetween, parseLocalDate } from '@domain/time';

/** One priority level. */
export type Priority = (typeof TASK_PRIORITIES)[number];

/** Board filters (empty = no filter). */
export interface TaskFilters {
  readonly projects: readonly string[];
  readonly tags: readonly string[];
  readonly priorities: readonly number[];
  readonly showDone: boolean;
}

/** Urgency of a due date relative to today. */
export type DueTone = 'overdue' | 'today' | 'soon' | 'week' | 'later';

/** Timeline bucket. */
export interface TimelineGroup {
  readonly key: string;
  readonly label: string;
  readonly tone: DueTone;
  readonly tasks: readonly TaskDetail[];
}

/** Due date chip of a board card (`done` = completed, no alarm). */
export interface DueBadge {
  readonly label: string;
  readonly tone: DueTone | 'done';
  readonly date: string;
}

/** Task relations a card can render in full (otherwise a count, full list in the details). */
export const CARD_FIELDS = ['projects', 'tags', 'people', 'files'] as const;

/** One card relation. */
export type CardField = (typeof CARD_FIELDS)[number];

/** Relations rendered on cards when the setting is unset. */
export const DEFAULT_CARD_INLINE: readonly CardField[] = ['projects', 'tags', 'people'];

/** Default and bounds of the visible board columns setting. */
export const DEFAULT_VISIBLE_COLUMNS = 6;
export const MIN_VISIBLE_COLUMNS = 4;
export const MAX_VISIBLE_COLUMNS = 12;

const ISO_DATE_LENGTH = 10;
const SOON_DAYS = 1;
const WEEK_DAYS = 7;

/**
 * Priority level of a task (unknown values fall back to Low).
 *
 * @param value - Stored priority.
 * @returns Level.
 */
export function priorityOf(value: number): Priority {
  return TASK_PRIORITIES.find((priority) => priority.value === value) ?? TASK_PRIORITIES[1];
}

/**
 * Due day of a task.
 *
 * @param task - Task.
 * @returns `YYYY-MM-DD`, or `null`.
 */
export function dueDay(task: TaskSummary): string | null {
  return task.end_date === null ? null : task.end_date.slice(0, ISO_DATE_LENGTH);
}

/**
 * Whether a task matches the filters.
 *
 * @param task - Task.
 * @param filters - Filters.
 * @returns `true` when visible.
 */
export function matchesFilters(task: TaskDetail, filters: TaskFilters): boolean {
  if (!filters.showDone && task.completed !== null) {
    return false;
  }
  const projectOk =
    filters.projects.length === 0 ||
    task.projects.some((project) => filters.projects.includes(project));
  const tagOk = filters.tags.length === 0 || task.tags.some((tag) => filters.tags.includes(tag));
  const priorityOk = filters.priorities.length === 0 || filters.priorities.includes(task.priority);
  return projectOk && tagOk && priorityOk;
}

/**
 * Open dependencies blocking a task.
 *
 * @param task - Task.
 * @param byId - Every task by id.
 * @returns Blocking tasks.
 */
export function blockersOf(
  task: TaskSummary,
  byId: ReadonlyMap<string, TaskSummary>,
): TaskSummary[] {
  return task.dependencies
    .map((id) => byId.get(id))
    .filter((dependency): dependency is TaskSummary => dependency?.completed === null);
}

/**
 * Tasks that depend (directly or not) on a task: they cannot become its dependencies (cycle).
 *
 * @param taskId - Task id.
 * @param tasks - Every task.
 * @returns Ids of dependents.
 */
export function dependentsOf(taskId: string, tasks: readonly TaskSummary[]): Set<string> {
  const dependents = new Set<string>();
  const queue = [taskId];
  while (queue.length > 0) {
    const current = queue.shift();
    for (const task of tasks) {
      if (
        current !== undefined &&
        task.dependencies.includes(current) &&
        !dependents.has(task.id)
      ) {
        dependents.add(task.id);
        queue.push(task.id);
      }
    }
  }
  return dependents;
}

/**
 * Group tasks with a due date for the timeline (overdue first).
 *
 * @param tasks - Tasks.
 * @param today - Reference day.
 * @returns Groups by due day.
 */
export function timelineGroups(tasks: readonly TaskDetail[], today: Date): TimelineGroup[] {
  const groups = new Map<string, TaskDetail[]>();
  for (const task of tasks) {
    const day = dueDay(task);
    if (day !== null) {
      groups.set(day, [...(groups.get(day) ?? []), task]);
    }
  }
  return [...groups]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([key, list]) => {
      const days = daysBetween(today, parseLocalDate(key) ?? today);
      return { key, ...timelineLabel(days), tasks: list };
    });
}

/**
 * Urgency of a due date.
 *
 * @param days - Days until due (negative = overdue).
 * @returns Tone.
 */
export function dueTone(days: number): DueTone {
  if (days < 0) {
    return 'overdue';
  }
  if (days === 0) {
    return 'today';
  }
  if (days <= SOON_DAYS) {
    return 'soon';
  }
  return days <= WEEK_DAYS ? 'week' : 'later';
}

/**
 * Label and tone of a due date relative to today (timeline headers).
 *
 * @param days - Days until due.
 * @returns Label and tone.
 */
function timelineLabel(days: number): Pick<TimelineGroup, 'label' | 'tone'> {
  const tone = dueTone(days);
  const labels: Record<DueTone, string> = {
    overdue: `${String(-days)} day(s) overdue`,
    today: 'Today',
    soon: 'Tomorrow',
    week: `In ${String(days)} days`,
    later: `In ${String(days)} days`,
  };
  return { label: labels[tone], tone };
}

/**
 * Due date chip of a board card.
 *
 * @param task - Task.
 * @param today - Reference day.
 * @returns Badge, or `null` without due date.
 */
export function dueBadge(task: TaskSummary, today: Date): DueBadge | null {
  const date = dueDay(task);
  const due = date === null ? null : parseLocalDate(date);
  if (date === null || due === null) {
    return null;
  }
  const days = daysBetween(today, due);
  const tone = dueTone(days);
  if (task.completed !== null || tone === 'later') {
    return { label: date, tone: task.completed !== null ? 'done' : tone, date };
  }
  const labels: Record<Exclude<DueTone, 'later'>, string> = {
    overdue: `${String(-days)}d overdue`,
    today: 'Today',
    soon: 'Tomorrow',
    week: `In ${String(days)}d`,
  };
  return { label: labels[tone], tone, date };
}

/**
 * Open tasks past their due date.
 *
 * @param tasks - Tasks.
 * @param today - Reference day.
 * @returns Overdue count.
 */
export function overdueCount(tasks: readonly TaskSummary[], today: Date): number {
  return tasks.filter((task) => dueBadge(task, today)?.tone === 'overdue').length;
}

/**
 * Full replacement body of a task (PUT clears omitted relations upstream).
 *
 * @param task - Existing task.
 * @param patch - Changed fields.
 * @returns Upsert body.
 */
export function toUpsert(task: TaskDetail, patch: Partial<TaskUpsert> = {}): TaskUpsert {
  return {
    title: task.title,
    description: task.description,
    projects: task.projects,
    tags: task.tags,
    files: task.files,
    calendars: task.calendars,
    contacts: task.contacts,
    dependencies: task.dependencies,
    attachments: task.attachments ?? [],
    start_date: task.start_date,
    end_date: task.end_date,
    priority: task.priority,
    ...patch,
  };
}

/**
 * Sequence of neighbour swaps moving a column from one index to another.
 *
 * @param from - Current index.
 * @param to - Target index.
 * @returns Directions to apply in order.
 */
export function columnSwaps(from: number, to: number): ('left' | 'right')[] {
  const steps = Math.abs(to - from);
  return Array.from({ length: steps }, () => (to > from ? 'right' : 'left'));
}

/**
 * Relations rendered in full on cards.
 *
 * @param value - Stored `work_card_inline` setting.
 * @returns Known fields of the list (defaults when not a list).
 */
export function cardInlineFields(value: SettingValue | undefined): ReadonlySet<CardField> {
  if (!Array.isArray(value)) {
    return new Set(DEFAULT_CARD_INLINE);
  }
  return new Set(CARD_FIELDS.filter((field) => value.includes(field)));
}

/**
 * Number of columns sharing the board width.
 *
 * @param setting - Stored `work_max_visible_columns` setting.
 * @param columnCount - Columns of the board.
 * @returns Slots shown at once (the others scroll), at least `MIN_VISIBLE_COLUMNS`.
 */
export function visibleColumnCount(setting: number, columnCount: number): number {
  const limit = Number.isFinite(setting)
    ? Math.min(MAX_VISIBLE_COLUMNS, Math.max(MIN_VISIBLE_COLUMNS, Math.round(setting)))
    : DEFAULT_VISIBLE_COLUMNS;
  return Math.max(MIN_VISIBLE_COLUMNS, Math.min(limit, columnCount));
}

/**
 * Dotted placeholders filling the slots left empty by a small board (the add button takes the last).
 *
 * @param slots - Slots sharing the board width (`visibleColumnCount`).
 * @param columnCount - Columns of the board.
 * @returns Placeholder count, zero once the columns reach the add button slot.
 */
export function placeholderColumnCount(slots: number, columnCount: number): number {
  return Math.max(0, slots - columnCount - 1);
}
