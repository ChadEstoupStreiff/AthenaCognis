/** Mailbox views served by `GET /mail/messages?view=`. */
export const MAIL_VIEWS = [
  'priority',
  'pinned',
  'inbox',
  'unread',
  'flagged',
  'others',
  'all',
  'sent',
  'blocked',
] as const;

/** One mailbox view. */
export type MailView = (typeof MAIL_VIEWS)[number];

/** How the client treats a sender. */
export type SenderFlag = 'vip' | 'normal' | 'muted' | 'blocked';

/** Message priority computed from sender flag, contacts and category. */
export type MailPriority = 'high' | 'normal' | 'low' | 'hidden';

/** Message category guessed from its headers. */
export type MailCategory = 'person' | 'newsletter' | 'notification';

/** Server protocol: IMAP/SMTP or Exchange Web Services. */
export type MailProtocol = 'imap' | 'ews';

/** Server preset of a provider (`GET /mail/providers`, empty host = typed by the user). */
export interface MailProvider {
  readonly key: string;
  readonly label: string;
  readonly protocol: MailProtocol;
  readonly imap_host: string;
  readonly imap_port: number;
  readonly smtp_host: string;
  readonly smtp_port: number;
  readonly help: string;
  /** Where to create an app password. */
  readonly help_url: string | null;
}

/** Mail account (the password never leaves the backend). */
export interface MailAccount {
  readonly id: string;
  readonly label: string;
  readonly protocol: MailProtocol;
  /** `#rrggbb`, marks the account's mail in lists. */
  readonly color: string;
  /** Added below messages written from this account. */
  readonly signature: string;
  readonly email: string;
  readonly username: string;
  readonly imap_host: string;
  readonly imap_port: number;
  readonly smtp_host: string;
  readonly smtp_port: number;
  readonly last_sync: string | null;
  readonly last_error: string | null;
}

/** Body of `POST/PUT /mail/accounts` (empty password on PUT keeps the stored one). */
export interface MailAccountInput {
  readonly label: string;
  readonly protocol: MailProtocol;
  readonly color: string;
  readonly signature: string;
  readonly email: string;
  readonly username: string;
  readonly password: string;
  readonly imap_host: string;
  readonly imap_port: number;
  readonly smtp_host: string;
  readonly smtp_port: number;
}

/** Message row of the list. */
export interface MailSummary {
  readonly id: string;
  /** People contact of the sender (its photo is shown), null when unknown. */
  readonly contact_id: string | null;
  readonly account_id: string;
  readonly sender_email: string;
  readonly sender_name: string;
  readonly subject: string;
  readonly date: string;
  readonly snippet: string;
  readonly category: MailCategory;
  readonly is_read: boolean;
  readonly is_flagged: boolean;
  /** Pinned in AthenaCognis: listed first. */
  readonly is_pinned: boolean;
  /** Last time flagged for the Activity feed (naive UTC, AthenaCognis only); counts until the next activity reset time. */
  readonly activity_flagged_at: string | null;
  /** `inbox` (received) or `sent`. */
  /** Received, sent, or fetched from another server folder. */
  readonly mailbox: 'inbox' | 'sent' | 'folder';
  /** Moved to the Trash (naive UTC), null when not deleted. */
  readonly trashed_at: string | null;
  readonly recipients: string;
  readonly has_attachments: boolean;
  readonly summary: string | null;
  readonly needs_reply: boolean | null;
  readonly suggested_action: string | null;
  /** Mail Preview: AI title (null until generated). */
  readonly preview_title: string | null;
  /** Mail Preview: AI summary, at most 40 words. */
  readonly preview_text: string | null;
  readonly sender_flag: SenderFlag;
  readonly priority: MailPriority;
  /** Messages in the conversation (list only, 1 = alone). */
  readonly thread_count?: number;
  /** Distinct senders of the conversation (list only). */
  readonly thread_participants?: number;
}

/** Sender with treatment and stats. */
export interface MailSender {
  readonly email: string;
  readonly name: string;
  readonly flag: SenderFlag;
  readonly note: string;
  readonly contact_id: string | null;
  readonly message_count: number;
  readonly unread_count: number;
  readonly last_date: string | null;
}

/** Full message (`GET /mail/messages/{id}`). */
export interface MailDetail extends MailSummary {
  readonly cc: string;
  readonly body_text: string;
  readonly body_html: string | null;
  readonly attachments: readonly string[];
  readonly message_id: string | null;
  /** Message-IDs this message answers (References header), oldest first; last = direct parent. */
  readonly references?: readonly string[];
  readonly sender: MailSender;
  /** Latest folder-rule activity on this mail (single message view only). */
  readonly rule_activity?: MailRuleActivity | null;
}

/** Outcome of a sync, per account. */
export interface MailSyncResult {
  readonly account_id: string;
  readonly fetched: number;
  readonly error: string | null;
}

/** Outcome of `POST /mail/folders/reload` for one account. */
export interface MailFolderReload {
  readonly account_id: string;
  readonly folders: number;
  readonly error: string | null;
}

