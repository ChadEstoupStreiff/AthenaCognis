import { inject, Injectable } from '@angular/core';
import type {
  NotificationCatalog,
  NotificationDigestSent,
  NotificationEndpoint,
  NotificationInboxPage,
  NotificationLogPage,
  NotificationTestResult,
} from '@domain/contracts';
import { ApiClient, backendUrl } from '../api/api-client';

/** Notifications backend: catalog, endpoint test, delivery log. */
@Injectable({ providedIn: 'root' })
export class NotificationsApi {
  private readonly api = inject(ApiClient);

  /**
   * Events and endpoint kinds.
   *
   * @returns Catalog.
   */
  catalog(): Promise<NotificationCatalog> {
    return this.api.get<NotificationCatalog>(backendUrl('/notifications/catalog'));
  }

  /**
   * Send a test message to an endpoint, saved or not.
   *
   * @param endpoint - Endpoint.
   * @returns Delivered or the endpoint's error.
   */
  testEndpoint(endpoint: NotificationEndpoint): Promise<NotificationTestResult> {
    return this.api.post<NotificationTestResult>(
      backendUrl('/notifications/endpoints/test'),
      endpoint,
      { silent: true },
    );
  }

  /**
   * Send the morning digest of today now, through the routes listening to it.
   *
   * @returns Digest text queued for delivery.
   */
  sendDigest(): Promise<NotificationDigestSent> {
    return this.api.post<NotificationDigestSent>(backendUrl('/notifications/digest/send'));
  }

  /**
   * One page of deliveries, newest first.
   *
   * @param offset - Rows skipped.
   * @param limit - Rows returned.
   * @returns Total count and entries.
   */
  log(offset: number, limit: number): Promise<NotificationLogPage> {
    return this.api.get<NotificationLogPage>(backendUrl('/notifications/log'), {
      params: { offset, limit },
    });
  }

  /**
   * Delete every delivery of the log.
   *
   * @returns Nothing.
   */
  async clearLog(): Promise<void> {
    await this.api.delete<unknown>(backendUrl('/notifications/log'));
  }

  /**
   * Bell messages, newest first.
   *
   * @param afterId - Only messages newer than this id (0 = latest).
   * @returns Unread count and messages.
   */
  inbox(afterId = 0): Promise<NotificationInboxPage> {
    return this.api.get<NotificationInboxPage>(backendUrl('/notifications/inbox'), {
      params: { after_id: afterId },
      silent: true,
    });
  }

  /**
   * Mark bell messages read.
   *
   * @param ids - Messages, undefined for all.
   * @returns Nothing.
   */
  async markRead(ids?: readonly number[]): Promise<void> {
    await this.api.post<unknown>(backendUrl('/notifications/inbox/read'), { ids: ids ?? null });
  }

  /**
   * Delete every bell message.
   *
   * @returns Nothing.
   */
  async clearInbox(): Promise<void> {
    await this.api.delete<unknown>(backendUrl('/notifications/inbox'));
  }

  /**
   * VAPID public key browsers subscribe with.
   *
   * @returns Base64url key.
   */
  async pushKey(): Promise<string> {
    const answer = await this.api.get<{ public_key: string }>(
      backendUrl('/notifications/push/key'),
    );
    return answer.public_key;
  }

  /**
   * Store the push subscription of this device.
   *
   * @param subscription - Subscription JSON from PushManager.
   * @returns Nothing.
   */
  async pushSubscribe(subscription: PushSubscriptionJSON): Promise<void> {
    await this.api.post<unknown>(backendUrl('/notifications/push/subscribe'), {
      endpoint: subscription.endpoint,
      keys: subscription.keys,
      user_agent: navigator.userAgent,
    });
  }

  /**
   * Forget the push subscription of this device.
   *
   * @param endpoint - Push endpoint URL.
   * @returns Nothing.
   */
  async pushUnsubscribe(endpoint: string): Promise<void> {
    await this.api.post<unknown>(backendUrl('/notifications/push/unsubscribe'), { endpoint });
  }
}
