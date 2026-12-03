import { computed, inject, Injectable, signal } from '@angular/core';
import type {
  NotificationCatalog,
  NotificationEndpointKind,
  NotificationEventType,
} from '@domain/contracts';
import { NotificationsApi } from '../../core/notifications/notifications.api';

const EMPTY_CATALOG: NotificationCatalog = { events: [], endpoint_kinds: [] };

/** Events and endpoint kinds shared by the notification settings. */
@Injectable()
export class NotificationCatalogStore {
  private readonly api = inject(NotificationsApi);
  private readonly catalog = signal<NotificationCatalog>(EMPTY_CATALOG);

  readonly events = computed<readonly NotificationEventType[]>(() => this.catalog().events);
  /** Mutable copy: PrimeNG option inputs refuse readonly arrays. */
  readonly kinds = computed<NotificationEndpointKind[]>(() => [...this.catalog().endpoint_kinds]);

  /** Load the catalog now. */
  constructor() {
    void this.reload();
  }

  /**
   * Fetch the catalog.
   *
   * @returns Nothing.
   */
  async reload(): Promise<void> {
    this.catalog.set(await this.api.catalog());
  }

  /**
   * Kind of an endpoint.
   *
   * @param key - Kind key.
   * @returns Kind, undefined when unknown.
   */
  kind(key: string): NotificationEndpointKind | undefined {
    return this.kinds().find((kind) => kind.key === key);
  }

  /**
   * Fields usable by a route listening to some events.
   *
   * @param eventKeys - Event keys (`*` and `group.*` allowed).
   * @returns Field names, sorted, `event` included.
   */
  fieldsOf(eventKeys: readonly string[]): string[] {
    const listened = this.events().filter((event) =>
      eventKeys.some(
        (key) =>
          key === '*' ||
          key === event.key ||
          (key.endsWith('.*') && event.key.startsWith(key.slice(0, -1))),
      ),
    );
    return [...new Set(['event', ...listened.flatMap((event) => event.fields)])].sort();
  }
}
