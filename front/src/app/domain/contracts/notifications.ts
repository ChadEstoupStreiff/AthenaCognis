/** Event a route can listen to (`GET /notifications/catalog`). */
export interface NotificationEventType {
  /** `mail.received`, `job.failed`… */
  readonly key: string;
  readonly label: string;
  readonly description: string;
  /** Fields usable in conditions and `{field}` templates. */
  readonly fields: readonly string[];
  readonly default_title: string;
  readonly default_message: string;
}

/** One setting of an endpoint kind. */
export interface NotificationEndpointField {
  readonly key: string;
  readonly label: string;
  readonly required: boolean;
  readonly secret: boolean;
  /** Must start with http:// or https://. */
  readonly is_url: boolean;
  readonly placeholder: string;
}

/** Delivery channel (ntfy, Discord, mail…). */
export interface NotificationEndpointKind {
  readonly key: string;
  readonly label: string;
  readonly fields: readonly NotificationEndpointField[];
}

/** Events and endpoint kinds known to the backend. */
export interface NotificationCatalog {
  readonly events: readonly NotificationEventType[];
  readonly endpoint_kinds: readonly NotificationEndpointKind[];
}

/** Destination stored in `notification_endpoints`. */
export interface NotificationEndpoint {
  readonly id: string;
  readonly name: string;
  readonly kind: string;
  readonly enabled: boolean;
  readonly options: Readonly<Record<string, string>>;
}

/** Comparison of a condition. */
export type NotificationOperator =
  'contains' | 'not_contains' | 'equals' | 'not_equals' | 'starts_with' | 'regex';

/** Filter on one event field. */
export interface NotificationCondition {
  readonly field: string;
  readonly operator: NotificationOperator;
  readonly value: string;
}

/** Urgency passed to the endpoints that support it. */
export type NotificationPriority = 'low' | 'normal' | 'high';

/** Route stored in `notification_routes`. */
export interface NotificationRoute {
  readonly id: string;
  readonly name: string;
  readonly enabled: boolean;
  /** Event keys, `group.*` or `*` (every event but tests). */
  readonly events: readonly string[];
  readonly conditions: readonly NotificationCondition[];
  /** Conditions all required, or any one enough. */
  readonly match: 'all' | 'any';
  /** Endpoint ids. */
  readonly endpoints: readonly string[];
  readonly priority: NotificationPriority;
  /** `{field}` template, empty = the event default. */
  readonly title: string;
  /** `{field}` template, empty = the event default. */
  readonly message: string;
}

/** One delivery (`GET /notifications/log`). */
export interface NotificationLogEntry {
  readonly id: number;
  /** Naive UTC ISO date. */
  readonly created: string;
  readonly event: string;
  readonly route: string;
  readonly endpoint: string;
  readonly title: string;
  readonly delivered: boolean;
  readonly error: string;
}

/** One page of the delivery log (`GET /notifications/log`). */
export interface NotificationLogPage {
  readonly total: number;
  readonly items: readonly NotificationLogEntry[];
}

/** Outcome of `POST /notifications/endpoints/test`. */
export interface NotificationTestResult {
  readonly delivered: boolean;
  readonly error: string;
}

/** Morning digest queued by the resend button. */
export interface NotificationDigestSent {
  readonly summary: string;
  /** Why the smart (AI) digest fell back to the plain one, empty when it did not. */
  readonly ai_error: string;
}

/** One message of the in-app bell. */
export interface NotificationInboxItem {
  readonly id: number;
  /** Naive UTC ISO date. */
  readonly created: string;
  readonly event: string;
  readonly title: string;
  readonly body: string;
  readonly priority: NotificationPriority;
  readonly is_read: boolean;
}

/** Bell messages, newest first (`GET /notifications/inbox`). */
export interface NotificationInboxPage {
  readonly unread: number;
  readonly items: readonly NotificationInboxItem[];
}
