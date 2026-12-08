import type { MailDetail } from '@domain/contracts';
import { attachmentIcon, attachmentKey, displayOrder } from './mail-thread.component';

const mails = ['a', 'b', 'c'].map((id) => ({ id }) as MailDetail);

describe('displayOrder', () => {
  it('puts the newest message on top when asked', () => {
    expect(displayOrder(mails, true).map((mail) => mail.id)).toEqual(['c', 'b', 'a']);
  });

  it('keeps the oldest first otherwise', () => {
    expect(displayOrder(mails, false).map((mail) => mail.id)).toEqual(['a', 'b', 'c']);
  });
});

describe('attachmentIcon', () => {
  it('shows a spinner while downloading', () => {
    expect(attachmentIcon('report.zip', true)).toBe('pi pi-spin pi-spinner');
  });

  it('shows the download icon for files without a preview', () => {
    expect(attachmentIcon('report.zip')).toBe('pi pi-download');
  });
});

describe('attachmentKey', () => {
  it('tells attachments of one message apart', () => {
    expect(attachmentKey('m1', 0)).not.toBe(attachmentKey('m1', 1));
  });
});
