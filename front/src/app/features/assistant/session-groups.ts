import type { ChatSession } from '@domain/contracts';

/** Conversation list split into its pinned part and the rest, each keeping its order. */
export interface SessionGroups {
  readonly pinned: readonly ChatSession[];
  readonly others: readonly ChatSession[];
}

/**
 * Split the conversations into the pinned ones (shown on top) and the others.
 *
 * @param sessions - Conversations, newest first.
 * @returns Pinned and other conversations, newest first in each.
 */
export function groupSessions(sessions: readonly ChatSession[]): SessionGroups {
  return {
    pinned: sessions.filter((session) => session.pinned === true),
    others: sessions.filter((session) => session.pinned !== true),
  };
}
