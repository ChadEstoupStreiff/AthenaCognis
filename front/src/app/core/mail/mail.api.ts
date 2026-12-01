import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import type {
  MailAccount,
  MailAccountInput,
  MailAddressSuggestion,
  MailBatchAction,
  MailDetail,
  MailDraft,
  MailDraftInput,
  MailFolder,
  MailFolderReload,
  MailMailingList,
  MailOutboxItem,
  MailOutgoing,
  MailProvider,
  MailRule,
  MailRuleActivity,
  MailRuleInput,
  MailRuleTestHit,
  MailSender,
  MailStateChange,
  MailSummary,
  MailSyncResult,
  MailSyncStep,
  MailTrash,
  MailUnsubscribeResult,
  MailUploadRef,
  MailView,
  SenderChange,
  SenderFlag,
} from '@domain/contracts';
import { firstValueFrom } from 'rxjs';
import { ApiClient, backendUrl } from '../api/api-client';
import { DataSync } from '../state/data-sync.service';

/** Filters of the message list. */
export interface MailListQuery {
  readonly view: MailView;
  /** Only these accounts, empty for all. */
  readonly accountIds: readonly string[];
  readonly search: string;
  readonly sender: string | null;
  readonly limit: number;
  /** Only mail from this People contact. */
  readonly contactId?: string | null;
  /** Search filters (`/mail/messages` parameters, null = unset). */
  readonly filters?: Readonly<Record<string, string | boolean | null>>;
  /** List pinned mail before the others (backend default: true). */
  readonly pinnedFirst?: boolean;
  /** Only mail of this server folder (replaces the view). */
  readonly folder?: string | null;
}

/**
 * URL of one sender.
 *
 * @param email - Address.
 * @returns Backend URL.
 */
function senderUrl(email: string): string {
  return backendUrl(`/mail/senders/${encodeURIComponent(email)}`);
}

/**
 * URL of one message.
 *
 * @param id - Message id.
 * @returns Backend URL.
 */
function messageUrl(id: string): string {
  return backendUrl(`/mail/messages/${encodeURIComponent(id)}`);
}

/**
 * Account filter as a query parameter.
 *
 * @param accountIds - Account ids, empty for all.
 * @returns Comma-separated ids, null (dropped) for all.
 */
function idsParam(accountIds: readonly string[]): string | null {
  return accountIds.length === 0 ? null : accountIds.join(',');
}

/** Mail client: accounts, sync, messages, senders, AI helpers. */
@Injectable({ providedIn: 'root' })
export class MailApi {
  private readonly api = inject(ApiClient);
  private readonly sync = inject(DataSync);
  private readonly http = inject(HttpClient);

  /**
   * Download URL of an attachment (fetched from the mail server on each request).
   *
   * @param messageId - Message id.
   * @param index - Attachment position, 0 = first.
   * @returns Backend URL.
   */
  attachmentUrl(messageId: string, index: number): string {
    return backendUrl(`/mail/messages/${encodeURIComponent(messageId)}/attachments/${index}`);
  }

  /**
   * Content of an attachment, for an in-page preview.
   *
   * @param messageId - Message id.
   * @param index - Attachment position, 0 = first.
   * @returns File content.
   */
  attachment(messageId: string, index: number): Promise<Blob> {
    return firstValueFrom(
      this.http.get(this.attachmentUrl(messageId, index), { responseType: 'blob' }),
    );
  }

  /**
   * Provider presets.
   *
   * @returns Presets.
   */
  providers(): Promise<MailProvider[]> {
    return this.api.get<MailProvider[]>(backendUrl('/mail/providers'));
  }

  /**
   * Accounts.
   *
   * @returns Accounts.
   */
  accounts(): Promise<MailAccount[]> {
    return this.api.get<MailAccount[]>(backendUrl('/mail/accounts'));
  }

