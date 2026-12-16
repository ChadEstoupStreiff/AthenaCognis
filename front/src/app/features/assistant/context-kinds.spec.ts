import {
  attachmentKey,
  attachmentRecap,
  recapLabel,
  attachmentLink,
  kindIcon,
  mailAttachment,
  meetingAttachment,
  UNTITLED_MAIL,
} from './context-kinds';

describe('context kinds', () => {
  it('links attachments to their page', () => {
    expect(attachmentLink({ kind: 'mail', ref: 'm1', title: 'x' })).toEqual({
      commands: ['/mail'],
      queryParams: { open: 'm1' },
    });
    expect(attachmentLink({ kind: 'calendar', ref: 'r1', title: 'x' })).toEqual({
      commands: ['/time'],
      queryParams: { entry: 'r1' },
    });
    expect(attachmentLink({ kind: 'task', ref: 't1', title: 'x' })).toEqual({
      commands: ['/work'],
      queryParams: { task: 't1' },
    });
    expect(attachmentLink({ kind: 'contact', ref: 'c1', title: 'x' }).commands).toEqual([
      '/people',
      'c1',
    ]);
  });

  it('attaches a meeting and links it to its page', () => {
    const attachment = meetingAttachment('g1', 'Budget review');
    expect(attachment).toEqual({ kind: 'meeting', ref: 'g1', title: 'Budget review' });
    expect(attachmentLink(attachment)).toEqual({
      commands: ['/meetings', 'g1'],
      queryParams: null,
    });
    expect(kindIcon('meeting')).toBe('pi pi-microphone');
  });

  it('keys and icons', () => {
    expect(attachmentKey({ kind: 'task', ref: 't1' })).toBe('task:t1');
    expect(kindIcon('note')).toBe('pi pi-pen-to-square');
  });

  it('builds a mail attachment from the URL', () => {
    expect(mailAttachment('m1', 'Hello')).toEqual({ kind: 'mail', ref: 'm1', title: 'Hello' });
    expect(mailAttachment('m1', '  ')).toEqual({ kind: 'mail', ref: 'm1', title: UNTITLED_MAIL });
    expect(mailAttachment(undefined, 'Hello')).toBeNull();
    expect(mailAttachment(' ', undefined)).toBeNull();
  });

  it('recaps attachments by kind in menu order', () => {
    const recap = attachmentRecap(
      [
        { kind: 'mail', ref: 'm1', title: 'a' },
        { kind: 'task', ref: 't1', title: 'b' },
        { kind: 'mail', ref: 'm2', title: 'c' },
      ],
      2,
      0,
    );
    expect(recap.map(({ kind, count }) => [kind, count])).toEqual([
      ['file', 2],
      ['task', 1],
      ['mail', 2],
    ]);
    expect(recapLabel(recap)).toBe('2 Files, 1 Tasks, 2 Mail');
  });

  it('recaps nothing when nothing is attached', () => {
    expect(attachmentRecap([], 0, 0)).toEqual([]);
  });
});
