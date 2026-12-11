import type { MailAccount } from '@domain/contracts';
import { readPref, writePref } from '../../core/device/device-prefs';

/** Device preference key of the account the last message was sent from. */
const LAST_ACCOUNT_KEY = 'ac.mail.lastFromAccount';

/**
 * Account the last message was sent from (this device), null when unknown.
 *
 * @returns Account id.
 */
export function readLastAccount(): string | null {
  return readPref(LAST_ACCOUNT_KEY);
}

/**
 * Remember the account a message was just sent from.
 *
 * @param accountId - Account id.
 */
export function saveLastAccount(accountId: string): void {
  writePref(LAST_ACCOUNT_KEY, accountId);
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
