import type { NotificationInboxItem } from '@domain/contracts';
import { inboxBadge, toastWorthy } from './notification-inbox';

/**
 * Bell message for the tests.
 *
 * @param id - Id.
 * @param fields - Changed fields.
 * @returns Message.
 */
function item(id: number, fields: Partial<NotificationInboxItem> = {}): NotificationInboxItem {
  return {
    id,
    created: '2026-12-03T09:00:00',
    event: 'task.due',
    title: `#${String(id)}`,
    body: '',
    priority: 'normal',
    is_read: false,
    ...fields,
  };
}

describe('Notification inbox', () => {
  it('toasts unread new messages, oldest first, never on the first load', () => {
    const items = [item(5), item(4, { priority: 'low' }), item(3, { is_read: true }), item(2)];
    expect(toastWorthy(items, null)).toEqual([]);
    expect(toastWorthy(items, 1).map((message) => message.id)).toEqual([2, 5]);
    expect(toastWorthy(items, 5)).toEqual([]);
  });

  it('caps the badge', () => {
    expect(inboxBadge(0)).toBeNull();
    expect(inboxBadge(7)).toBe('7');
    expect(inboxBadge(150)).toBe('99+');
  });
});
