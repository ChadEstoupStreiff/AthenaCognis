import { fileNameOf, parseSharedPath } from '@domain/files';

/** Notes of one day. */
export interface NoteDay {
  /** Day `YYYY-MM-DD`. */
  readonly day: string;
  /** Note paths, newest name first. */
  readonly paths: readonly string[];
}

const TOKEN_SEPARATOR = /\s+/;
const NOTE_EXTENSION = '.md';

/**
 * Day of a note path.
 *
 * @param path - Note path.
 * @returns Day `YYYY-MM-DD`, or empty when the path is not dated.
 */
function dayOf(path: string): string {
  return parseSharedPath(path)?.date ?? '';
}

/**
 * Keep the notes whose name or day contains every word of the query (case-insensitive).
 *
 * @param paths - Note paths.
 * @param query - Search text.
 * @returns Matching paths, in input order.
 */
export function filterNotes(paths: readonly string[], query: string): string[] {
  const tokens = query.trim().toLowerCase().split(TOKEN_SEPARATOR).filter(Boolean);
  if (tokens.length === 0) {
    return [...paths];
  }
  return paths.filter((path) => {
    const haystack = `${dayOf(path)} ${fileNameOf(path)}`.toLowerCase();
    return tokens.every((token) => haystack.includes(token));
  });
}

/**
 * Group notes by day, newest day first, newest name first inside a day.
 *
 * @param paths - Note paths.
 * @returns Days with their notes.
 */
export function groupNotesByDay(paths: readonly string[]): NoteDay[] {
  const byDay = new Map<string, string[]>();
  for (const path of paths) {
    const day = dayOf(path);
    byDay.set(day, [...(byDay.get(day) ?? []), path]);
  }
  return [...byDay.entries()]
    .sort(([left], [right]) => right.localeCompare(left))
    .map(([day, dayPaths]) => ({
      day,
      paths: dayPaths.sort((left, right) => fileNameOf(right).localeCompare(fileNameOf(left))),
    }));
}

/**
 * Pinned Markdown files (any folder) matching the search, sorted by name.
 *
 * @param pinned - Pinned file paths (all kinds).
 * @param query - Search text.
 * @returns Pinned post-it paths.
 */
export function filterPinnedNotes(pinned: Iterable<string>, query: string): string[] {
  const notes = [...pinned].filter((path) => {
    return parseSharedPath(path)?.name.toLowerCase().endsWith(NOTE_EXTENSION) === true;
  });
  return filterNotes(notes, query).sort((left, right) =>
    fileNameOf(left).localeCompare(fileNameOf(right)),
  );
}