  /**
   * Add or edit an account (the backend checks the login first).
   *
   * @param id - Account id, null to create.
   * @param input - Account fields.
   * @returns Saved account.
   */
  async saveAccount(id: string | null, input: MailAccountInput): Promise<MailAccount> {
    const account =
      id === null
        ? await this.api.post<MailAccount>(backendUrl('/mail/accounts'), input, { silent: true })
        : await this.api.put<MailAccount>(
            backendUrl(`/mail/accounts/${encodeURIComponent(id)}`),
            input,
            { silent: true },
          );
    this.sync.invalidate('mail');
    return account;
  }

  /**
   * Delete an account and its stored messages.
   *
   * @param id - Account id.
   */
  async deleteAccount(id: string): Promise<void> {
    await this.api.delete(backendUrl(`/mail/accounts/${encodeURIComponent(id)}`));
    this.sync.invalidate('mail');
  }

  /**
   * Fetch new messages.
   *
   * @param accountIds - Only these accounts, empty for all.
   * @returns Results per account.
   */
  async syncNow(accountIds: readonly string[]): Promise<MailSyncResult[]> {
    const results = await this.api.post<MailSyncResult[]>(backendUrl('/mail/sync'), undefined, {
      params: { account_ids: idsParam(accountIds) },
    });
    this.sync.invalidate('mail');
    return results;
  }

  /**
   * Step each running account sync is at.
   *
   * @returns One entry per account being synced.
   */
  async syncProgress(): Promise<MailSyncStep[]> {
    return this.api.get<MailSyncStep[]>(backendUrl('/mail/sync/progress'), { silent: true });
  }

  /**
   * Messages of a view.
   *
   * @param query - Filters.
   * @returns Message rows, newest first.
   */
  messages(query: MailListQuery): Promise<MailSummary[]> {
    return this.api.get<MailSummary[]>(backendUrl('/mail/messages'), {
      params: {
        view: query.view,
        account_ids: idsParam(query.accountIds),
        search: query.search.trim() === '' ? null : query.search,
        sender: query.sender,
        contact_id: query.contactId ?? null,
        ...query.filters,
        pinned_first: query.pinnedFirst ?? null,
        folder: query.folder ?? null,
        limit: query.limit,
      },
    });
  }

  /**
   * Unread count per view.
   *
   * @param accountIds - Only these accounts, empty for all.
   * @returns View → count.
   */
  counts(accountIds: readonly string[]): Promise<Partial<Record<MailView, number>>> {
    return this.api.get(backendUrl('/mail/counts'), {
      params: { account_ids: idsParam(accountIds) },
    });
  }

  /**
   * Server folders found at the last sync, with their unread and total mail.
   *
   * @param accountIds - Only these accounts, empty for all.
   * @returns Folders, per account in server order.
   */
  folders(accountIds: readonly string[]): Promise<MailFolder[]> {
    return this.api.get<MailFolder[]>(backendUrl('/mail/folders'), {
      params: { account_ids: idsParam(accountIds) },
      silent: true,
    });
  }

  /**
   * One message.
   *
   * @param id - Message id.
   * @returns Message.
   */
  message(id: string): Promise<MailDetail> {
    return this.api.get<MailDetail>(messageUrl(id));
  }

  /**
   * Conversation of a message (References headers), oldest first.
   *
   * @param id - Message id.
   * @returns Messages of the conversation, the given one included.
   */
  thread(id: string): Promise<MailDetail[]> {
    return this.api.get<MailDetail[]>(`${messageUrl(id)}/thread`);
  }

  /**
   * Change the read/flag state (pushed to the server).
   *
   * @param id - Message id.
   * @param state - New state.
   * @returns Server error, if any (the local change is kept).
   */
  async setState(id: string, state: MailStateChange): Promise<string | null> {
    const result = await this.api.patch<{ server_error: string | null }>(messageUrl(id), state);
    this.sync.invalidate('mail');
    return result.server_error;
  }

