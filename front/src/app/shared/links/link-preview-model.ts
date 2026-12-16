import { type ContactSummary, TASK_PRIORITIES, type Project } from '@domain/contracts';
import type { MeetingDetail } from '../../core/meetings/meetings.api';

const SECONDS_PER_MINUTE = 60;
const TRANSCRIPT_SEGMENTS = 4;
const SHOWN_TODOS = 4;
const PERCENT = 100;

/** Priority option of a task. */
export type TaskPriority = (typeof TASK_PRIORITIES)[number];

/** To-do list progress of a project. */
export interface TodoProgress {
  readonly done: number;
  readonly total: number;
  /** Done share, 0–100. */
  readonly percent: number;
  /** First items, open ones first. */
  readonly shown: Project['todo'];
}

/** Transcript line with its speaker name. */
export interface TranscriptLine {
  readonly speaker: string | null;
  readonly text: string;
}

/**
 * Priority option of a task priority value.
 *
 * @param value - Priority value.
 * @returns Option, or `undefined` for unknown values.
 */
export function taskPriority(value: number): TaskPriority | undefined {
  return TASK_PRIORITIES.find((option) => option.value === value);
}

/**
 * Whole minutes of a duration.
 *
 * @param seconds - Duration in seconds.
 * @returns Minutes, rounded.
 */
export function durationMinutes(seconds: number): number {
  return Math.round(seconds / SECONDS_PER_MINUTE);
}

/**
 * To-do progress of a project.
 *
 * @param project - Project.
 * @returns Counts, percent and first items.
 */
export function todoProgress(project: Project): TodoProgress {
  const total = project.todo.length;
  const done = project.todo.filter((item) => item.done).length;
  const ordered = [...project.todo].sort((left, right) => Number(left.done) - Number(right.done));
  return {
    done,
    total,
    percent: total === 0 ? 0 : Math.round((done / total) * PERCENT),
    shown: ordered.slice(0, SHOWN_TODOS),
  };
}

/**
 * Opening lines of a meeting transcript with speaker names.
 *
 * @param meeting - Meeting.
 * @returns First lines.
 */
export function transcriptStart(meeting: MeetingDetail): TranscriptLine[] {
  return meeting.segments.slice(0, TRANSCRIPT_SEGMENTS).map((segment) => ({
    speaker:
      segment.speaker === null ? null : (meeting.speakers[segment.speaker] ?? segment.speaker),
    text: segment.text,
  }));
}

/**
 * Distinct named speakers of a meeting.
 *
 * @param meeting - Meeting.
 * @returns Names.
 */
export function speakerNames(meeting: MeetingDetail): string[] {
  return [...new Set(Object.values(meeting.speakers).filter((name) => name.trim() !== ''))];
}

/**
 * Role and company of a person.
 *
 * @param contact - Person.
 * @returns `Role · Company`, or `Person` when both are missing.
 */
export function roleLine(contact: ContactSummary): string {
  const parts = [contact.role, contact.company].filter(
    (part): part is string => part !== null && part.trim() !== '',
  );
  return parts.length === 0 ? 'Person' : parts.join(' · ');
}
