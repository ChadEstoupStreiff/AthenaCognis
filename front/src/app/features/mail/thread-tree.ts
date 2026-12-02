import type { MailDetail } from '@domain/contracts';

/** Smallest conversation that gets a tree (fewer is a plain line). */
export const MIN_TREE_MESSAGES = 3;
/** Color of the main lane. */
const FIRST_LANE_COLOR = 'var(--p-primary-color)';
/** Lane colors, cycled (readable on light and dark panels). */
const LANE_COLORS: readonly string[] = [
  FIRST_LANE_COLOR,
  '#e8833a',
  '#3fa66b',
  '#c4508f',
  '#3c8dd6',
  '#b39a2a',
];

/** Message linked to its parent and children by Message-ID. */
type ThreadMail = Pick<MailDetail, 'id' | 'message_id' | 'references'>;

/** Message placed in the graph. */
export interface ThreadTreeNode<T extends ThreadMail = ThreadMail> {
  readonly mail: T;
  /** Row, oldest message first. */
  readonly row: number;
  /** Lane (column), 0 = left. */
  readonly lane: number;
}

/** Link from a message to one of its replies. */
export interface ThreadTreeEdge {
  readonly fromRow: number;
  readonly fromLane: number;
  readonly toRow: number;
  readonly toLane: number;
}

/** Conversation drawn as a branch graph (git log style). */
export interface ThreadTree<T extends ThreadMail = ThreadMail> {
  readonly nodes: readonly ThreadTreeNode<T>[];
  readonly edges: readonly ThreadTreeEdge[];
  /** Lanes used (graph width). */
  readonly lanes: number;
}

/**
 * Find the message each message answers.
 *
 * Parent = latest referenced Message-ID present in the conversation; a message whose
 * references are all missing hangs on the oldest message so the tree stays connected.
 *
 * @param messages - Conversation, oldest first.
 * @returns Message id → parent id (null for the oldest message).
 */
export function parentIds(messages: readonly ThreadMail[]): ReadonlyMap<string, string | null> {
  const byMessageId = new Map<string, string>();
  const parents = new Map<string, string | null>();
  const rootId = messages[0]?.id ?? null;
  for (const mail of messages) {
    const references = mail.references ?? [];
    const parent = [...references].reverse().find((reference) => byMessageId.has(reference));
    const fallback = mail.id === rootId ? null : rootId;
    parents.set(mail.id, parent === undefined ? fallback : (byMessageId.get(parent) ?? null));
    if (mail.message_id) {
      byMessageId.set(mail.message_id.trim(), mail.id);
    }
  }
  return parents;
}

/**
 * Replies of each message, oldest first.
 *
 * @param parents - Message id → parent id.
 * @returns Parent id → reply ids.
 */
function childrenOf(parents: ReadonlyMap<string, string | null>): Map<string, string[]> {
  const children = new Map<string, string[]>();
  for (const [id, parent] of parents) {
    if (parent !== null) {
      children.set(parent, [...(children.get(parent) ?? []), id]);
    }
  }
  return children;
}

/** Lanes in use: each lane is free again from the row its branch ended at. */
class LaneAllocator {
  private readonly freeFrom: number[] = [];

  /**
   * Take the leftmost lane free at a row.
   *
   * @param row - Row the branch starts at.
   * @returns Lane.
   */
  take(row: number): number {
    const free = this.freeFrom.findIndex((freeRow) => freeRow <= row);
    const lane = free === -1 ? this.freeFrom.length : free;
    this.freeFrom[lane] = Number.POSITIVE_INFINITY;
    return lane;
  }

  /**
   * Release a lane after its branch's last message.
   *
   * @param lane - Lane.
   * @param row - Row of the branch's last message.
   */
  release(lane: number, row: number): void {
    this.freeFrom[lane] = row;
  }

  /**
   * Lanes ever used.
   *
   * @returns Lane count.
   */
  get count(): number {
    return this.freeFrom.length;
  }
}

/**
 * Lay out a conversation as a branch graph: the first reply continues its parent's lane,
 * later replies open a new lane.
 *
 * @param messages - Conversation, oldest first.
 * @returns Nodes, edges and width.
 */
export function layoutThreadTree<T extends ThreadMail>(messages: readonly T[]): ThreadTree<T> {
  const parents = parentIds(messages);
  const children = childrenOf(parents);
  const lanes = new LaneAllocator();
  const placed = new Map<string, ThreadTreeNode<T>>();
  const edges: ThreadTreeEdge[] = [];
  messages.forEach((mail, row) => {
    const parent = placed.get(parents.get(mail.id) ?? '');
    const continuesParent = parent !== undefined && children.get(parent.mail.id)?.[0] === mail.id;
    const lane = continuesParent ? parent.lane : lanes.take(parent?.row ?? row);
    placed.set(mail.id, { mail, row, lane });
    if (parent !== undefined) {
      edges.push({ fromRow: parent.row, fromLane: parent.lane, toRow: row, toLane: lane });
    }
    if (!children.has(mail.id)) {
      lanes.release(lane, row);
    }
  });
  return { nodes: [...placed.values()], edges, lanes: lanes.count };
}

/**
 * Color of a lane.
 *
 * @param lane - Lane.
 * @returns CSS color.
 */
export function laneColor(lane: number): string {
  return LANE_COLORS[lane % LANE_COLORS.length] ?? FIRST_LANE_COLOR;
}

/**
 * Lane color of each message of a conversation.
 *
 * @param messages - Conversation, oldest first.
 * @returns Message id → CSS color.
 */
export function messageLaneColors(messages: readonly ThreadMail[]): ReadonlyMap<string, string> {
  const { nodes } = layoutThreadTree(messages);
  return new Map(nodes.map((node) => [node.mail.id, laneColor(node.lane)]));
}