  /**
   * Apply one action to many selected messages.
   *
   * @param ids - Message ids.
   * @param action - What to do.
   * @returns Messages processed.
   */
  async batch(ids: readonly string[], action: MailBatchAction): Promise<number> {
    const result = await this.api.post<{ changed: number }>(backendUrl('/mail/messages/batch'), {
      ids,
      action,
    });
    this.sync.invalidate('mail', 'mail-trash');
    return result.changed;
  }

  /**
   * Move messages into a server folder of their account.
   *
   * @param ids - Message ids.
   * @param folder - Folder name, `INBOX` for the inbox.
   * @returns Messages moved.
   */
  async moveMessages(ids: readonly string[], folder: string): Promise<number> {
    const result = await this.api.post<{ moved: number }>(backendUrl('/mail/messages/move'), {
      ids,
      folder,
    });
    this.sync.invalidate('mail');
    return result.moved;
  }

  /**
   * Folder rules in run order.
   *
   * @returns Rules.
   */
  rules(): Promise<MailRule[]> {
    return this.api.get<MailRule[]>(backendUrl('/mail/rules'), { silent: true });
  }

  /**
   * Create or overwrite a folder rule.
   *
   * @param rule - Rule fields.
   * @param id - Rule to overwrite, null for a new one.
   * @returns Saved rule.
   */
  async saveRule(rule: MailRuleInput, id: string | null): Promise<MailRule> {
    const saved =
      id === null
        ? await this.api.post<MailRule>(backendUrl('/mail/rules'), rule)
        : await this.api.put<MailRule>(backendUrl(`/mail/rules/${encodeURIComponent(id)}`), rule);
    this.sync.invalidate('mail-rules');
    return saved;
  }

  /**
   * Recent received mail a rule would catch (nothing is done).
   *
   * @param rule - Rule fields, saved or not.
   * @returns Caught mail with its target folder.
   */
  testRule(rule: MailRuleInput): Promise<MailRuleTestHit[]> {
    return this.api.post<MailRuleTestHit[]>(backendUrl('/mail/rules/test'), rule);
  }

  /**
   * What the folder rules did, newest first.
   *
   * @param ruleId - Only this rule's activity, null for every rule.
   * @param limit - Newest entries returned, null for the server default.
   * @returns Rule activity.
   */
  ruleActivity(
    ruleId: string | null = null,
    limit: number | null = null,
  ): Promise<MailRuleActivity[]> {
    return this.api.get<MailRuleActivity[]>(backendUrl('/mail/rules/activity'), {
      params: { rule_id: ruleId, limit },
      silent: true,
    });
  }

  /**
   * Undo what a rule did to a mail.
   *
   * @param id - Activity entry id.
   * @returns Problems met (sent replies cannot come back), empty when fully undone.
   */
  async undoRuleActivity(id: string): Promise<string[]> {
    const result = await this.api.post<{ problems: string[] }>(
      backendUrl(`/mail/rules/activity/${encodeURIComponent(id)}/undo`),
    );
    this.sync.invalidate('mail', 'mail-rules');
    return result.problems;
  }

  /**
   * Remove a folder rule.
   *
   * @param id - Rule id.
   */
  async deleteRule(id: string): Promise<void> {
    await this.api.delete(backendUrl(`/mail/rules/${encodeURIComponent(id)}`));
    this.sync.invalidate('mail-rules');
  }

  /**
   * Set the run order of the folder rules.
   *
   * @param ids - Rule ids, first runs first.
   */
  async reorderRules(ids: readonly string[]): Promise<void> {
    await this.api.put(backendUrl('/mail/rules-order'), { ids });
    this.sync.invalidate('mail-rules');
  }

  /**
   * Queue the received mail already stored for folder routing (runs in the background).
   *
   * @param accountIds - Only these accounts, empty for all.
   * @returns Messages queued.
   */
  async applyRules(accountIds: readonly string[]): Promise<number> {
    const result = await this.api.post<{ queued: number }>(backendUrl('/mail/rules/apply'), {
      account_ids: accountIds,
    });
    return result.queued;
  }

