import type { ChatAttachment, ContextKind } from '@domain/contracts';

/** Label and icon of an attachable kind. */
export interface ContextKindMeta {
  readonly kind: ContextKind;
  readonly label: string;
  readonly icon: string;
}

/** Attachable kinds, in menu order. */
export const CONTEXT_KINDS: readonly ContextKindMeta[] = [
  { kind: 'file', label: 'Files', icon: 'pi pi-file' },
  { kind: 'task', label: 'Tasks', icon: 'pi pi-check-square' },
  { kind: 'mail', label: 'Mail', icon: 'pi pi-envelope' },
  { kind: 'note', label: 'Post-its', icon: 'pi pi-pen-to-square' },
  { kind: 'contact', label: 'People', icon: 'pi pi-users' },
  { kind: 'project', label: 'Projects', icon: 'pi pi-briefcase' },
  { kind: 'meeting', label: 'Meetings', icon: 'pi pi-microphone' },
  { kind: 'calendar', label: 'Time entries', icon: 'pi pi-clock' },
];

/** Where an attachment chip leads. */
export interface AttachmentLink {
  readonly commands: readonly string[];
  readonly queryParams: Readonly<Record<string, string>> | null;
}

/**
 * Icon of a kind.
 *
 * @param kind - Kind.
 * @returns PrimeIcons class.
 */
export function kindIcon(kind: ContextKind): string {
  return CONTEXT_KINDS.find((meta) => meta.kind === kind)?.icon ?? 'pi pi-link';
}

/**
 * Page showing an attached item.
 *
 * @param attachment - Attachment.
 * @returns Route commands and query parameters.
 */
export function attachmentLink(attachment: ChatAttachment): AttachmentLink {
  switch (attachment.kind) {
    case 'mail':
      return { commands: ['/mail'], queryParams: { open: attachment.ref } };
    case 'contact':
      return { commands: ['/people', attachment.ref], queryParams: null };
    case 'project':
      return { commands: ['/projects', attachment.ref], queryParams: null };
    case 'task':
      return { commands: ['/work'], queryParams: { task: attachment.ref } };
    case 'meeting':
      return { commands: ['/meetings', attachment.ref], queryParams: null };
    case 'calendar':
      return { commands: ['/time'], queryParams: { entry: attachment.ref } };
  }
}

/**
 * Meeting attachment ("Chat about it" on a meeting page).
 *
 * @param id - Meeting id.
 * @param title - Meeting title.
 * @returns Attachment.
 */
export function meetingAttachment(id: string, title: string): ChatAttachment {
  return { kind: 'meeting', ref: id, title };
}

/** Title of a mail attached from the URL without a subject. */
export const UNTITLED_MAIL = '(no subject)';

/**
 * Mail attachment from the assistant query parameters ("Chat about it" in Mail).
 *
 * @param id - `mail` query parameter (mail id).
 * @param subject - `subject` query parameter.
 * @returns Attachment, `null` without an id.
 */
export function mailAttachment(
  id: string | undefined,
  subject: string | undefined,
): ChatAttachment | null {
  const ref = id?.trim() ?? '';
  if (ref === '') {
    return null;
  }
  const title = subject?.trim() ?? '';
  return { kind: 'mail', ref, title: title === '' ? UNTITLED_MAIL : title };
}

/**
 * Key identifying an attachment (to avoid duplicates).
 *
 * @param item - Kind and ref.
 * @param item.kind - Kind.
 * @param item.ref - Id, path or name.
 * @returns `kind:ref`.
 */
export function attachmentKey(item: { readonly kind: ContextKind; readonly ref: string }): string {
  return `${item.kind}:${item.ref}`;
}

/** How many items of one kind are attached (recap pill). */
export interface KindCount {
  readonly kind: ContextKind;
  readonly label: string;
  readonly icon: string;
  readonly count: number;
}

/**
 * Count attached items by kind, in menu order.
 *
 * @param attachments - Attached items (tasks, mail, people…).
 * @param files - Number of attached files.
 * @param calendars - Number of attached time entries.
 * @returns Kinds with at least one item.
 */
export function attachmentRecap(
  attachments: readonly ChatAttachment[],
  files: number,
  calendars: number,
): KindCount[] {
  const extra: Partial<Record<ContextKind, number>> = { file: files, calendar: calendars };
  return CONTEXT_KINDS.map((meta) => ({
    ...meta,
    count: (extra[meta.kind] ?? 0) + attachments.filter((item) => item.kind === meta.kind).length,
  })).filter((entry) => entry.count > 0);
}

/**
 * Accessible summary of a recap.
 *
 * @param recap - Counts by kind.
 * @returns E.g. `2 Mail, 3 Files`.
 */
export function recapLabel(recap: readonly KindCount[]): string {
  return recap.map((entry) => `${entry.count} ${entry.label}`).join(', ');
}
