import type { ContextItem, TaskAttachment, TaskAttachmentKind } from '@domain/contracts';
import { attachmentLink, type AttachmentLink, kindIcon } from '../assistant/context-kinds';

/** Where picked chat-like items go on a task. */
export interface PickedItems {
  /** Post-its and files. */
  readonly files: readonly string[];
  /** Contact ids (People field). */
  readonly contacts: readonly string[];
  /** Project names (Projects field). */
  readonly projects: readonly string[];
  /** Tasks, mail, meetings and time entries. */
  readonly attachments: readonly TaskAttachment[];
}

/**
 * Icon of an attached item.
 *
 * @param kind - Kind.
 * @returns PrimeIcons class.
 */
export function taskAttachmentIcon(kind: TaskAttachmentKind): string {
  return kindIcon(kind);
}

/**
 * Page showing an attached item.
 *
 * @param item - Attached item.
 * @returns Route commands and query parameters.
 */
export function taskAttachmentLink(item: TaskAttachment): AttachmentLink {
  return attachmentLink({ kind: item.kind, ref: item.ref, title: item.title });
}

/**
 * Task attachment of a picked task, mail, meeting or time entry.
 *
 * @param item - Picked item.
 * @returns Attachment, or nothing for other kinds.
 */
function pickedAttachment(item: ContextItem): TaskAttachment[] {
  switch (item.kind) {
    case 'task':
    case 'mail':
    case 'meeting':
      return [{ kind: item.kind, ref: item.ref, title: item.title }];
    case 'calendar':
      return [
        {
          kind: 'calendar',
          ref: item.ref,
          title: item.date === null ? item.title : `${item.date} · ${item.title}`,
        },
      ];
    case 'note':
    case 'file':
    case 'contact':
    case 'project':
      return [];
  }
}

/**
 * Sort items picked in the attach dialog into the task fields they belong to.
 *
 * @param items - Picked items.
 * @returns Files, people, projects and attached items.
 */
export function sortPicked(items: readonly ContextItem[]): PickedItems {
  const refs = (kind: ContextItem['kind']): string[] =>
    items.filter((item) => item.kind === kind).map((item) => item.ref);
  return {
    files: [...refs('note'), ...refs('file')],
    contacts: refs('contact'),
    projects: refs('project'),
    attachments: items.flatMap(pickedAttachment),
  };
}

/**
 * Add items without repeating any (same kind and ref).
 *
 * @param current - Attached items.
 * @param added - New items.
 * @returns Merged list, current order first.
 */
export function mergeAttachments(
  current: readonly TaskAttachment[],
  added: readonly TaskAttachment[],
): TaskAttachment[] {
  const merged = new Map(current.map((item) => [`${item.kind}:${item.ref}`, item]));
  for (const item of added) {
    const key = `${item.kind}:${item.ref}`;
    if (!merged.has(key)) {
      merged.set(key, item);
    }
  }
  return [...merged.values()];
}

/**
 * Union of two lists without repeats.
 *
 * @param current - Current values.
 * @param added - New values.
 * @returns Merged values, current order first.
 */
export function unionOf(current: readonly string[], added: readonly string[]): string[] {
  return [...new Set([...current, ...added])];
}