  /**
   * Re-list the server folders (sync only fetches their mail).
   *
   * @param accountIds - Only these accounts, empty for all.
   * @returns Results per account.
   */
  async reloadFolders(accountIds: readonly string[]): Promise<MailFolderReload[]> {
    const results = await this.api.post<MailFolderReload[]>(
      backendUrl('/mail/folders/reload'),
      undefined,
      { params: { account_ids: idsParam(accountIds) } },
    );
    this.sync.invalidate('mail');
    return results;
  }

  /**
   * Create a server folder (top level or below a parent).
   *
   * @param accountId - Account id.
   * @param parent - Parent folder name, null for top level.
   * @param name - New folder's own name.
   * @returns Full name.
   */
  async createFolder(accountId: string, parent: string | null, name: string): Promise<string> {
    const result = await this.api.post<{ name: string }>(backendUrl('/mail/folders/create'), {
      account_id: accountId,
      parent,
      name,
    });
    this.sync.invalidate('mail');
    return result.name;
  }

  /**
   * Rename the last level of a server folder (subfolders, mail and rules follow).
   *
   * @param accountId - Account id.
   * @param name - Current full name.
   * @param newName - New last level.
   * @returns New full name.
   */
  async renameFolder(accountId: string, name: string, newName: string): Promise<string> {
    const result = await this.api.post<{ name: string }>(backendUrl('/mail/folders/rename'), {
      account_id: accountId,
      name,
      new_name: newName,
    });
    this.sync.invalidate('mail');
    return result.name;
  }

  /**
   * Delete a server folder with its subfolders and mail (on the server too).
   *
   * @param accountId - Account id.
   * @param name - Folder name.
   */
  async deleteFolder(accountId: string, name: string): Promise<void> {
    await this.api.post(backendUrl('/mail/folders/delete'), { account_id: accountId, name });
    this.sync.invalidate('mail');
  }

  /**
   * Unsubscribe from the mailing list of a message.
   *
   * @param id - Message id.
   * @returns Method used (and the link to open for `link`).
   */
  async unsubscribe(id: string): Promise<MailUnsubscribeResult> {
    const result = await this.api.post<MailUnsubscribeResult>(`${messageUrl(id)}/unsubscribe`);
    this.sync.invalidate('mail');
    return result;
  }

  /**
   * Mark a whole view read.
   *
   * @param view - View.
   * @param accountIds - Only these accounts, empty for all.
   * @returns Messages marked.
   */
  async markAllRead(view: MailView, accountIds: readonly string[]): Promise<number> {
    const result = await this.api.post<{ marked: number }>(backendUrl('/mail/messages/read-all'), {
      view,
      account_ids: accountIds,
    });
    this.sync.invalidate('mail');
    return result.marked;
  }

  /**
   * AI triage of a message.
   *
   * @param id - Message id.
   * @returns Updated message.
   */
  async summarize(id: string): Promise<MailDetail> {
    const message = await this.api.post<MailDetail>(`${messageUrl(id)}/summarize`);
    this.sync.invalidate('mail');
    return message;
  }

  /**
   * Queue Mail Previews (AI title + 40-word summary).
   *
   * @param ids - Message ids.
   * @returns Messages queued.
   */
  async queuePreviews(ids: readonly string[]): Promise<number> {
    const result = await this.api.post<{ queued: number }>(backendUrl('/mail/previews'), { ids });
    return result.queued;
  }

  /**
   * Mail Previews waiting or running.
   *
   * @returns Open tasks.
   */
  async pendingPreviews(): Promise<number> {
    const result = await this.api.get<{ pending: number }>(backendUrl('/mail/previews/pending'), {
      silent: true,
    });
    return result.pending;
  }

