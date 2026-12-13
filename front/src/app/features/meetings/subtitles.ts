import type { MeetingSegment } from '../../core/meetings/meetings.api';
import { colorSlot, speakerName } from './meeting-view';

/** Key of lines without a speaker in the hidden-speaker set. */
export const UNKNOWN_SPEAKER_KEY = '';
/** Most lines shown at once (overlapping speakers). */
export const MAX_SHOWN_CUES = 2;

const MS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;
const SECONDS_PER_HOUR = 3600;
const MS_DIGITS = 3;
const VTT_ESCAPES: Readonly<Record<string, string>> = { '&': '&amp;', '<': '&lt;', '>': '&gt;' };

/** A subtitle line on screen. */
export interface ShownCue {
  readonly start: number;
  readonly name: string;
  readonly text: string;
  /** Speaker color slot, -1 when unknown. */
  readonly color: number;
}

/**
 * Key of a speaker in the hidden-speaker set.
 *
 * @param label - Speaker label, `null` when unknown.
 * @returns Label, or UNKNOWN_SPEAKER_KEY.
 */
export function speakerKey(label: string | null): string {
  return label ?? UNKNOWN_SPEAKER_KEY;
}

/**
 * Lines spoken at a position, by the speakers shown.
 *
 * @param segments - Transcript lines.
 * @param position - Player position in seconds.
 * @param hidden - Keys of the speakers without subtitles.
 * @param names - Names given by the user.
 * @param labels - Every label, in order (colors).
 * @returns Last MAX_SHOWN_CUES lines.
 */
export function activeCues(
  segments: readonly MeetingSegment[],
  position: number,
  hidden: ReadonlySet<string>,
  names: Readonly<Record<string, string>>,
  labels: readonly string[],
): ShownCue[] {
  return segments
    .filter(
      (line) =>
        line.start <= position && position < line.end && !hidden.has(speakerKey(line.speaker)),
    )
    .slice(-MAX_SHOWN_CUES)
    .map((line) => ({
      start: line.start,
      name: speakerName(line.speaker, names),
      text: line.text.trim(),
      color: colorSlot(line.speaker, labels),
    }));
}

/**
 * Format a subtitle timestamp.
 *
 * @param seconds - Position.
 * @param separator - Before milliseconds: "." (WebVTT) or "," (SRT).
 * @returns "HH:MM:SS.mmm".
 */
export function cueTime(seconds: number, separator: '.' | ','): string {
  const totalMs = Math.max(0, Math.round(seconds * MS_PER_SECOND));
  const whole = Math.floor(totalMs / MS_PER_SECOND);
  const parts = [
    Math.floor(whole / SECONDS_PER_HOUR),
    Math.floor((whole % SECONDS_PER_HOUR) / SECONDS_PER_MINUTE),
    whole % SECONDS_PER_MINUTE,
  ].map((part) => String(part).padStart(2, '0'));
  return `${parts.join(':')}${separator}${String(totalMs % MS_PER_SECOND).padStart(MS_DIGITS, '0')}`;
}

/**
 * Escape text for WebVTT.
 *
 * @param text - Raw text.
 * @returns Escaped text.
 */
function escapeVtt(text: string): string {
  return text.replace(/[&<>]/g, (character) => VTT_ESCAPES[character] ?? character);
}

/**
 * Lines worth a cue (text and a positive length).
 *
 * @param segments - Transcript lines.
 * @returns Lines.
 */
function cueLines(segments: readonly MeetingSegment[]): MeetingSegment[] {
  return segments.filter((line) => line.text.trim() !== '' && line.end > line.start);
}

/**
 * Build WebVTT subtitles, one voice per speaker (`<v Name>`).
 *
 * @param segments - Transcript lines.
 * @param names - Names given by the user.
 * @returns WebVTT text.
 */
export function toWebVtt(
  segments: readonly MeetingSegment[],
  names: Readonly<Record<string, string>>,
): string {
  const cues = cueLines(segments).map((line) => {
    const voice = escapeVtt(speakerName(line.speaker, names));
    const timing = `${cueTime(line.start, '.')} --> ${cueTime(line.end, '.')}`;
    return `${timing}\n<v ${voice}>${voice}: ${escapeVtt(line.text.trim())}`;
  });
  return ['WEBVTT', ...cues].join('\n\n') + '\n';
}

/**
 * Build SRT subtitles, each line starting with its speaker.
 *
 * @param segments - Transcript lines.
 * @param names - Names given by the user.
 * @returns SRT text.
 */
export function toSrt(
  segments: readonly MeetingSegment[],
  names: Readonly<Record<string, string>>,
): string {
  return cueLines(segments)
    .map((line, index) => {
      const timing = `${cueTime(line.start, ',')} --> ${cueTime(line.end, ',')}`;
      return `${String(index + 1)}\n${timing}\n${speakerName(line.speaker, names)}: ${line.text.trim()}`;
    })
    .join('\n\n')
    .concat('\n');
}
