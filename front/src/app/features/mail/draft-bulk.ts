import type { MailDraft, MailDraftInput, MailOutgoing } from '@domain/contracts';
import { mentionsAttachment } from './attachment-check';

/** Recipient field a bulk action writes to. */
export type RecipientField = 'to' | 'cc' | 'bcc';

/** Recipient fields, in compose order. */
export const RECIPIENT_FIELDS: readonly RecipientField[] = ['to', 'cc', 'bcc'];

/** Outcome of a bulk action over several drafts. */
export interface BulkOutcome {
  /** Drafts the action succeeded on. */
  readonly done: number;
  /** Drafts it failed on. */
  readonly failed: number;
}

/**
 * Lowercase key of an address (comparisons ignore case).
 *
 * @param address - Email.
 * @returns Key.
 */
function addressKey(address: string): string {
  return address.trim().toLowerCase();
}

/**
 * Save body holding a draft's current fields unchanged.
 *
 * @param draft - Saved draft.
 * @returns Draft save body.
 */
export function inputOfDraft(draft: MailDraft): MailDraftInput {
  return {
    account_id: draft.account_id,
    kind: draft.kind,
    to: draft.to,
    cc: draft.cc,
    bcc: draft.bcc,
    subject: draft.subject,
    body: draft.body,
    body_html: draft.body_html ?? null,
    attachment_ids: (draft.attachments ?? []).map((file) => file.id),
    quote: draft.quote,
    reply_to_id: draft.reply_to_id,
    forward_of_id: draft.forward_of_id ?? null,
  };
}

/**
 * Add addresses to one recipient field of a draft (no duplicates, case ignored).
 *
 * @param draft - Saved draft.
 * @param field - To, Cc or Bcc.
 * @param addresses - Addresses to add.
 * @returns Draft save body.
 */
export function withRecipients(
  draft: MailDraft,
  field: RecipientField,
  addresses: readonly string[],
): MailDraftInput {
  const merged = [...draft[field]];
  const seen = new Set(merged.map(addressKey));
  for (const address of addresses) {
    if (!seen.has(addressKey(address))) {
      seen.add(addressKey(address));
      merged.push(address.trim());
    }
  }
  return { ...inputOfDraft(draft), [field]: merged };
}

/**
 * Remove addresses from every recipient field of a draft (case ignored).
 *
 * @param draft - Saved draft.
 * @param addresses - Addresses to remove.
 * @returns Draft save body.
 */
export function withoutRecipients(draft: MailDraft, addresses: readonly string[]): MailDraftInput {
  const removed = new Set(addresses.map(addressKey));
  const keep = (list: readonly string[]): string[] =>
    list.filter((address) => !removed.has(addressKey(address)));
  return { ...inputOfDraft(draft), to: keep(draft.to), cc: keep(draft.cc), bcc: keep(draft.bcc) };
}

/**
 * Change the account a draft is sent from.
 *
 * @param draft - Saved draft.
 * @param accountId - Sending account id.
 * @returns Draft save body.
 */
export function withSender(draft: MailDraft, accountId: string): MailDraftInput {
  return { ...inputOfDraft(draft), account_id: accountId };
}

/**
 * Append uploaded files to a draft's attachments (files already attached kept once).
 *
 * @param draft - Saved draft.
 * @param uploadIds - Upload ids to attach.
 * @returns Draft save body.
 */
export function withAttachments(draft: MailDraft, uploadIds: readonly string[]): MailDraftInput {
  const current = inputOfDraft(draft).attachment_ids ?? [];
  const added = uploadIds.filter((id) => !current.includes(id));
  return { ...inputOfDraft(draft), attachment_ids: [...current, ...added] };
}

/**
 * Remove every attachment of a draft.
 *
 * @param draft - Saved draft.
 * @returns Draft save body.
 */
export function withoutAttachments(draft: MailDraft): MailDraftInput {
  return { ...inputOfDraft(draft), attachment_ids: [] };
}

/**
 * Put a prefix in front of a draft's subject (once: kept as is when already there).
 *
 * @param draft - Saved draft.
 * @param prefix - Text to put in front, e.g. "[Team]".
 * @returns Draft save body.
 */
export function withSubjectPrefix(draft: MailDraft, prefix: string): MailDraftInput {
  const clean = prefix.trim();
  const subject = draft.subject.startsWith(clean)
    ? draft.subject
    : `${clean} ${draft.subject}`.trim();
  return { ...inputOfDraft(draft), subject };
}

/**
 * Tell whether a draft can be sent as is.
 *
 * @param draft - Saved draft.
 * @returns True when it has a sending account and at least one To address.
 */
export function canSend(draft: MailDraft): boolean {
  return draft.account_id !== '' && draft.to.some((address) => address.includes('@'));
}

/**
 * Tell whether a draft announces an attachment but has none.
 *
 * @param draft - Saved draft.
 * @returns True when the text mentions a file and nothing is attached.
 */
export function missesAttachment(draft: MailDraft): boolean {
  return (draft.attachments ?? []).length === 0 && mentionsAttachment(draft.body);
}

/**
 * Message queued for a draft (the draft is removed once queued).
 *
 * @param draft - Saved draft.
 * @param sendAt - Scheduled time, null = as soon as possible.
 * @returns Send body.
 */
export function outgoingOfDraft(draft: MailDraft, sendAt: Date | null): MailOutgoing {
  const input = inputOfDraft(draft);
  return {
    account_id: input.account_id,
    to: input.to,
    cc: input.cc,
    bcc: input.bcc,
    subject: input.subject,
    body: input.body,
    body_html: input.body_html,
    attachment_ids: input.attachment_ids,
    quote: input.quote,
    reply_to_id: input.reply_to_id,
    forward_of_id: input.forward_of_id,
    draft_id: draft.id,
    send_at: sendAt?.toISOString() ?? null,
  };
}

/**
 * Every distinct recipient (To, Cc, Bcc) of several drafts.
 *
 * @param drafts - Drafts.
 * @returns Addresses, first spelling kept, case ignored.
 */
export function allRecipients(drafts: readonly MailDraft[]): string[] {
  const byKey = new Map<string, string>();
  for (const address of drafts.flatMap((draft) => RECIPIENT_FIELDS.flatMap((f) => draft[f]))) {
    if (!byKey.has(addressKey(address))) {
      byKey.set(addressKey(address), address);
    }
  }
  return [...byKey.values()];
}

/**
 * Run a task on every draft, all at once, and count what worked.
 *
 * @param drafts - Drafts to act on.
 * @param task - Action on one draft.
 * @returns Drafts done and failed.
 */
export async function runOnDrafts(
  drafts: readonly MailDraft[],
  task: (draft: MailDraft) => Promise<unknown>,
): Promise<BulkOutcome> {
  const results = await Promise.allSettled(drafts.map(task));
  const failed = results.filter((result) => result.status === 'rejected').length;
  return { done: results.length - failed, failed };
}

/**
 * "1 draft" or "3 drafts".
 *
 * @param count - Number of drafts.
 * @returns Label.
 */
export function draftCount(count: number): string {
  return count === 1 ? '1 draft' : `${String(count)} drafts`;
}
