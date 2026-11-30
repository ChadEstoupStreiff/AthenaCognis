/** Words announcing an attachment, in English and French. */
const ATTACHMENT_WORDS =
  /\b(attach(ed|ment|ments)|enclosed|ci-joint(e|s|es)?|pi[eè]ces?[ -]jointes?|fichiers?[ -]joints?|documents?[ -]joints?|en pj|pj)\b/i;

/**
 * Whether written text announces an attachment ("attached", "ci-joint", "PJ"…).
 *
 * @param text - Written text (quote excluded).
 * @returns True when an attachment is mentioned.
 */
export function mentionsAttachment(text: string): boolean {
  return ATTACHMENT_WORDS.test(text);
}
