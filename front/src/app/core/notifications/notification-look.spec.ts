import { notificationLook } from './notification-look';

describe('Notification look', () => {
  it('gives known kinds their icon, failures one shared look, others the bell', () => {
    expect(notificationLook('mail.received')).toEqual({ icon: 'pi pi-envelope', tone: 'blue' });
    expect(notificationLook('mail.sync_failed').tone).toBe('red');
    expect(notificationLook('job.failed').icon).toBe('pi pi-exclamation-triangle');
    expect(notificationLook('custom.thing').icon).toBe('pi pi-bell');
  });
});
