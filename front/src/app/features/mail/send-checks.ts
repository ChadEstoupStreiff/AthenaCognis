import type { MailMailingList } from '@domain/contracts';

/** Confirmation asked before sending. */
export interface SendConfirmation {
  readonly header: string;
  readonly message: string;
}

const MISSING_ATTACHMENT = 'The message mentions an attachment, but nothing is attached.';

/**
 * Label of one mailing list ("Team (team@x.org)" or the bare address).
 *
 * @param list - Detected list.
 * @returns Label.
 */
function listLabel(list: MailMailingList): string {
  return list.name === '' ? list.email : `${list.name} (${list.email})`;
}

/**
 * Sentence warning that the message goes to mailing lists.
 *
 * @param lists - Detected lists (not empty).
 * @returns Warning.
 */
function mailingListWarning(lists: readonly MailMailingList[]): string {
  const labels = lists.map(listLabel).join(', ');
  return lists.length === 1
    ? `${labels} is a mailing list: everyone subscribed will receive this message.`
    : `${labels} are mailing lists: everyone subscribed will receive this message.`;
}

/**
 * What to confirm before sending, null when nothing needs a second look.
 *
 * @param lists - Recipients detected as mailing lists.
 * @param missingAttachment - Text announces an attachment but none is attached.
 * @returns Confirmation, or null.
 */
export function sendConfirmation(
  lists: readonly MailMailingList[],
  missingAttachment: boolean,
): SendConfirmation | null {
  const warnings = [
    ...(lists.length > 0 ? [mailingListWarning(lists)] : []),
    ...(missingAttachment ? [MISSING_ATTACHMENT] : []),
  ];
  if (warnings.length === 0) {
    return null;
  }
  const header =
    warnings.length > 1
      ? 'Check before sending'
      : lists.length > 0
        ? 'Mailing list'
        : 'No attachment';
  return { header, message: `${warnings.join(' ')} Send anyway?` };
}