  /**
   * AI reply draft.
   *
   * @param id - Message id.
   * @param instruction - What to say.
   * @returns Reply body.
   */
  async draftReply(id: string, instruction: string): Promise<string> {
    const result = await this.api.post<{ body: string }>(`${messageUrl(id)}/draft-reply`, {
      instruction,
    });
    return result.body;
  }

  /**
   * AI briefing of unread mail.
   *
   * @param accountIds - Only these accounts, empty for all.
   * @returns Markdown.
   */
  async digest(accountIds: readonly string[]): Promise<string> {
    const result = await this.api.post<{ markdown: string }>(backendUrl('/mail/digest'), {
      account_ids: accountIds,
    });
    return result.markdown;
  }

  /**
   * Queue a message in the Outbox (sent in the background).
   *
   * @param mail - Message.
   * @returns Queued Outbox message.
   */
  async send(mail: MailOutgoing): Promise<MailOutboxItem> {
    const queued = await this.api.post<MailOutboxItem>(backendUrl('/mail/send'), mail);
    this.sync.invalidate('mail', 'mail-drafts');
    return queued;
  }

  /**
   * Saved drafts.
   *
   * @returns Drafts, last edited first.
   */
  drafts(): Promise<MailDraft[]> {
    return this.api.get<MailDraft[]>(backendUrl('/mail/drafts'), { silent: true });
  }

  /**
   * Upload a file to attach to the message being written.
   *
   * @param file - File.
   * @returns Stored attachment.
   */
  async uploadAttachment(file: File): Promise<MailUploadRef> {
    const form = new FormData();
    form.append('file', file, file.name);
    return this.api.post<MailUploadRef>(backendUrl('/mail/uploads'), form);
  }

  /**
   * Copy a message's attachments into uploads, to attach them to its forward.
   *
   * @param id - Forwarded message id.
   * @returns Stored attachments (files above the size limit left out).
   */
  async forwardAttachments(id: string): Promise<MailUploadRef[]> {
    return this.api.post<MailUploadRef[]>(`${messageUrl(id)}/forward-attachments`);
  }

  /**
   * Save a draft: create it, or overwrite it when `id` is given.
   *
   * @param draft - Compose fields.
   * @param id - Draft to overwrite, null creates one.
   * @returns Saved draft.
   */
  async saveDraft(draft: MailDraftInput, id: string | null): Promise<MailDraft> {
    const saved =
      id === null
        ? await this.api.post<MailDraft>(backendUrl('/mail/drafts'), draft)
        : await this.api.put<MailDraft>(
            backendUrl(`/mail/drafts/${encodeURIComponent(id)}`),
            draft,
          );
    this.sync.invalidate('mail-drafts');
    return saved;
  }

  /**
   * Move a draft to the Trash.
   *
   * @param id - Draft id.
   */
  async deleteDraft(id: string): Promise<void> {
    await this.api.delete(backendUrl(`/mail/drafts/${encodeURIComponent(id)}`));
    this.sync.invalidate('mail-drafts', 'mail-trash');
  }

  /**
   * Put a trashed draft back in the Drafts box.
   *
   * @param id - Draft id.
   */
  async restoreDraft(id: string): Promise<void> {
    await this.api.post(backendUrl(`/mail/drafts/${encodeURIComponent(id)}/restore`));
    this.sync.invalidate('mail-drafts', 'mail-trash');
  }

  /**
   * Move a message to the Trash (local only, the server copy stays).
   *
   * @param id - Message id.
   */
  async deleteMessage(id: string): Promise<void> {
    await this.api.delete(messageUrl(id));
    this.sync.invalidate('mail', 'mail-trash');
  }

  /**
   * Put a trashed message back in its views.
   *
   * @param id - Message id.
   */
  async restoreMessage(id: string): Promise<void> {
    await this.api.post(`${messageUrl(id)}/restore`);
    this.sync.invalidate('mail', 'mail-trash');
  }

