import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  inject,
  input,
  resource,
  linkedSignal,
  signal,
  untracked,
} from '@angular/core';
import { Location } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import type {
  MailBatchAction,
  MailDetail,
  MailDraft,
  MailStateChange,
  MailSummary,
  MailUnsubscribeResult,
  MailView,
  SenderFlag,
} from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { IconFieldModule } from 'primeng/iconfield';
import { InputIconModule } from 'primeng/inputicon';
import { InputTextModule } from 'primeng/inputtext';
import { MultiSelectModule } from 'primeng/multiselect';
import { PopoverModule } from 'primeng/popover';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TextareaModule } from 'primeng/textarea';
import { TooltipModule } from 'primeng/tooltip';
import { MailApi } from '../../core/mail/mail.api';
import { NotifyService } from '../../core/notify/notify.service';
import { AutosaveController } from '../../core/state/autosave';
import { SettingsStore } from '../../core/settings/settings.store';
import { DataSync } from '../../core/state/data-sync.service';
import { latestValue } from '../../core/state/latest-value';
import { ContactAvatarComponent } from '../../shared/ui/contact-avatar.component';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import { persistedWidth } from '../../shared/ui/persisted-width';
import { ResizeHandleComponent } from '../../shared/ui/resize-handle.component';
import { SaveStatusComponent } from '../../shared/ui/save-status.component';
import { triggerDownload } from '../../core/files/files.api';
import { type AttachmentRef, previewType } from './attachment-preview';
import { MailAttachmentPreviewComponent } from './attachment-preview-dialog.component';
import { MailComposeDialogComponent } from './compose-dialog.component';
import { MailDraftsComponent } from './drafts-panel.component';
import { MailDraftsStore } from './drafts.store';
import { MailAddressesComponent } from './mail-addresses.component';
import { MailFiltersPanelComponent } from './mail-filters-panel.component';
import { activeFilterCount, EMPTY_FILTERS, filterParams, type MailFilters } from './mail-filters';
import { MailThreadComponent, type ThreadAttachment } from './mail-thread.component';
import { PreviewIconComponent } from './preview-icon.component';
import {
  type AvatarColors,
  avatarColorsOf,
  FLAG_META,
  initialsOf,
  isActivityToday,
  threadBadge,
  listName,
  mailDateTime,
  mailTime,
  PRIORITY_VIEW,
  senderLabel,
  VIEW_META,
} from './mail-model';
import { LongPressTracker } from './long-press';
import { pruned, toggled, withRange } from './mail-selection';
import { MailOutboxComponent } from './outbox-panel.component';
import { MailOutboxStore } from './outbox.store';
import { MailTrashComponent } from './trash-panel.component';
import { MailTrashStore } from './trash.store';
import { SendersPanelComponent } from './senders-panel.component';

/** Yellow lightning of the "Add to Activity feed" button (off: icon only, on: filled). */
const ACTIVITY_OFF_STYLE = { color: 'var(--p-yellow-500)' };
const ACTIVITY_ON_STYLE = {
  color: 'var(--p-surface-900)',
  background: 'var(--p-yellow-400)',
  borderColor: 'var(--p-yellow-400)',
};
const PAGE_SIZE = 50;
const SEARCH_DEBOUNCE_MS = 250;
/** Reload of the stored mail while the page is open (the backend fetches in the background). */
const AUTO_REFRESH_MS = 60_000;
const NOTE_ROWS = 3;
const PREVIEW_POLL_MS = 4_000;
const SIDE_WIDTH_KEY = 'ac.mail.sideWidth';
const DEFAULT_SIDE_WIDTH = 220;
const SIDE_MIN_WIDTH = 180;
const MAIN_MIN_WIDTH = 420;
const CONTACT_WIDTH_KEY = 'ac.mail.contactWidth';
const CONTACT_MIN_WIDTH = 200;
const SENDER_MIN_WIDTH = 280;
/** Avatar sizes (px), matching `.avatar` and `.avatar.large` in the stylesheet. */
const AVATAR_SIZE = 34;
const LARGE_AVATAR_SIZE = 42;