/** Step a running account sync is at (`GET /mail/sync/progress`). */
export interface MailSyncStep {
  readonly account_id: string;
  readonly step: string;
}

/** File uploaded with `POST /mail/uploads`, attached to a message being written. */
export interface MailUploadRef {
  readonly id: string;
  readonly filename: string;
  readonly content_type: string;
  readonly size: number;
}

/** Body of `POST /mail/send`. */
export interface MailOutgoing {
  readonly account_id: string;
  readonly to: readonly string[];
  readonly cc: readonly string[];
  /** Blind copies: delivered, never shown to the other recipients. */
  readonly bcc: readonly string[];
  readonly subject: string;
  /** Written text only: the server adds the account signature, then the quote. */
  readonly body: string;
  /** Formatted version of `body` (inline images as data URIs), null = plain text. */
  readonly body_html?: string | null;
  /** Uploaded files attached, in order. */
  readonly attachment_ids?: readonly string[];
  /** Quoted original (reply) or forwarded message, empty for a new message. */
  readonly quote: string;
  readonly reply_to_id: string | null;
  /** Forwarded message (the forward joins its conversation), null = not a forward. */
  readonly forward_of_id?: string | null;
  /** Draft the message was written in (removed from Drafts once queued). */
  readonly draft_id?: string | null;
  /** Scheduled send time (ISO with offset), null/omitted = as soon as possible. */
  readonly send_at?: string | null;
}

/** What the compose dialog was opened for. */
export type MailDraftKind = 'new' | 'reply' | 'forward';

/** Body of `POST /mail/drafts` and `PUT /mail/drafts/{id}`: addresses may be incomplete. */
export interface MailDraftInput {
  readonly account_id: string;
  readonly kind: MailDraftKind;
  readonly to: readonly string[];
  readonly cc: readonly string[];
  /** Blind copies: delivered, never shown to the other recipients. */
  readonly bcc: readonly string[];
  readonly subject: string;
  /** Written text only (signature and quote added when sending). */
  readonly body: string;
  /** Formatted version of `body` (inline images as data URIs), null = plain text. */
  readonly body_html?: string | null;
  /** Uploaded files attached, in order. */
  readonly attachment_ids?: readonly string[];
  /** Quoted original (reply) or forwarded message, empty for a new message. */
  readonly quote: string;
  readonly reply_to_id: string | null;
  /** Forwarded message (the forward joins its conversation), null = not a forward. */
  readonly forward_of_id?: string | null;
}

/** Saved draft (`GET /mail/drafts`), last edited first. */
export interface MailDraft extends MailDraftInput {
  readonly id: string;
  /** Files attached (still stored), in order. */
  readonly attachments?: readonly MailUploadRef[];
  /** Last save, naive UTC. */
  readonly updated: string;
  /** Moved to the Trash (naive UTC), null when not deleted. */
  readonly trashed_at: string | null;
}

/** Trash (`GET /mail/trash`): deleted mail and drafts, purged after the retention period. */
export interface MailTrash {
  /** Days an item stays in the Trash. */
  readonly retention_days: number;
  /** Deleted messages, last deleted first. */
  readonly messages: readonly MailSummary[];
  /** Deleted drafts, last deleted first. */
  readonly drafts: readonly MailDraft[];
}

/** State of an Outbox message. */
export type OutboxState = 'queued' | 'sending' | 'failed';

/** Message waiting in the Outbox (`GET /mail/outbox`) until the server accepts it. */
export interface MailOutboxItem {
  readonly id: string;
  readonly account_id: string;
  readonly to: readonly string[];
  readonly cc: readonly string[];
  readonly bcc: readonly string[];
  readonly subject: string;
  /** Written text (signature and quote added when sending). */
  readonly body: string;
  /** Naive UTC. */
  readonly created: string;
  readonly state: OutboxState;
  /** Last server error (failed messages). */
  readonly error: string | null;
  readonly attempts: number;
  /** Scheduled send time (naive UTC), null = as soon as possible. */
  readonly send_at: string | null;
}

/** Address already seen in stored mail (`GET /mail/addresses`). */
export interface MailAddressSuggestion {
  readonly email: string;
  readonly name: string;
  readonly count: number;
  readonly last_date: string;
}

/** Body of `PATCH /mail/messages/{id}` (omitted = unchanged). */
export interface MailStateChange {
  readonly is_read?: boolean;
  readonly is_flagged?: boolean;
  readonly is_pinned?: boolean;
  /** Flag for the current activity day (false: remove that flag only). */
  readonly is_activity?: boolean;
}

/** Server folder besides the inbox and Sent (`GET /mail/folders`), found at each sync. */
export interface MailFolder {
  readonly account_id: string;
  /** Server name (IMAP) or path below the mailbox root (Exchange). */
  readonly name: string;
  /** Hierarchy levels of the name, e.g. `["Projects", "ACME"]`. */
  readonly path: readonly string[];
  readonly unread: number;
  readonly total: number;
}

