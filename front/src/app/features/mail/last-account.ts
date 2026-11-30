import type { MailAccount } from '@domain/contracts';

/** Browser storage key of the account the last message was sent from. */
const LAST_ACCOUNT_KEY = 'ac.mail.lastFromAccount';

/**
 * Account the last message was sent from, null when unknown or storage is blocked.
 *
 * @returns Account id.
 */
export function readLastAccount(): string | null {
  try {
    return localStorage.getItem(LAST_ACCOUNT_KEY);
  } catch {
    return null;
  }
}

/**
 * Remember the account a message was just sent from.
 *
 * @param accountId - Account id.
 */
export function saveLastAccount(accountId: string): void {
  try {
    localStorage.setItem(LAST_ACCOUNT_KEY, accountId);
  } catch {
    // Storage unavailable (private mode): the first account stays the default.
  }
}

/**
 * Default "From" of a new message: the last account used when it still exists, else the first.
 *
 * @param accounts - Accounts.
 * @param lastId - Account the last message was sent from.
 * @returns Account id, empty without accounts.
 */
export function defaultAccount(accounts: readonly MailAccount[], lastId: string | null): string {
  const last = accounts.find((account) => account.id === lastId);
  return last?.id ?? accounts[0]?.id ?? '';
}
