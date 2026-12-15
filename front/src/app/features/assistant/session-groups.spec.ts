import type { ChatSession } from '@domain/contracts';
import { groupSessions } from './session-groups';

/**
 * Build a conversation.
 *
 * @param id - Id.
 * @param pinned - Pinned flag (undefined: sent by an older back end).
 * @returns Conversation.
 */
function session(id: string, pinned?: boolean): ChatSession {
  return { id, title: id, description: null, date: '2026-12-15', pinned };
}

describe('groupSessions', () => {
  it('puts pinned conversations apart, keeping the order of both groups', () => {
    const groups = groupSessions([
      session('a'),
      session('b', true),
      session('c', false),
      session('d', true),
    ]);
    expect(groups.pinned.map((item) => item.id)).toEqual(['b', 'd']);
    expect(groups.others.map((item) => item.id)).toEqual(['a', 'c']);
  });
});
