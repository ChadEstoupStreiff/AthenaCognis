import type { MeetingSegment, MeetingStatus, SpeakerGuess } from '../../core/meetings/meetings.api';

const SECONDS_PER_MINUTE = 60;
const SECONDS_PER_HOUR = 3600;
const PAD = 2;
const SPEAKER_LABEL = /^SPEAKER_(\d+)$/;
const NOT_LETTER = /[^\p{L}]/gu;
const MEETING_PROJECT_KEY = 'meeting';

/** Tag look of each status. */
export const STATUS_LOOK: Readonly<
  Record<
    MeetingStatus,
    { label: string; severity: 'secondary' | 'info' | 'warn' | 'success' | 'danger' }
  >
> = {
  new: { label: 'Not transcribed', severity: 'secondary' },
  recording: { label: 'Recording', severity: 'danger' },
  interrupted: { label: 'Interrupted', severity: 'warn' },
  processing: { label: 'Processing', severity: 'info' },
  ready: { label: 'Ready', severity: 'success' },
  failed: { label: 'Failed', severity: 'danger' },
};

/**
 * Format a position as `M:SS` or `H:MM:SS`.
 *
 * @param seconds - Position.
 * @returns Clock text.
 */
export function formatClock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / SECONDS_PER_HOUR);
  const minutes = Math.floor((total % SECONDS_PER_HOUR) / SECONDS_PER_MINUTE);
  const secs = String(total % SECONDS_PER_MINUTE).padStart(PAD, '0');
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(PAD, '0')}:${secs}`;
  }
  return `${minutes}:${secs}`;
}

/**
 * Display name of a speaker (mirrors the backend Markdown).
 *
 * @param label - Speaker label, `null` when unknown.
 * @param names - Names given by the user.
 * @returns Name.
 */
export function speakerName(label: string | null, names: Readonly<Record<string, string>>): string {
  if (label === null) {
    return 'Unknown speaker';
  }
  const given = names[label]?.trim();
  if (given) {
    return given;
  }
  const match = SPEAKER_LABEL.exec(label);
  return match ? `Speaker ${Number(match[1]) + 1}` : label;
}

/** Mark of a guessed name until the user confirms it ("Ada?"). */
export const GUESS_MARK = '?';
/** Speaker reference in the AI notes. */
const SPEAKER_REF = /\{\{(SPEAKER_\d+)\}\}/g;

/**
 * Shown names: given by the user, else guessed ("Ada?").
 *
 * @param names - Names given by the user.
 * @param guesses - Guessed names.
 * @returns Name per label.
 */
export function displayNames(
  names: Readonly<Record<string, string>>,
  guesses: Readonly<Record<string, SpeakerGuess>>,
): Record<string, string> {
  const merged: Record<string, string> = {};
  for (const [label, guess] of Object.entries(guesses)) {
    merged[label] = `${guess.name}${GUESS_MARK}`;
  }
  for (const [label, name] of Object.entries(names)) {
    if (name.trim()) {
      merged[label] = name;
    }
  }
  return merged;
}

/**
 * Replace the speaker references of an AI note ({{SPEAKER_00}}) with the current names.
 *
 * @param text - Note.
 * @param names - Shown names (displayNames).
 * @returns Note with names.
 */
export function resolveRefs(text: string, names: Readonly<Record<string, string>>): string {
  return text.replace(SPEAKER_REF, (_match, label: string) => speakerName(label, names));
}

const HTML_ESCAPES: Readonly<Record<string, string>> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
};

/**
 * Escape a name for HTML (meeting pages do not load the code highlighter's escape).
 *
 * @param text - Raw text.
 * @returns Escaped text.
 */
function escapeName(text: string): string {
  return text.replace(/[&<>"]/g, (character) => HTML_ESCAPES[character] ?? character);
}

/**
 * Replace the speaker references of an AI note with bold names in the speaker's color.
 *
 * @param text - Note (Markdown).
 * @param names - Shown names (displayNames).
 * @param labels - Every label, in order (colors).
 * @returns Markdown with `<strong class="speaker-ref" data-color="N">` names.
 */
export function highlightRefs(
  text: string,
  names: Readonly<Record<string, string>>,
  labels: readonly string[],
): string {
  return text.replace(SPEAKER_REF, (_match, label: string) => {
    const name = escapeName(speakerName(label, names));
    return `<strong class="speaker-ref" data-color="${String(colorSlot(label, labels))}">${name}</strong>`;
  });
}

/**
 * Speakers of a transcript, in order of first appearance.
 *
 * @param segments - Transcript lines.
 * @returns Labels.
 */
export function speakerLabels(segments: readonly MeetingSegment[]): string[] {
  return [
    ...new Set(
      segments.map((segment) => segment.speaker).filter((label): label is string => !!label),
    ),
  ];
}

/**
 * Stable palette index of a speaker.
 *
 * @param label - Speaker label.
 * @param labels - Every label, in order.
 * @returns Index, -1 when unknown.
 */
export function speakerIndex(label: string | null, labels: readonly string[]): number {
  return label === null ? -1 : labels.indexOf(label);
}

/** Number of speaker colors (see `_speaker-colors.scss`). */
export const SPEAKER_COLOR_SLOTS = 8;

/**
 * Color slot of a speaker.
 *
 * @param label - Speaker label, `null` when unknown.
 * @param labels - Every label, in order of appearance.
 * @returns Slot 0–7, -1 when unknown.
 */
export function colorSlot(label: string | null, labels: readonly string[]): number {
  const index = speakerIndex(label, labels);
  return index < 0 ? -1 : index % SPEAKER_COLOR_SLOTS;
}

/**
 * Whether a project is the Meeting project ("🗣️ Meeting", whatever the emoji or case).
 *
 * @param name - Project name.
 * @returns True for the Meeting project.
 */
export function isMeetingProject(name: string): boolean {
  return name.replace(NOT_LETTER, '').toLowerCase() === MEETING_PROJECT_KEY;
}

/** Consecutive lines of one speaker. */
export interface SpeakerRun {
  readonly speaker: string | null;
  readonly start: number;
  readonly end: number;
  readonly text: string;
  /** Index of its first line. */
  readonly first: number;
}

/**
 * Merge consecutive lines of the same speaker into turns.
 *
 * @param segments - Transcript lines.
 * @returns Turns, in order.
 */
export function speakerRuns(segments: readonly MeetingSegment[]): SpeakerRun[] {
  const runs: SpeakerRun[] = [];
  segments.forEach((segment, index) => {
    const last = runs[runs.length - 1];
    if (last?.speaker !== segment.speaker) {
      runs.push({ ...segment, first: index });
      return;
    }
    runs[runs.length - 1] = { ...last, end: segment.end, text: `${last.text} ${segment.text}` };
  });
  return runs;
}

/**
 * Whether a position falls inside a time span.
 *
 * @param seconds - Player position.
 * @param span - Span.
 * @param span.start - Start in seconds.
 * @param span.end - End in seconds.
 * @returns True when inside.
 */
export function within(seconds: number, span: { start: number; end: number }): boolean {
  return seconds >= span.start && seconds < span.end;
}

/**
 * Describe the time left of a stage.
 *
 * @param seconds - Seconds left, `null` when unknown.
 * @returns "estimating…", "less than a minute left", "about 3 min left", "about 1 h 05 min left".
 */
export function timeLeft(seconds: number | null): string {
  if (seconds === null) {
    return 'estimating time left…';
  }
  if (seconds < SECONDS_PER_MINUTE) {
    return 'less than a minute left';
  }
  const minutes = Math.round(seconds / SECONDS_PER_MINUTE);
  if (minutes < SECONDS_PER_MINUTE) {
    return `about ${minutes} min left`;
  }
  const hours = Math.floor(minutes / SECONDS_PER_MINUTE);
  const rest = String(minutes % SECONDS_PER_MINUTE).padStart(PAD, '0');
  return `about ${hours} h ${rest} min left`;
}
