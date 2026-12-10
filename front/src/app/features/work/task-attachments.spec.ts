import type { ContextItem } from '@domain/contracts';
import {
  mergeAttachments,
  sortPicked,
  taskAttachmentIcon,
  taskAttachmentLink,
  unionOf,
} from './task-attachments';

/**
 * Picker result.
 *
 * @param kind - Kind.
 * @param ref - Ref.
 * @returns Item.
 */
function item(kind: ContextItem['kind'], ref: string): ContextItem {
  return { kind, ref, title: ref.toUpperCase(), subtitle: null, date: null };
}

describe('task attachments', () => {
  it('sorts picked items into the task fields', () => {
    const picked = sortPicked([
      item('note', '/n.md'),
      item('contact', 'c1'),
      item('project', 'Alpha'),
      item('mail', 'm1'),
      item('meeting', 'g1'),
      item('task', 't1'),
      item('file', '/f.pdf'),
    ]);
    expect(picked.files).toEqual(['/n.md', '/f.pdf']);
    expect(picked.contacts).toEqual(['c1']);
    expect(picked.projects).toEqual(['Alpha']);
    expect(picked.attachments.map((attached) => attached.kind)).toEqual([
      'mail',
      'meeting',
      'task',
    ]);
  });

  it('attaches time entries and links every kind', () => {
    const picked = {
      kind: 'calendar',
      ref: 'cal1',
      title: 'Review',
      subtitle: null,
      date: '2026-03-02',
    } as const;
    const [entry] = sortPicked([picked]).attachments;
    expect(entry).toEqual({ kind: 'calendar', ref: 'cal1', title: '2026-03-02 · Review' });
    if (entry === undefined) {
      throw new Error('Time entry not attached.');
    }
    expect(taskAttachmentLink(entry).commands).toEqual(['/time']);
    expect(taskAttachmentIcon('calendar')).toBe('pi pi-clock');
    expect(taskAttachmentLink({ kind: 'meeting', ref: 'g1', title: 'W' }).commands).toEqual([
      '/meetings',
      'g1',
    ]);
  });

  it('merges without repeats', () => {
    const mail = { kind: 'mail', ref: 'm1', title: 'A' } as const;
    expect(mergeAttachments([mail], [{ ...mail, title: 'B' }])).toEqual([mail]);
    expect(unionOf(['a'], ['a', 'b'])).toEqual(['a', 'b']);
  });
});
