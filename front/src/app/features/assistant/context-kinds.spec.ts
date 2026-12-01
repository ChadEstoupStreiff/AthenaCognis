import { attachmentKey, attachmentLink, kindIcon } from './context-kinds';

describe('context kinds', () => {
  it('links attachments to their page', () => {
    expect(attachmentLink({ kind: 'mail', ref: 'm1', title: 'x' })).toEqual({
      commands: ['/mail'],
      queryParams: { open: 'm1' },
    });
    expect(attachmentLink({ kind: 'contact', ref: 'c1', title: 'x' }).commands).toEqual([
      '/people',
      'c1',
    ]);
  });

  it('keys and icons', () => {
    expect(attachmentKey({ kind: 'task', ref: 't1' })).toBe('task:t1');
    expect(kindIcon('note')).toBe('pi pi-pen-to-square');
  });
});
