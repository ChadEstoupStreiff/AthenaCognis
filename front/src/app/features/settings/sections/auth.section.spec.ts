import { canSubmitForm, newPasswordProblem } from './auth.section';

describe('newPasswordProblem', () => {
  it('asks for the minimum length first', () => {
    expect(
      newPasswordProblem({ current: '', password: 'abc', confirmation: 'abc', name: '' }, 8),
    ).toBe('Use at least 8 characters.');
  });

  it('asks for a matching confirmation', () => {
    expect(
      newPasswordProblem(
        { current: '', password: 'abcdefgh', confirmation: 'abcdefgX', name: '' },
        8,
      ),
    ).toBe('The two passwords differ.');
  });

  it('accepts a long, confirmed password', () => {
    expect(
      newPasswordProblem(
        { current: '', password: 'abcdefgh', confirmation: 'abcdefgh', name: '' },
        8,
      ),
    ).toBeNull();
  });
});

describe('canSubmitForm', () => {
  const filled = { current: 'old', password: 'abcdefgh', confirmation: 'abcdefgh', name: '' };

  it('needs a usable new password to enable', () => {
    expect(canSubmitForm('enable', { ...filled, current: '' }, null)).toBe(true);
    expect(canSubmitForm('enable', filled, 'The two passwords differ.')).toBe(false);
  });

  it('needs the current and a usable new password to change', () => {
    expect(canSubmitForm('change', filled, null)).toBe(true);
    expect(canSubmitForm('change', { ...filled, current: '' }, null)).toBe(false);
  });

  it('needs only the current password to disable', () => {
    expect(
      canSubmitForm('disable', { ...filled, password: '' }, 'Use at least 8 characters.'),
    ).toBe(true);
    expect(canSubmitForm('disable', { ...filled, current: '' }, null)).toBe(false);
  });
});

describe('canSubmitForm passkey', () => {
  const blank = { current: '', password: '', confirmation: '', name: '' };

  it('needs a name only', () => {
    expect(
      canSubmitForm('passkey', { ...blank, name: 'Laptop' }, 'Use at least 8 characters.'),
    ).toBe(true);
    expect(canSubmitForm('passkey', { ...blank, name: '  ' }, null)).toBe(false);
  });
});