  /**
   * Trash content (items past the retention period are purged first).
   *
   * @returns Deleted messages and drafts.
   */
  trash(): Promise<MailTrash> {
    return this.api.get<MailTrash>(backendUrl('/mail/trash'), { silent: true });
  }

  /**
   * Remove every Trash item for good.
   *
   * @returns Items removed.
   */
  async emptyTrash(): Promise<number> {
    const result = await this.api.delete<{ purged: number }>(backendUrl('/mail/trash'));
    this.sync.invalidate('mail-trash');
    return result.purged;
  }

  /**
   * Messages waiting to be sent.
   *
   * @returns Outbox, oldest first.
   */
  outbox(): Promise<MailOutboxItem[]> {
    return this.api.get<MailOutboxItem[]>(backendUrl('/mail/outbox'), { silent: true });
  }

  /**
   * Queue a failed Outbox message again.
   *
   * @param id - Outbox id.
   */
  async retryOutgoing(id: string): Promise<void> {
    await this.api.post(backendUrl(`/mail/outbox/${encodeURIComponent(id)}/retry`));
    this.sync.invalidate('mail');
  }

  /**
   * Send a scheduled Outbox message now.
   *
   * @param id - Outbox id.
   */
  async sendOutgoingNow(id: string): Promise<void> {
    await this.api.post(backendUrl(`/mail/outbox/${encodeURIComponent(id)}/send-now`));
    this.sync.invalidate('mail');
  }

  /**
   * Remove a message from the Outbox without sending it.
   *
   * @param id - Outbox id.
   */
  async discardOutgoing(id: string): Promise<void> {
    await this.api.delete(backendUrl(`/mail/outbox/${encodeURIComponent(id)}`));
    this.sync.invalidate('mail');
  }

  /**
   * Addresses already seen in stored mail (senders, recipients, cc).
   *
   * @param search - Text typed in a recipient field.
   * @returns Suggestions, most frequent first.
   */
  suggestAddresses(search: string): Promise<MailAddressSuggestion[]> {
    return this.api.get<MailAddressSuggestion[]>(backendUrl('/mail/addresses'), {
      params: { search },
      silent: true,
    });
  }

  /**
   * Recipients that are mailing lists (stored list headers, list-like names).
   *
   * @param addresses - To, Cc and Bcc recipients.
   * @returns Lists, in recipient order.
   */
  mailingLists(addresses: readonly string[]): Promise<MailMailingList[]> {
    return this.api.post<MailMailingList[]>(
      backendUrl('/mail/mailing-lists'),
      { addresses },
      { silent: true },
    );
  }

  /**
   * Senders.
   *
   * @param flag - Only this flag.
   * @param search - Name or address.
   * @returns Senders, latest correspondents first.
   */
  senders(flag: SenderFlag | null, search: string): Promise<MailSender[]> {
    return this.api.get<MailSender[]>(backendUrl('/mail/senders'), {
      params: { flag, search: search.trim() === '' ? null : search },
    });
  }

  /**
   * Change how a sender is treated.
   *
   * @param email - Address.
   * @param change - New flag and/or note.
   * @returns Sender.
   */
  async updateSender(email: string, change: SenderChange): Promise<MailSender> {
    const sender = await this.api.put<MailSender>(senderUrl(email), change);
    this.sync.invalidate('mail');
    return sender;
  }

  /**
   * Save the note kept about a sender (no refetch: called while typing).
   *
   * @param email - Address.
   * @param note - Note.
   */
  async saveSenderNote(email: string, note: string): Promise<void> {
    await this.api.put(senderUrl(email), { note }, { silent: true });
  }

  /**
   * Link a sender to People (creates the contact when needed).
   *
   * @param email - Address.
   * @returns Contact id.
   */
  async linkContact(email: string): Promise<string> {
    const result = await this.api.post<{ contact_id: string }>(`${senderUrl(email)}/contact`);
    this.sync.invalidate('mail', 'contacts');
    return result.contact_id;
  }
}
