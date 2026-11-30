import type { MailAccount } from '@domain/contracts';
import { defaultAccount } from './last-account';

const accounts = [{ id: 'a' }, { id: 'b' }] as MailAccount[];

describe('defaultAccount', () => {
  it('prefers the last account used while it exists', () => {
    expect(defaultAccount(accounts, 'b')).toBe('b');
    expect(defaultAccount(accounts, 'gone')).toBe('a');
    expect(defaultAccount(accounts, null)).toBe('a');
    expect(defaultAccount([], 'b')).toBe('');
  });
});