/** Text a regex condition matches. */
export type MailRuleField = 'from' | 'to' | 'subject' | 'body' | 'any';

/** Sender kinds a sender condition checks. */
/** listed: the sender is one of the condition's `emails`. */
export type MailSenderKind = 'contact' | 'vip' | 'unknown' | 'first' | 'listed';

/** Attachment kinds an attachment condition checks. */
export type MailAttachmentKind = 'any' | 'pdf' | 'image' | 'document' | 'archive';

/** One condition of a folder rule; `not` negates it. */
export type MailCondition = { readonly not?: boolean } & (
  | { readonly type: 'regex'; readonly field: MailRuleField; readonly pattern: string }
  | { readonly type: 'ai'; readonly description: string }
  | {
      readonly type: 'sender';
      readonly value: MailSenderKind;
      /** Addresses of a `listed` sender condition. */
      readonly emails?: readonly string[];
    }
  | {
      readonly type: 'attachment';
      readonly kind: MailAttachmentKind;
      readonly min_kb: number | null;
    }
  | {
      readonly type: 'time';
      /** 0 = Monday … 6 = Sunday; empty = every day. */
      readonly days: readonly number[];
      /** HH:MM, local time of `tz`; a window may cross midnight. */
      readonly start: string;
      readonly end: string;
      readonly tz: string;
    }
  | { readonly type: 'header'; readonly name: string; readonly pattern: string }
);

/** Kind of condition. */
export type MailConditionType = MailCondition['type'];

/** Group of conditions: all must match, or any one; `not` negates it. */
export interface MailConditionGroup {
  readonly op: 'all' | 'any';
  readonly items: readonly MailConditionNode[];
  readonly not?: boolean;
}

/** Condition or group of a rule's condition tree. */
export type MailConditionNode = MailCondition | MailConditionGroup;

/** What a rule does to the mail it catches (one move or AI pick at most). */
export type MailRuleAction =
  | { readonly type: 'move'; readonly folder: string }
  /** Let the routing model pick among `folders` (empty = all folders). */
  | { readonly type: 'ai_folder'; readonly folders: readonly string[] }
  /** Auto-reply (once per sender every 4 days, never to lists or robots). */
  | {
      readonly type: 'reply';
      readonly subject: string;
      readonly body: string;
      /** Days before the same sender is answered again (default 4, 0 = every mail). */
      readonly cooldown_days?: number;
    }
  | { readonly type: 'forward'; readonly to: string }
  | { readonly type: 'trash_after'; readonly days: number };

/** Kind of action. */
export type MailRuleActionType = MailRuleAction['type'];

/** Body of `POST /mail/rules`, `PUT /mail/rules/{id}` and `POST /mail/rules/test`. */
export interface MailRuleInput {
  /** Accounts the rule runs on (its folders must exist in each). */
  readonly account_ids: readonly string[];
  readonly name: string;
  readonly enabled: boolean;
  readonly conditions: MailConditionGroup;
  readonly actions: readonly MailRuleAction[];
}

/** Folder rule (`GET /mail/rules`), run in `position` order; the first match wins. */
export interface MailRule extends MailRuleInput {
  readonly id: string;
  readonly position: number;
}

/** Recent mail a tested rule would catch (`POST /mail/rules/test`). */
export interface MailRuleTestHit {
  readonly id: string;
  readonly sender_email: string;
  readonly sender_name: string;
  readonly subject: string;
  readonly date: string;
  /** Target folder (move or AI pick), null when the mail would stay. */
  readonly folder: string | null;
  readonly folder_label: string | null;
}

/** What a rule did to one mail (`GET /mail/rules/activity`). */
export interface MailRuleActivity {
  readonly id: string;
  readonly account_id: string;
  readonly rule_id: string | null;
  readonly rule_name: string;
  readonly message_id: string;
  readonly sender_email: string;
  readonly subject: string;
  readonly done: readonly { readonly type: MailRuleActionType; readonly detail: string }[];
  /** Naive UTC. */
  readonly created: string;
  readonly undone_at: string | null;
}

/** Action of `POST /mail/messages/batch` on the selected messages. */
export type MailBatchAction = 'read' | 'unread' | 'flag' | 'unflag' | 'pin' | 'unpin' | 'trash';

/** How `POST /mail/messages/{id}/unsubscribe` unsubscribed (link: open `url`). */
export interface MailUnsubscribeResult {
  readonly method: 'one_click' | 'mailto' | 'link';
  readonly url: string | null;
}

/** Recipient `POST /mail/mailing-lists` recognized as a mailing list, and how. */
export interface MailMailingList {
  readonly email: string;
  /** List name from its List-Id header, '' when unknown. */
  readonly name: string;
  readonly reason: 'list-post' | 'list-id' | 'mailing-list' | 'name';
}

/** Body of `PUT /mail/senders/{email}` (omitted = unchanged). */
export interface SenderChange {
  readonly flag?: SenderFlag;
  readonly note?: string;
}
