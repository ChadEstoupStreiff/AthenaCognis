import { NOTE_KINDS } from './note-kinds';

/** A step that can be run again on its own. */
export interface ProcessStep {
  readonly key: string;
  readonly label: string;
  readonly icon: string;
  readonly group: 'audio' | 'notes';
}

/** Transcription replaces the text; speakers keeps it and only finds who speaks again. */
export const PROCESS_STEPS: readonly ProcessStep[] = [
  {
    key: 'transcription',
    label: 'Transcription & speakers',
    icon: 'pi pi-microphone',
    group: 'audio',
  },
  { key: 'speakers', label: 'Speakers only', icon: 'pi pi-users', group: 'audio' },
  ...NOTE_KINDS.map((kind): ProcessStep => ({
    key: `notes:${kind.key}`,
    label: kind.label,
    icon: kind.icon,
    group: 'notes',
  })),
  // Also runs after every notes run: notes keep speaker references, so names come last.
  { key: 'names', label: 'Speaker names (guess)', icon: 'pi pi-id-card', group: 'notes' },
];

/**
 * Steps of a selection worth sending: speakers is dropped when transcription runs (it includes it).
 *
 * @param selected - Picked step keys.
 * @returns Steps in menu order.
 */
export function stepsToRun(selected: ReadonlySet<string>): string[] {
  const keys = PROCESS_STEPS.map((step) => step.key).filter((key) => selected.has(key));
  return selected.has('transcription') ? keys.filter((key) => key !== 'speakers') : keys;
}
