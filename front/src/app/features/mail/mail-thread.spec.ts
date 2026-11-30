import type { MailDetail } from '@domain/contracts';
import { displayOrder } from './mail-thread.component';

const mails = ['a', 'b', 'c'].map((id) => ({ id }) as MailDetail);

describe('displayOrder', () => {
  it('puts the newest message on top when asked', () => {
    expect(displayOrder(mails, true).map((mail) => mail.id)).toEqual(['c', 'b', 'a']);
  });

  it('keeps the oldest first otherwise', () => {
    expect(displayOrder(mails, false).map((mail) => mail.id)).toEqual(['a', 'b', 'c']);
  });
});