/** What the compose dialog opens with. */
interface ComposeRequest {
  readonly replyTo: MailDetail | null;
  readonly forwardOf?: MailDetail | null;
  readonly to: string | null;
  /** Saved draft to resume. */
  readonly draft?: MailDraft | null;
}

/** Buttons of the bulk toolbar shown while mail is selected. */
const BULK_ACTIONS: readonly {
  readonly action: MailBatchAction;
  readonly icon: string;
  readonly label: string;
}[] = [
  { action: 'read', icon: 'pi pi-eye', label: 'Mark read' },
  { action: 'unread', icon: 'pi pi-eye-slash', label: 'Mark unread' },
  { action: 'flag', icon: 'pi pi-flag-fill', label: 'Flag' },
  { action: 'unflag', icon: 'pi pi-flag', label: 'Unflag' },
  { action: 'pin', icon: 'pi pi-thumbtack', label: 'Pin' },
  { action: 'unpin', icon: 'pi pi-minus-circle', label: 'Unpin' },
  { action: 'trash', icon: 'pi pi-trash', label: 'Move to Trash' },
];
/** Notification after a bulk action ("3 marked read"). */
const BULK_DONE: Readonly<Record<MailBatchAction, string>> = {
  read: 'marked read',
  unread: 'marked unread',
  flag: 'flagged',
  unflag: 'unflagged',
  pin: 'pinned',
  unpin: 'unpinned',
  trash: 'moved to Trash',
};
/** Notification after an unsubscribe done without the browser. */
const UNSUBSCRIBE_DONE: Readonly<Record<MailUnsubscribeResult['method'], string>> = {
  one_click: 'Unsubscribed',
  mailto: 'Unsubscribe request queued in Outbox',
  link: 'Unsubscribe page opened',
};

