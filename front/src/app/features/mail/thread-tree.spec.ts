import type { MailDetail } from '@domain/contracts';
import { laneColor, layoutThreadTree, messageLaneColors, parentIds } from './thread-tree';

/** Fields the tree reads. */
type TreeMail = Pick<MailDetail, 'id' | 'message_id' | 'references'>;

/**
 * Message of a test conversation.
 *
 * @param id - Id, also used as Message-ID `<id@x>`.
 * @param references - Ids answered, oldest first.
 * @returns Message.
 */
function mail(id: string, references: readonly string[] = []): TreeMail {
  return { id, message_id: `<${id}@x>`, references: references.map((ref) => `<${ref}@x>`) };
}

describe('parentIds', () => {
  it('links each message to the latest reference in the conversation', () => {
    const messages = [mail('a'), mail('b', ['a']), mail('c', ['a', 'missing'])];
    expect([...parentIds(messages)]).toEqual([
      ['a', null],
      ['b', 'a'],
      ['c', 'a'],
    ]);
  });

  it('hangs a message without known references on the oldest one', () => {
    const messages = [mail('a'), { id: 'b', message_id: null }];
    expect(parentIds(messages).get('b')).toBe('a');
  });
});

describe('layoutThreadTree', () => {
  it('keeps a linear conversation on one lane', () => {
    const tree = layoutThreadTree([mail('a'), mail('b', ['a']), mail('c', ['a', 'b'])]);
    expect(tree.lanes).toBe(1);
    expect(tree.nodes.map((node) => node.lane)).toEqual([0, 0, 0]);
    expect(tree.edges).toHaveLength(2);
  });

  it('opens a lane for a second reply to the same message', () => {
    const tree = layoutThreadTree([
      mail('a'),
      mail('b', ['a']),
      mail('c', ['a']),
      mail('d', ['a', 'b']),
    ]);
    expect(tree.nodes.map((node) => [node.mail.id, node.lane])).toEqual([
      ['a', 0],
      ['b', 0],
      ['c', 1],
      ['d', 0],
    ]);
    expect(tree.edges).toContainEqual({ fromRow: 0, fromLane: 0, toRow: 2, toLane: 1 });
  });

  it('reuses a lane once its branch has ended', () => {
    const tree = layoutThreadTree([
      mail('a'),
      mail('b', ['a']),
      mail('c', ['a']),
      mail('d', ['a', 'b']),
      mail('e', ['a', 'b', 'd']),
      mail('f', ['a', 'b', 'd']),
    ]);
    expect(tree.nodes.map((node) => node.lane)).toEqual([0, 0, 1, 0, 0, 1]);
    expect(tree.lanes).toBe(2);
  });
});

describe('messageLaneColors', () => {
  it('colors each message like its lane', () => {
    const colors = messageLaneColors([mail('a'), mail('b', ['a']), mail('c', ['a'])]);
    expect([...colors.values()]).toEqual([laneColor(0), laneColor(0), laneColor(1)]);
  });
});
