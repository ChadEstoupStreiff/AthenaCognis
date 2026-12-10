/** One AI text written from a meeting (mirror `back/src/controllers/meetings/notes.py`). */
export interface NoteKind {
  readonly key: string;
  readonly label: string;
  readonly icon: string;
}

/** Every note kind, in tab order. */
export const NOTE_KINDS: readonly NoteKind[] = [
  { key: 'summary', label: 'Summary', icon: 'pi pi-align-left' },
  { key: 'notes', label: 'Notes', icon: 'pi pi-book' },
  { key: 'speakers', label: 'Per speaker', icon: 'pi pi-users' },
  { key: 'todos', label: 'To-dos', icon: 'pi pi-check-square' },
  { key: 'decisions', label: 'Decisions', icon: 'pi pi-flag' },
  { key: 'questions', label: 'Open questions', icon: 'pi pi-question-circle' },
];

/** Kinds written when the setting is unset. */
export const DEFAULT_NOTE_KINDS: readonly string[] = ['summary', 'notes', 'speakers', 'todos'];

/**
 * Kinds that have a note, in tab order.
 *
 * @param notes - Notes by kind.
 * @returns Kinds to show as tabs.
 */
export function writtenKinds(notes: Readonly<Record<string, string>>): NoteKind[] {
  return NOTE_KINDS.filter((kind) => (notes[kind.key] ?? '').trim() !== '');
}
