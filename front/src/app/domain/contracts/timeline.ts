/** Kind of timeline event. */
export type TimelineKind = 'file' | 'task_due' | 'task_done' | 'time' | 'mail';

/** One dated item of a project or person timeline (`GET /timeline/...`). */
export interface TimelineEvent {
  readonly kind: TimelineKind;
  /** ISO date-time. */
  readonly date: string;
  readonly title: string;
  /** Hours (time), sender (mail), else null. */
  readonly detail: string | null;
  /** File path, task id, time entry id or mail id. */
  readonly ref: string;
}