/** Mail client: smart views, AI triage, sender flags, reply. */
@Component({
  selector: 'ac-mail-page',
  imports: [
    FormsModule,
    RouterLink,
    ButtonModule,
    IconFieldModule,
    InputIconModule,
    InputTextModule,
    MultiSelectModule,
    SelectButtonModule,
    TextareaModule,
    TooltipModule,
    ContactAvatarComponent,
    MarkdownViewComponent,
    ResizeHandleComponent,
    SaveStatusComponent,
    MailAttachmentPreviewComponent,
    MailComposeDialogComponent,
    MailDraftsComponent,
    MailAddressesComponent,
    MailThreadComponent,
    MailFiltersPanelComponent,
    PopoverModule,
    PreviewIconComponent,
    SendersPanelComponent,
    MailOutboxComponent,
    MailTrashComponent,
  ],
  templateUrl: './mail.page.html',
  host: { '(document:keydown.escape)': 'onEscape()' },
  styleUrl: './mail.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MailPage {
  protected readonly activityOffStyle = ACTIVITY_OFF_STYLE;
  protected readonly activityOnStyle = ACTIVITY_ON_STYLE;
  private readonly mail = inject(MailApi);
  /** Outbox: mail waiting to be sent (count in the sidebar). */
  protected readonly outbox = inject(MailOutboxStore);
  /** Drafts box (count in the sidebar). */
  protected readonly drafts = inject(MailDraftsStore);
  /** Trash: deleted mail and drafts (count in the sidebar). */
  protected readonly trash = inject(MailTrashStore);
  private readonly sync = inject(DataSync);
  private readonly notify = inject(NotifyService);
  protected readonly settings = inject(SettingsStore);
  private readonly router = inject(Router);
  private readonly location = inject(Location);
  private searchTimer: ReturnType<typeof setTimeout> | null = null;
  /** Messages already marked read by opening them (reloads do not mark them twice). */
  private readonly markedRead = new Set<string>();
  /** Message whose sender note is loaded (refetches keep the note being typed). */
  private noteOwner: string | null = null;

  /** Query parameter: message to open (links from People and Activity). */
  readonly open = input<string | undefined>(undefined);

  protected readonly views = VIEW_META;
  protected readonly bulkActions = BULK_ACTIONS;
  /** Listed messages ticked for a bulk action. */
  protected readonly selected = signal<ReadonlySet<string>>(new Set());
  protected readonly selecting = computed(() => this.selected().size > 0);
  protected readonly allSelected = computed(
    () => this.rows().length > 0 && this.rows().every((row) => this.selected().has(row.id)),
  );
  /** Row picked last (start of a shift-click range). */
  private lastPicked: number | null = null;
  /** Long press on a row starts the selection. */
  private readonly longPress = new LongPressTracker();
  protected readonly unsubscribing = signal(false);
  /** Sender treatments for the select button (needs a mutable array). */
  protected readonly flagOptions = [...FLAG_META];
  protected readonly noteRows = NOTE_ROWS;
  protected readonly senderLabel = senderLabel;
  protected readonly listName = listName;
  protected readonly threadBadge = threadBadge;
  /** Sidebar width, dragged with the splitter and remembered. */
  protected readonly sideWidth = persistedWidth(SIDE_WIDTH_KEY, DEFAULT_SIDE_WIDTH);
  protected readonly defaultSideWidth = DEFAULT_SIDE_WIDTH;
  protected readonly sideMinWidth = SIDE_MIN_WIDTH;
  protected readonly mainMinWidth = MAIN_MIN_WIDTH;
  /** Contact panel width; 0 = default (sender 2/3, contact 1/3). */
  protected readonly contactWidth = persistedWidth(CONTACT_WIDTH_KEY, 0);
  protected readonly contactMinWidth = CONTACT_MIN_WIDTH;
  protected readonly senderMinWidth = SENDER_MIN_WIDTH;
  protected readonly avatarSize = AVATAR_SIZE;
  protected readonly largeAvatarSize = LARGE_AVATAR_SIZE;
  protected readonly mailTime = mailTime;
  protected readonly mailDateTime = mailDateTime;

  protected readonly mode = signal<'mail' | 'senders' | 'drafts' | 'outbox' | 'trash'>('mail');
  protected readonly view = signal<MailView>('priority');
  /** Shown accounts, empty for all. */
  protected readonly accountIds = signal<readonly string[]>([]);
  protected readonly query = signal('');
  /** Search filters (Filters panel next to the search). */
  protected readonly filters = signal<MailFilters>(EMPTY_FILTERS);
  protected readonly filterCount = computed(() => activeFilterCount(this.filters()));
  protected readonly emptyFilters = EMPTY_FILTERS;
  private readonly debouncedQuery = signal('');
  protected readonly senderFilter = signal<string | null>(null);
  protected readonly limit = signal(PAGE_SIZE);
  /** Open message: the `open` query parameter (browser Back returns to the list). */
  protected readonly selectedId = computed(() => this.open() ?? null);
  /** The open message was reached from the list: Back pops history instead of navigating. */
  private openedFromList = false;
  /** Remote images: Settings → Mail default, reset for each opened message. */
  protected readonly allowImages = linkedSignal({
    source: () => ({
      id: this.selectedId(),
      auto: this.settings.get('mail_auto_download_images'),
    }),
    computation: (source) => source.auto,
  });
  /** Messages whose Mail Preview the user switched off (original subject shown). */
  private readonly previewHidden = signal<ReadonlySet<string>>(new Set());
  /** Messages whose Mail Preview is being generated. */
  protected readonly previewing = signal<ReadonlySet<string>>(new Set());
  private previewPoll: ReturnType<typeof setTimeout> | null = null;
  protected readonly syncing = signal(false);
  protected readonly summarizing = signal(false);
  protected readonly digesting = signal(false);
  protected readonly digestText = signal<string | null>(null);
  /** Open compose dialog: new message, reply or forward. */
  protected readonly compose = signal<ComposeRequest | null>(null);
  /**
   * Open request as a list, tracked by identity: a new request replaces the dialog
   * (the previous one keeps its draft) instead of reusing it.
   */
  protected readonly composeRequests = computed(() => {
    const request = this.compose();
    return request === null ? [] : [request];
  });
  /** Compose dialog collapsed to its bottom-right bar. */
  protected readonly composeMinimized = signal(false);
  /** Attachment shown in the preview dialog. */
  protected readonly attachmentPreview = signal<AttachmentRef | null>(null);
  protected readonly note = signal('');

  protected readonly accounts = resource({
    params: () => ({ version: this.sync.version('mail')() }),
    loader: () => this.mail.accounts(),
  });
  /** Accounts, empty while loading or on error (`value()` throws on error). */
  /** Accounts, kept while reloading so the layout never flashes. */
  protected readonly accountList = latestValue(this.accounts, []);
  protected readonly hasAccounts = computed(() => this.accountList().length > 0);
  /** Accounts known (loaded or failed): decides between the mailbox and "Add account". */
  protected readonly accountsSettled = computed(
    () => this.accounts.hasValue() || this.accounts.status() === 'error',
  );
  protected readonly counts = resource({
    params: () =>
      this.hasAccounts()
        ? { accounts: this.accountIds(), version: this.sync.version('mail')() }
        : undefined,
    loader: ({ params }) => this.mail.counts(params.accounts),
  });
  protected readonly list = resource({
    params: () =>
      this.hasAccounts()
        ? {
            view: this.view(),
            accountIds: this.accountIds(),
            search: this.debouncedQuery(),
            sender: this.senderFilter(),
            filters: filterParams(this.filters()),
            pinnedFirst: this.settings.get('mail_pinned_first'),
            limit: this.limit(),
            version: this.sync.version('mail')(),
          }
        : undefined,
    loader: ({ params }) => this.mail.messages(params),
  });
  protected readonly message = resource({
    params: () => {
      const id = this.selectedId();
      return id === null ? undefined : { id, version: this.sync.version('mail')() };
    },
    loader: ({ params }) => this.mail.message(params.id),
  });
  protected readonly thread = resource({
    params: () => {
      const id = this.selectedId();
      return id === null ? undefined : { id, version: this.sync.version('mail')() };
    },
    loader: ({ params }) => this.mail.thread(params.id),
  });

  /** Unread count per view (empty until loaded or on error). */
  protected readonly unreadCounts = latestValue(this.counts, {});
  /** Listed messages (empty until loaded or on error). */
  protected readonly rows = latestValue(this.list, []);
  /** Open message, null when none, loading or failed. */
  private readonly loadedMessage = latestValue<MailDetail | null>(this.message, null);
  protected readonly openMessage = computed(() =>
    this.selectedId() === null ? null : this.loadedMessage(),
  );
  private readonly loadedThread = latestValue<readonly MailDetail[]>(this.thread, []);
  /** Conversation of the open message, oldest first (just the message until loaded). */
  protected readonly conversation = computed<readonly MailDetail[]>(() => {
    const opened = this.openMessage();
    if (opened === null) {
      return [];
    }
    const thread = this.loadedThread();
    return thread.some((mail) => mail.id === opened.id)
      ? thread.map((mail) => (mail.id === opened.id ? opened : mail))
      : [opened];
  });
  /** Some message of the conversation is HTML (remote images may be blocked). */
  protected readonly hasHtml = computed(() =>
    this.conversation().some((mail) => mail.body_html !== null),
  );
  private readonly accountColors = computed(
    () => new Map(this.accountList().map((account) => [account.id, account.color])),
  );
  /** Legend: selected accounts, all of them when none is picked. */
  protected readonly legendAccounts = computed(() => {
    const picked = new Set(this.accountIds());
    const accounts = this.accountList();
    return picked.size === 0 ? accounts : accounts.filter((account) => picked.has(account.id));
  });
  protected readonly currentView = computed(
    () => VIEW_META.find((meta) => meta.view === this.view()) ?? PRIORITY_VIEW,
  );
  protected readonly syncErrors = computed(() =>
    this.accountList().filter((account) => account.last_error !== null),
  );
  protected readonly noteSave = new AutosaveController<{ email: string; note: string }>(
    (value) => this.mail.saveSenderNote(value.email, value.note),
    inject(DestroyRef),
  );

  /** Load the sender note, mark the conversation read, sync on open, refresh with background fetches. */
  constructor() {
    effect(() => {
      const message = this.openMessage() ?? undefined;
      untracked(() => {
        if (message?.id !== this.noteOwner) {
          this.noteOwner = message?.id ?? null;
          this.note.set(message?.sender.note ?? '');
        }
      });
    });
    effect(() => {
      const unread = this.conversation().filter((mail) => !mail.is_read);
      untracked(() => {
        this.markRead(unread);
      });
    });
    effect(() => {
      const ids = this.rows().map((row) => row.id);
      untracked(() => {
        this.selected.update((set) => pruned(set, ids));
      });
    });
    effect(() => {
      const opened = this.open() !== undefined;
      untracked(() => {
        if (opened) {
          this.mode.set('mail');
        } else {
          this.openedFromList = false;
        }
      });
    });
    this.startAutoSync(inject(DestroyRef));
  }

  /**
   * Sync once accounts are known, then show mail fetched in the background; stop timers on destroy.
   *
   * @param destroyRef - Page lifetime.
   */
  private startAutoSync(destroyRef: DestroyRef): void {
    let firstLoad = true;
    effect(() => {
      if (this.hasAccounts() && firstLoad) {
        firstLoad = false;
        untracked(() => void this.syncNow(true));
      }
    });
    const timer = setInterval(() => {
      if (this.hasAccounts() && this.settings.get('mail_auto_fetch')) {
        this.sync.invalidate('mail');
      }
    }, AUTO_REFRESH_MS);
    destroyRef.onDestroy(() => {
      clearInterval(timer);
      this.longPress.cancel();
      if (this.previewPoll !== null) {
        clearTimeout(this.previewPoll);
      }
    });
  }

  /**
   * Whether a message is flagged for today's Activity feed (resets at Settings → Mail → Activity reset time).
   *
   * @param mail - Message.
   * @returns True when flagged since the last reset.
   */
  protected isActivity(mail: MailSummary): boolean {
    return isActivityToday(mail, this.settings.get('mail_activity_reset_time'));
  }

  /**
   * Tooltip of the Pin button (mentions the top position only when pinned mail heads lists).
   *
   * @returns Tooltip text.
   */
  protected pinTooltip(): string {
    return this.settings.get('mail_pinned_first') ? 'Pin (keeps it on top)' : 'Pin';
  }

  /**
   * Whether the row at this index is the last pinned one, followed by unpinned mail.
   *
   * @param index - Row index in the list.
   * @returns True when a divider belongs below this row.
   */
  protected endsPinnedGroup(index: number): boolean {
    if (!this.settings.get('mail_pinned_first')) {
      return false;
    }
    const list = this.rows();
    const next = list[index + 1];
    return !!list[index]?.is_pinned && !!next && !next.is_pinned;
  }

  /**
   * Switch view (clears the sender filter and selection).
   *
   * @param view - View.
   */
  protected openView(view: MailView): void {
    this.mode.set('mail');
    this.view.set(view);
    this.senderFilter.set(null);
    this.limit.set(PAGE_SIZE);
    this.clearSelection();
    this.closeMessage();
  }

  /**
   * Start watching a press on a row (a long press selects it).
   *
   * @param index - Row position.
   * @param event - Pointer down.
   */
  protected onRowPointerDown(index: number, event: PointerEvent): void {
    if (event.button !== 0) {
      return;
    }
    this.longPress.start(event.clientX, event.clientY, () => {
      this.pickAt(index, false);
    });
  }

  /**
   * Cancel the long press when the pointer moves away (scrolling).
   *
   * @param event - Pointer move.
   */
  protected onRowPointerMove(event: PointerEvent): void {
    this.longPress.move(event.clientX, event.clientY);
  }

  /** Cancel the long press (pointer released, left or cancelled). */
  protected onRowPointerEnd(): void {
    this.longPress.cancel();
  }

  /**
   * Keep the browser menu from opening at the end of a touch long press.
   *
   * @param event - Context menu.
   */
  protected onRowContextMenu(event: Event): void {
    if (this.longPress.hasFired()) {
      event.preventDefault();
    }
  }

  /**
   * Click or Enter on a row: toggles it while selecting, opens it otherwise.
   *
   * @param index - Row position.
   * @param event - Click or key press (shift picks a range).
   */
  protected onRowClick(index: number, event: Event): void {
    if (this.longPress.consumeFired()) {
      return;
    }
    if (this.selecting()) {
      const shift =
        (event instanceof MouseEvent || event instanceof KeyboardEvent) && event.shiftKey;
      this.pickAt(index, shift);
      return;
    }
    const row = this.rows()[index];
    if (row !== undefined) {
      this.openMail(row.id);
    }
  }

  /**
   * Space on a row: select or unselect it (keyboard way into the selection).
   *
   * @param index - Row position.
   * @param event - Key press (default scroll prevented).
   */
  protected onRowSpace(index: number, event: Event): void {
    event.preventDefault();
    this.pickAt(index, false);
  }

  /**
   * Toggle a row, or add the range from the row picked last.
   *
   * @param index - Row position.
   * @param range - Add the range instead of toggling.
   */
  private pickAt(index: number, range: boolean): void {
    const ids = this.rows().map((row) => row.id);
    const id = ids[index];
    if (id === undefined) {
      return;
    }
    const from = range ? this.lastPicked : null;
    this.selected.update((set) =>
      from === null ? toggled(set, id) : withRange(set, ids, from, index),
    );
    this.lastPicked = index;
  }

  /** Select every listed row, or none when they already are. */
  protected toggleAll(): void {
    this.selected.set(this.allSelected() ? new Set() : new Set(this.rows().map((row) => row.id)));
    this.lastPicked = null;
  }

  /** Untick every row. */
  protected clearSelection(): void {
    this.selected.set(new Set());
    this.lastPicked = null;
  }

  /**
   * Apply one action to the ticked rows.
   *
   * @param action - What to do.
   */
  protected async applyBulk(action: MailBatchAction): Promise<void> {
    const changed = await this.mail.batch([...this.selected()], action);
    this.clearSelection();
    this.notify.info(`${String(changed)} ${BULK_DONE[action]}`);
  }

  /**
   * Leave the mailing list of a message (one-click, by mail, or its web page).
   *
   * @param message - Newsletter.
   */
  protected async unsubscribe(message: MailDetail): Promise<void> {
    this.unsubscribing.set(true);
    try {
      const result = await this.mail.unsubscribe(message.id);
      if (result.method === 'link' && result.url !== null) {
        this.openUnsubscribePage(result.url);
        return;
      }
      this.notify.success(UNSUBSCRIBE_DONE[result.method], message.sender_email);
    } finally {
      this.unsubscribing.set(false);
    }
  }

  /**
   * Open a list's unsubscribe page in a new tab (its address shown when pop-ups are blocked).
   *
   * @param url - Unsubscribe page.
   */
  private openUnsubscribePage(url: string): void {
    const tab = window.open(url, '_blank');
    if (tab === null) {
      this.notify.warn('Pop-up blocked: open the unsubscribe page yourself', url);
      return;
    }
    tab.opener = null;
    this.notify.info(UNSUBSCRIBE_DONE.link, "Confirm on the list's page.");
  }

  /**
   * Debounce the search.
   *
   * @param value - Text.
   */
  protected search(value: string): void {
    this.query.set(value);
    if (this.searchTimer !== null) {
      clearTimeout(this.searchTimer);
    }
    this.searchTimer = setTimeout(() => {
      this.debouncedQuery.set(value);
    }, SEARCH_DEBOUNCE_MS);
  }

  /** Load one more page. */
  protected more(): void {
    this.limit.update((limit) => limit + PAGE_SIZE);
  }

  /**
   * Open an attachment: preview it in the page, or download it when it has no preview.
   *
   * @param mail - Message.
   * @param index - Attachment position.
   */
  protected openAttachment(mail: MailDetail, index: number): void {
    const filename = mail.attachments[index] ?? '';
    if (previewType(filename) === null) {
      triggerDownload(this.mail.attachmentUrl(mail.id, index), filename);
      return;
    }
    this.attachmentPreview.set({ messageId: mail.id, index, filename });
  }

  /**
   * Mark opened messages read, each once.
   *
   * @param unread - Unread messages of the open conversation.
   */
  private markRead(unread: readonly MailDetail[]): void {
    for (const mail of unread) {
      if (!this.markedRead.has(mail.id)) {
        this.markedRead.add(mail.id);
        void this.mail.setState(mail.id, { is_read: true });
      }
    }
  }

  /**
   * Open an attachment clicked in the conversation feed.
   *
   * @param clicked - Message and attachment position.
   */
  protected openThreadAttachment(clicked: ThreadAttachment): void {
    this.openAttachment(clicked.mail, clicked.index);
  }

  /**
   * Show every message of one sender.
   *
   * @param email - Address.
   */
  protected filterSender(email: string): void {
    this.mode.set('mail');
    this.view.set('all');
    this.senderFilter.set(email);
    this.closeMessage();
  }

  /**
   * Fetch new mail.
   *
   * @param quiet - Only report errors.
   */
  protected async syncNow(quiet = false): Promise<void> {
    if (this.syncing()) {
      return;
    }
    this.syncing.set(true);
    try {
      const results = await this.mail.syncNow(this.accountIds());
      const fetched = results.reduce((total, result) => total + result.fetched, 0);
      const failed = results.filter((result) => result.error !== null);
      if (failed.length > 0) {
        this.notify.error('Mail sync failed', failed.map((result) => result.error).join('\n'));
      } else if (!quiet || fetched > 0) {
        this.notify.success(fetched === 0 ? 'No new mail' : `${String(fetched)} new messages`);
      }
      if (fetched > 0 && this.settings.get('mail_auto_preview')) {
        this.watchPreviews();
      }
    } finally {
      this.syncing.set(false);
    }
  }

  /**
   * Whether a message shows its Mail Preview (on by default once generated).
   *
   * @param id - Message id.
   * @returns True when the AI preview replaces the subject.
   */
  protected showsPreview(id: string): boolean {
    return !this.previewHidden().has(id);
  }

  /**
   * Switch a message between its Mail Preview and its original subject.
   *
   * @param id - Message id.
   * @param event - Click (kept from opening the message).
   */
  protected togglePreview(id: string, event: Event): void {
    event.stopPropagation();
    this.previewHidden.update((hidden) => toggled(hidden, id));
  }

  /**
   * Queue Mail Previews and refresh until they are written.
   *
   * @param ids - Message ids.
   */
  protected async generatePreviews(ids: readonly string[]): Promise<void> {
    if (ids.length === 0) {
      this.notify.info('Every listed mail already has a Mail Preview');
      return;
    }
    this.previewing.update((current) => new Set([...current, ...ids]));
    await this.mail.queuePreviews(ids);
    this.watchPreviews();
  }

  /** Mail Preview of the listed received mail that has none yet. */
  protected previewList(): void {
    const ids = this.rows()
      .filter((row) => row.mailbox === 'inbox' && row.preview_title === null)
      .map((row) => row.id);
    void this.generatePreviews(ids);
  }

  /** Poll the Mail Preview queue, refreshing the mail as previews land. */
  private watchPreviews(): void {
    if (this.previewPoll !== null) {
      return;
    }
    const poll = async (): Promise<void> => {
      const pending = await this.mail.pendingPreviews();
      this.sync.invalidate('mail');
      if (pending === 0) {
        this.previewPoll = null;
        this.previewing.set(new Set());
        return;
      }
      this.previewPoll = setTimeout(() => void poll(), PREVIEW_POLL_MS);
    };
    this.previewPoll = setTimeout(() => void poll(), PREVIEW_POLL_MS);
  }

  /** AI briefing of the unread mail. */
  protected async digest(): Promise<void> {
    this.digesting.set(true);
    try {
      this.digestText.set(await this.mail.digest(this.accountIds()));
    } finally {
      this.digesting.set(false);
    }
  }

  /** Mark the whole view read. */
  protected async markAllRead(): Promise<void> {
    const marked = await this.mail.markAllRead(this.view(), this.accountIds());
    this.notify.info(`${String(marked)} marked read`);
  }

  /**
   * AI triage of the open message.
   *
   * @param message - Message.
   */
  protected async summarize(message: MailDetail): Promise<void> {
    this.summarizing.set(true);
    try {
      await this.mail.summarize(message.id);
    } finally {
      this.summarizing.set(false);
    }
  }

  /**
   * Toggle read or flagged; reports server sync errors.
   *
   * @param message - Message.
   * @param state - New state.
   */
  protected async setState(message: MailDetail, state: MailStateChange): Promise<void> {
    if (state.is_read === false) {
      this.markedRead.delete(message.id);
    }
    const error = await this.mail.setState(message.id, state);
    if (state.is_read === false) {
      this.backToList();
    }
    if (error !== null) {
      this.notify.warn('Changed here only', error);
    }
  }

  /**
   * Move the open message to the Trash and go back to the list.
   *
   * @param message - Message.
   */
  protected async deleteMessage(message: MailDetail): Promise<void> {
    await this.mail.deleteMessage(message.id);
    this.backToList();
    this.notify.info('Moved to Trash', message.subject || '(no subject)');
  }

  /**
   * Change how a sender is treated.
   *
   * @param email - Address.
   * @param flag - New flag.
   */
  protected async setFlag(email: string, flag: SenderFlag): Promise<void> {
    await this.mail.updateSender(email, { flag });
    const label = FLAG_META.find((meta) => meta.flag === flag)?.label ?? flag;
    this.notify.success(`${email} → ${label}`);
  }

  /**
   * Save the note kept about a sender (used by AI reply drafts).
   *
   * @param email - Address.
   * @param note - Note.
   */
  protected editNote(email: string, note: string): void {
    this.note.set(note);
    this.noteSave.schedule({ email, note });
  }

  /**
   * Open the sender in People (creates the contact when needed).
   *
   * @param email - Address.
   */
  protected async openContact(email: string): Promise<void> {
    const contactId = await this.mail.linkContact(email);
    await this.router.navigate(['/people', contactId]);
  }

  /**
   * Color of an account.
   *
   * @param accountId - Account id.
   * @returns `#rrggbb`, transparent when unknown.
   */
  protected colorOf(accountId: string): string {
    return this.accountColors().get(accountId) ?? 'transparent';
  }

  /** Escape: back to the list, or clear the selection (ignored while a dialog is open). */
  protected onEscape(): void {
    const dialogOpen = this.compose() !== null && !this.composeMinimized();
    if (dialogOpen) {
      return;
    }
    if (this.selectedId() !== null) {
      this.backToList();
    } else if (this.selecting()) {
      this.clearSelection();
    }
  }

  /**
   * Open a message: a new history entry, so browser Back returns to the list.
   *
   * @param id - Message id.
   */
  protected openMail(id: string): void {
    this.openedFromList = true;
    void this.router.navigate([], { queryParams: { open: id }, queryParamsHandling: 'merge' });
  }

  /** Back to the list: pop history when the mail came from the list, else drop `open`. */
  protected backToList(): void {
    if (this.openedFromList) {
      this.openedFromList = false;
      this.location.back();
      return;
    }
    this.closeMessage();
  }

  /**
   * Grid columns of the sender | handle | contact row (sender 2/3 until dragged).
   *
   * @param withContact - Whether the contact panel is shown.
   * @returns CSS grid-template-columns.
   */
  protected peopleColumns(withContact: boolean): string {
    if (!withContact) {
      return 'minmax(0, 1fr)';
    }
    const width = this.contactWidth();
    return width > 0
      ? `minmax(0, 1fr) auto ${String(width)}px`
      : 'minmax(0, 2fr) auto minmax(0, 1fr)';
  }

  /** Drop the `open` parameter without a history entry (view changes, deep links). */
  private closeMessage(): void {
    this.openedFromList = false;
    if (this.open() !== undefined) {
      void this.router.navigate([], {
        queryParams: { open: null },
        queryParamsHandling: 'merge',
        replaceUrl: true,
      });
    }
  }

  /**
   * Initials of a sender.
   *
   * @param name - Name or address.
   * @returns Up to two letters.
   */
  protected initials(name: string): string {
    return initialsOf(name);
  }

  /**
   * Avatar colors of a sender.
   *
   * @param name - Name or address.
   * @returns Background and text colors.
   */
  protected avatarColors(name: string): AvatarColors {
    return avatarColorsOf(name);
  }
}
