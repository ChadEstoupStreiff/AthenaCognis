import {
  GENERATION_SPANS,
  type GenerationSpan,
  type JobState,
  type JobTask,
} from '@domain/contracts';
import { latestRuns } from '../../core/jobs/jobs-overview';

/** Generations listed by default. */
export const RECENT_GENERATIONS_LIMIT = 10;

const KEY_SEPARATOR = '/';
/** Length of the day part of a task date (`YYYY-MM-DD HH:MM:SS`). */
const DAY_LENGTH = 10;
const SPANS: ReadonlySet<string> = new Set(GENERATION_SPANS);

/** One generated period, as listed in the Activity sidebar. */
export interface RecentGeneration {
  /** Job key, `<span>/<first day>`. */
  readonly key: string;
  readonly span: GenerationSpan;
  /** First day of the period, `YYYY-MM-DD`. */
  readonly day: string;
  readonly label: string;
  readonly state: JobState;
  /** When the latest run was queued, `YYYY-MM-DD HH:MM:SS`. */
  readonly added: string;
}

/** Generations queued on one day. */
export interface RecentGenerationDay {
  /** `YYYY-MM-DD`. */
  readonly day: string;
  readonly items: readonly RecentGeneration[];
}

/**
 * Read a generation task.
 *
 * @param task - Task of the Activity generation service.
 * @returns Generation, null when its key is not `<span>/<day>`.
 */
function generationOf(task: JobTask): RecentGeneration | null {
  const [span = '', day = ''] = task.file.split(KEY_SEPARATOR);
  if (!SPANS.has(span) || day === '') {
    return null;
  }
  return {
    key: task.file,
    span: span as GenerationSpan,
    day,
    label: task.label ?? task.file,
    state: task.state,
    added: task.added,
  };
}

/**
 * Latest generations, one per period, newest first.
 *
 * @param tasks - Task history of the Activity generation service.
 * @param limit - Most generations kept.
 * @returns Generations.
 */
export function recentGenerations(
  tasks: readonly JobTask[],
  limit: number = RECENT_GENERATIONS_LIMIT,
): RecentGeneration[] {
  return latestRuns(tasks)
    .map(generationOf)
    .filter((item): item is RecentGeneration => item !== null)
    .sort((left, right) => right.added.localeCompare(left.added))
    .slice(0, limit);
}

/**
 * Group generations by the day they were queued, keeping their order.
 *
 * @param generations - Generations, newest first.
 * @returns Days, newest first.
 */
export function groupGenerationsByDay(
  generations: readonly RecentGeneration[],
): RecentGenerationDay[] {
  const byDay = new Map<string, RecentGeneration[]>();
  for (const item of generations) {
    const day = item.added.slice(0, DAY_LENGTH);
    byDay.set(day, [...(byDay.get(day) ?? []), item]);
  }
  return [...byDay.entries()].map(([day, items]) => ({ day, items }));
}
