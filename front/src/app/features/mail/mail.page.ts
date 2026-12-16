import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  type ElementRef,
  inject,
  input,
  resource,
  linkedSignal,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { Location, NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import type {
  ChatAttachment,
  MailBatchAction,
  MailDetail,
  MailDraft,
  MailFolder,
  MailRuleActivity,
  MailStateChange,
  MailSummary,
  MailSyncStep,
  MailUnsubscribeResult,
  MailView,
  SenderFlag,
} from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { ConfirmationService, type MenuItem } from 'primeng/api';
import { type Menu, MenuModule } from 'primeng/menu';
import { MultiSelectModule } from 'primeng/multiselect';
import { type Popover, PopoverModule } from 'primeng/popover';
import { ProgressBarModule } from 'primeng/progressbar';
import { SelectModule } from 'primeng/select';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TextareaModule } from 'primeng/textarea';
import { TooltipModule } from 'primeng/tooltip';
import { ChatDock } from '../../core/chat/chat-dock';
import { MailApi } from '../../core/mail/mail.api';
import { MailEvents } from '../../core/mail/mail-events';
import { NotifyService } from '../../core/notify/notify.service';
import { AutosaveController } from '../../core/state/autosave';
import { SettingsStore } from '../../core/settings/settings.store';
import { mailAttachment } from '../assistant/context-kinds';
import { pageAction, pageSidebar } from '../../core/layout/page-sidebar.service';
import { ViewportService } from '../../core/layout/viewport.service';
import { DataSync } from '../../core/state/data-sync.service';
import { latestValue } from '../../core/state/latest-value';
import { ContactAvatarComponent } from '../../shared/ui/contact-avatar.component';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import { persistedWidth } from '../../shared/ui/persisted-width';
import { ResizeHandleComponent } from '../../shared/ui/resize-handle.component';
import { SaveStatusComponent } from '../../shared/ui/save-status.component';
import { saveBlob } from '../../core/files/files.api';
import { type AttachmentRef, previewType } from './attachment-preview';
import { MailAttachmentPreviewComponent } from './attachment-preview-dialog.component';
import { MailComposeDialogComponent } from './compose-dialog.component';
import { MailDraftsComponent } from './drafts-panel.component';
import { MailDraftsStore } from './drafts.store';
import { MailAddressesComponent } from './mail-addresses.component';
import { MailFiltersPanelComponent } from './mail-filters-panel.component';
import { activeFilterCount, EMPTY_FILTERS, filterParams, type MailFilters } from './mail-filters';
import { MailSearchBarComponent } from './mail-search-bar.component';
import { mergeFilters, parseSearch } from './mail-search-query';
import {
  attachmentKey,
  MailThreadComponent,
  type ThreadAttachment,
  type ThreadJump,
} from './mail-thread.component';
import { laneColor, MIN_TREE_MESSAGES, messageLaneColors } from './thread-tree';
import { ThreadTreeComponent } from './thread-tree.component';
import { PreviewIconComponent } from './preview-icon.component';
import {
  type AvatarColors,
  avatarColorsOf,
  BLOCKED_VIEW,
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
import {
  asTreeFolder,
  commonFolders,
  type FolderRow,
  folderLabel,
  folderRows,
  folderSections,
  isWithin,
  moveTargets,
  type MoveTarget,
  SHARED_ACCOUNT,
  type SharedFolder,
  sharedFolders,
} from './folder-tree';
import {
  isPinned,
  type PinnedFolder,
  pinnedRows,
  readPins,
  removePins,
  renamePins,
  savePins,
  togglePin,
} from './pinned-folders';
import { LongPressTracker } from './long-press';
import { pruned, toggled, withRange } from './mail-selection';
import { MailOutboxComponent } from './outbox-panel.component';
import { MailOutboxStore } from './outbox.store';
import { activitySummary } from './rule-history.component';
import { MailRulesComponent } from './rules-panel.component';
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
/** Reader popovers the More menu opens over the action bar. */
interface ReaderPopovers {
  preview: Popover;
  summary: Popover;
  tree: Popover;
}
const SEARCH_DEBOUNCE_MS = 250;
/** Fallback reload of the stored mail while the live mail stream is down. */
const AUTO_REFRESH_MS = 60_000;
const NOTE_ROWS = 3;
const PREVIEW_POLL_MS = 4_000;
/** Poll of the sync step shown beside the refresh spinner. */
const SYNC_PROGRESS_POLL_MS = 700;
// v2: the default grew 30%; a new key drops the width remembered at the old default.
const SIDE_WIDTH_KEY = 'ac.mail.sideWidth.v2';
const DEFAULT_SIDE_WIDTH = 286;
const SIDE_MIN_WIDTH = 234;
const MAIN_MIN_WIDTH = 420;
const CONTACT_WIDTH_KEY = 'ac.mail.contactWidth';
const CONTACT_MIN_WIDTH = 200;
const SENDER_MIN_WIDTH = 280;
/** Avatar sizes (px), matching `.avatar` and `.avatar.large` in the stylesheet. */
const AVATAR_SIZE = 34;
const LARGE_AVATAR_SIZE = 42;
/** Indent of each folder level in the Folders panel (px). */
const FOLDER_INDENT = 14;
/** Drag payload type of mail rows (ids as JSON). */
const MAIL_DRAG_TYPE = 'application/x-ac-mail-ids';

/** What the compose dialog opens with. */
interface ComposeRequest {
  readonly replyTo: MailDetail | null;
  readonly forwardOf?: MailDetail | null;
  /** Reply to everyone instead of the sender only. */
  readonly replyAll?: boolean;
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
    MailSearchBarComponent,
    FormsModule,
    NgTemplateOutlet,
    RouterLink,
    ButtonModule,
    InputTextModule,
    SelectModule,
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
    ThreadTreeComponent,
    MailFiltersPanelComponent,
    MenuModule,
    MultiSelectModule,
    PopoverModule,
    ProgressBarModule,
    MailRulesComponent,
    PreviewIconComponent,
    SendersPanelComponent,
    MailOutboxComponent,
    MailTrashComponent,
  ],
  templateUrl: './mail.page.html',
  host: { '(document:keydown.escape)': 'onEscape()' },
  styleUrls: ['./mail.page.scss', './mail-handheld.page.scss'],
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
  private readonly mailEvents = inject(MailEvents);
  private readonly notify = inject(NotifyService);
  private readonly confirm = inject(ConfirmationService);
  protected readonly settings = inject(SettingsStore);
  private readonly router = inject(Router);
  private readonly chatDock = inject(ChatDock);
  private readonly location = inject(Location);
  private searchTimer: ReturnType<typeof setTimeout> | null = null;
  /** Messages already marked read by opening them (reloads do not mark them twice). */
  private readonly markedRead = new Set<string>();
  /** Message whose sender note is loaded (refetches keep the note being typed). */
  private noteOwner: string | null = null;

  /** Query parameter: message to open (links from People and Activity). */
  readonly open = input<string | undefined>(undefined);

  /** Mailbox views of the middle panel (Blocked sits in the bottom panel). */
  protected readonly views = VIEW_META.filter((meta) => meta !== BLOCKED_VIEW);
  protected readonly blockedView = BLOCKED_VIEW;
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

  protected readonly mode = signal<'mail' | 'senders' | 'drafts' | 'outbox' | 'trash' | 'rules'>(
    'mail',
  );
  protected readonly folderIndent = FOLDER_INDENT;
  protected readonly folderLabel = folderLabel;
  /** Folder categories folded in the Folders panel. */
  protected readonly collapsedFolders = signal<ReadonlySet<string>>(new Set());
  /** Mail being dragged onto a folder (empty when no drag). */
  private dragIds: readonly string[] = [];
  /** Folder row under the dragged mail. */
  protected readonly dropKey = signal<string | null>(null);
  /** Add-folder form of the Folders panel, null when closed. */
  protected readonly newFolder = signal<{
    readonly accountIds: readonly string[];
    readonly parent: string | null;
    readonly name: string;
  } | null>(null);
  /** Folders a new folder can go inside (those of the form's account). */
  protected readonly parentOptions = computed(() =>
    commonFolders(this.folderList(), this.newFolder()?.accountIds ?? []),
  );
  /** The open folder's title is being edited. */
  protected readonly renamingFolder = signal(false);
  /** New last level typed for the folder being renamed. */
  protected readonly renameText = signal('');
  /** Mail the Move menu acts on. */
  private readonly moveIds = signal<readonly string[]>([]);
  protected readonly view = signal<MailView>('priority');
  /** Shown accounts, empty for all (the sidebar picks one at a time). */
  protected readonly accountIds = signal<readonly string[]>([]);
  protected readonly query = signal('');
  /** Search filters (Filters panel next to the search). */
  protected readonly filters = signal<MailFilters>(EMPTY_FILTERS);
  protected readonly filterCount = computed(() => activeFilterCount(this.filters()));
  protected readonly emptyFilters = EMPTY_FILTERS;
  private readonly debouncedQuery = signal('');
  /** Search bar operators (`from:`, `is:unread`…) and free text, as sent to the backend. */
  private readonly parsedQuery = computed(() => parseSearch(this.debouncedQuery()));
  protected readonly senderFilter = signal<string | null>(null);
  /** Open server folder (replaces the view), null = a mailbox view. */
  protected readonly folder = signal<MailFolder | null>(null);
  /** Open merged folder (same name in several accounts), null when none. */
  protected readonly sharedFolder = signal<SharedFolder | null>(null);
  protected readonly limit = signal(PAGE_SIZE);
  private readonly viewport = inject(ViewportService);
  /** Phone and portrait tablet: the folders panel folds into the page bubble (Compose gets its own bubble). */
  protected readonly folderPanel = pageSidebar('Folders', 'pi pi-folder', this.viewport.stacked);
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
  protected readonly reloadingFolders = signal(false);
  /** Step of the running sync shown beside the spinner, null when unknown. */
  protected readonly syncStep = signal<string | null>(null);
  private syncPoll: ReturnType<typeof setInterval> | null = null;
  protected readonly summarizing = signal(false);
  /** Message last picked in the tree, reset when another mail opens. */
  protected readonly treeJump = linkedSignal<string | null, ThreadJump | null>({
    source: () => this.selectedId(),
    computation: () => null,
  });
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
  /** Attachments being fetched for a download ({@link attachmentKey}). */
  protected readonly downloadingAttachments = signal<ReadonlySet<string>>(new Set());
  protected readonly note = signal('');
  /** Sender panel expanded on phone/tablet; collapsed by default. */
  protected readonly senderPanelOpen = signal(false);
  /** Actions folded in the reader's "More" menu on phone/tablet. */
  protected readonly moreItems = signal<MenuItem[]>([]);
  private readonly actionBar = viewChild<ElementRef<HTMLElement>>('actionBar');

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
  protected readonly folders = resource({
    params: () =>
      this.hasAccounts()
        ? { accounts: this.accountIds(), version: this.sync.version('mail')() }
        : undefined,
    loader: ({ params }) => this.mail.folders(params.accounts),
  });
  /** Server folders of the shown accounts (empty until loaded or on error). */
  protected readonly folderList = latestValue(this.folders, []);
  /** Lines of the Folders panel: categories, then their subfolders. */
  protected readonly sharedTree = computed(() =>
    folderRows(sharedFolders(this.folderList()).map(asTreeFolder), this.collapsedFolders()),
  );
  /** Folders pinned on top of the sidebar (this device). */
  private readonly pins = signal<readonly PinnedFolder[]>(readPins());
  /** Lines of the Pinned panel: pinned folders the shown accounts have. */
  protected readonly pinnedRows = computed(() =>
    pinnedRows(this.pins(), this.folderList(), this.collapsedFolders()),
  );
  /** Open folder or merged folder as a pin target, null in a mailbox view. */
  protected readonly openPinTarget = computed<Pick<MailFolder, 'account_id' | 'name'> | null>(
    () => {
      const merged = this.sharedFolder();
      if (merged !== null) {
        return { account_id: SHARED_ACCOUNT, name: merged.name };
      }
      return this.folder();
    },
  );
  /** Merged folders by name. */
  private readonly sharedByName = computed(
    () => new Map(sharedFolders(this.folderList()).map((folder) => [folder.name, folder])),
  );
  /** Each account's folder tree, accounts in sidebar order. */
  protected readonly folderSections = computed(() =>
    folderSections(
      this.folderList(),
      this.accountList().map((account) => account.id),
    ).map((section) => ({
      accountId: section.accountId,
      rows: folderRows(section.folders, this.collapsedFolders()),
    })),
  );
  /** Full path of the open folder, null in a mailbox view. */
  protected readonly openFolderLabel = computed(() => {
    const open = this.folder();
    return open === null ? null : folderLabel(open);
  });
  /** Ticked rows, as a list. */
  protected readonly selectedIds = computed(() => [...this.selected()]);
  /** Move menu: the inbox and the folders shared by the accounts of the mail. */
  protected readonly moveItems = computed<MenuItem[]>(() => {
    const ids = this.moveIds();
    const targets = moveTargets(this.folderList(), this.accountsOf(ids));
    return targets.map((target) => ({
      label: target.label,
      icon: target.name === 'INBOX' ? 'pi pi-inbox' : 'pi pi-folder',
      command: () => void this.moveTo(ids, target),
    }));
  });
  /** Several accounts are shown: folders carry their account color. */
  protected readonly mixedFolders = computed(
    () => this.accountList().length > 1 && this.accountIds().length !== 1,
  );
  /** Text of an empty list. */
  protected readonly emptyHint = computed(() =>
    this.folder() === null
      ? `Nothing here. ${this.currentView().hint}.`
      : 'No mail in this folder (fetched with each sync).',
  );
  /** Accounts of the list: the open folder's account, else the shown accounts. */
  private readonly listAccounts = computed(() => {
    const open = this.folder();
    const merged = this.sharedFolder();
    if (merged !== null) {
      return merged.accountIds;
    }
    return open === null ? this.accountIds() : [open.account_id];
  });
  protected readonly list = resource({
    params: () =>
      this.hasAccounts()
        ? {
            view: this.view(),
            accountIds: this.listAccounts(),
            folder: this.sharedFolder()?.name ?? this.folder()?.name ?? null,
            search: this.parsedQuery().text,
            sender: this.senderFilter(),
            filters: filterParams(mergeFilters(this.filters(), this.parsedQuery().filters)),
            pinnedFirst: this.settings.get('mail_pinned_first'),
            limit: this.limit(),
            version: this.sync.version('mail')(),
          }
        : undefined,
    loader: ({ params }) => this.mail.messages(params),
  });
  /** A search or filter runs: typing still debounced, or its results loading (progress bar). */
  protected readonly searching = computed(
    () =>
      (this.query().trim() !== '' || this.filterCount() > 0) &&
      (this.query() !== this.debouncedQuery() || this.list.isLoading()),
  );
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
  /** Last loaded message, kept while a refresh reloads it. */
  private readonly loadedMessage = latestValue<MailDetail | null>(this.message, null);
  /** Open message: null when none, failed, or while another mail loads (no stale mail shown). */
  protected readonly openMessage = computed(() => {
    const loaded = this.loadedMessage();
    return loaded !== null && loaded.id === this.selectedId() ? loaded : null;
  });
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
  /** Conversation long enough for a tree. */
  protected readonly hasTree = computed(() => this.conversation().length >= MIN_TREE_MESSAGES);
  /** Tree lane color of each message of the conversation. */
  private readonly laneColors = computed(() => messageLaneColors(this.conversation()));
  /** Message highlighted in the tree: last picked, else the opened one. */
  protected readonly treeSelectedId = computed(
    () => this.treeJump()?.id ?? this.selectedId() ?? null,
  );
  /** Some message of the conversation is HTML (remote images may be blocked). */
  protected readonly hasHtml = computed(() =>
    this.conversation().some((mail) => mail.body_html !== null),
  );
  private readonly accountColors = computed(
    () => new Map(this.accountList().map((account) => [account.id, account.color])),
  );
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

  /** Phone and portrait tablet: Compose as a bubble next to the app bubble. */
  private offerCompose(): void {
    pageAction({
      label: 'Compose',
      icon: 'pi pi-pencil',
      run: () => {
        this.compose.set({ replyTo: null, to: null });
      },
      available: this.viewport.stacked,
    });
  }

  /** Fold the phone folders panel once a view, folder, account or message is picked. */
  private foldSideOnNavigation(): void {
    effect(() => {
      this.mode();
      this.view();
      this.folder();
      this.sharedFolder();
      this.accountIds();
      this.senderFilter();
      this.selectedId();
      untracked(() => {
        this.folderPanel.close();
      });
    });
  }

  /** Load the sender note, mark the conversation read, sync on open, refresh with background fetches. */
  constructor() {
    this.foldSideOnNavigation();
    this.offerCompose();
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
      if (
        this.hasAccounts() &&
        this.settings.get('mail_auto_fetch') &&
        !this.mailEvents.connected()
      ) {
        this.sync.invalidate('mail');
      }
    }, AUTO_REFRESH_MS);
    destroyRef.onDestroy(() => {
      clearInterval(timer);
      this.longPress.cancel();
      if (this.previewPoll !== null) {
        clearTimeout(this.previewPoll);
      }
      this.stopSyncProgress();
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
   * Open the reader's "More" menu with the actions the phone/tablet bar folds away.
   *
   * @param mail - Open message.
   * @param menu - Popup menu.
   * @param popovers - AI preview, summary and thread tree popovers, shown over the bar.
   * @param event - Click on the More button.
   */
  protected openMoreMenu(
    mail: MailDetail,
    menu: Menu,
    popovers: ReaderPopovers,
    event: Event,
  ): void {
    this.moreItems.set([
      ...this.moreReplyItems(mail),
      { separator: true },
      ...this.moreAiItems(mail, popovers),
      { separator: true },
      ...this.moreStateItems(mail),
      { separator: true },
      ...this.moreFileItems(mail),
    ]);
    menu.toggle(event);
  }

  /**
   * Build the More menu's reply actions (Reply, Reply all, Forward).
   *
   * @param mail - Open message.
   * @returns Menu items.
   */
  private moreReplyItems(mail: MailDetail): MenuItem[] {
    return [
      {
        label: 'Reply',
        icon: 'ac-icon ac-icon-reply',
        command: () => {
          this.compose.set({ replyTo: mail, to: null });
        },
      },
      {
        label: 'Reply all',
        icon: 'ac-icon ac-icon-reply-all',
        command: () => {
          this.compose.set({ replyTo: mail, replyAll: true, to: null });
        },
      },
      {
        label: 'Forward',
        icon: 'ac-icon ac-icon-forward',
        command: () => {
          this.compose.set({ replyTo: null, forwardOf: mail, to: null });
        },
      },
    ];
  }

  /**
   * Build the More menu's filing actions (Pin, Trash, Back).
   *
   * @param mail - Open message.
   * @returns Menu items.
   */
  private moreFileItems(mail: MailDetail): MenuItem[] {
    return [
      {
        label: mail.is_pinned ? 'Unpin' : 'Pin',
        icon: 'pi pi-thumbtack',
        command: () => {
          void this.setState(mail, { is_pinned: !mail.is_pinned });
        },
      },
      {
        label: 'Move to Trash',
        icon: 'pi pi-trash',
        command: () => {
          void this.deleteMessage(mail);
        },
      },
      {
        label: 'Back to the list',
        icon: 'pi pi-arrow-left',
        command: () => {
          this.backToList();
        },
      },
    ];
  }

  /**
   * Build the More menu's AI and conversation actions.
   *
   * @param mail - Open message.
   * @param popovers - Popovers to show over the action bar.
   * @returns Menu items.
   */
  private moreAiItems(mail: MailDetail, popovers: ReaderPopovers): MenuItem[] {
    const show = (popover: Popover): void => {
      popover.show(null, this.actionBar()?.nativeElement);
    };
    return [
      {
        label: 'Preview',
        icon: 'ac-icon ac-icon-preview',
        command: () => {
          show(popovers.preview);
        },
      },
      {
        label: 'Summarize',
        icon: 'pi pi-sparkles',
        command: () => {
          show(popovers.summary);
        },
      },
      {
        label: 'Chat about it',
        icon: 'pi pi-comments',
        command: () => {
          this.chatAbout(mail);
        },
      },
      {
        label: 'Thread tree',
        icon: 'pi pi-sitemap',
        disabled: !this.hasTree(),
        command: () => {
          show(popovers.tree);
        },
      },
    ];
  }

  /**
   * Build the More menu's state actions (Activity, flag, unread, unsubscribe).
   *
   * @param mail - Open message.
   * @returns Menu items.
   */
  private moreStateItems(mail: MailDetail): MenuItem[] {
    const activity = this.isActivity(mail);
    const update = (state: MailStateChange): void => {
      void this.setState(mail, state);
    };
    const items: MenuItem[] = [
      {
        label: activity ? 'Remove from Activity' : 'Add to Activity',
        icon: 'pi pi-bolt',
        command: () => {
          update({ is_activity: !activity });
        },
      },
      {
        label: mail.is_flagged ? 'Unflag' : 'Flag',
        icon: mail.is_flagged ? 'pi pi-flag-fill' : 'pi pi-flag',
        command: () => {
          update({ is_flagged: !mail.is_flagged });
        },
      },
      {
        label: 'Mark unread',
        icon: 'pi pi-eye-slash',
        command: () => {
          update({ is_read: false });
        },
      },
    ];
    if (mail.mailbox === 'inbox' && mail.category === 'newsletter') {
      items.push({
        label: 'Unsubscribe',
        icon: 'pi pi-ban',
        command: () => {
          this.confirmUnsubscribe(mail);
        },
      });
    }
    return items;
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
    this.folder.set(null);
    this.sharedFolder.set(null);
    this.limit.set(PAGE_SIZE);
    this.clearSelection();
    this.closeMessage();
  }

  /**
   * List the mail of a server folder.
   *
   * @param folder - Folder.
   */
  protected openFolder(folder: MailFolder): void {
    this.renamingFolder.set(false);
    this.mode.set('mail');
    this.folder.set(folder);
    this.sharedFolder.set(null);
    this.senderFilter.set(null);
    this.limit.set(PAGE_SIZE);
    this.clearSelection();
    this.closeMessage();
  }

  /**
   * Whether this folder's mail is listed.
   *
   * @param folder - Folder.
   * @returns True when open.
   */
  protected isOpenFolder(folder: MailFolder): boolean {
    const open = this.folder();
    return (
      this.mode() === 'mail' &&
      open !== null &&
      open.account_id === folder.account_id &&
      open.name === folder.name
    );
  }

  /**
   * Unread count of a view (sidebar badge).
   *
   * @param view - View.
   * @returns Count, undefined until loaded.
   */
  protected unreadOf(view: MailView): number | undefined {
    return this.unreadCounts()[view];
  }

  /**
   * One-line summary of what a rule did to a mail.
   *
   * @param activity - Rule activity.
   * @returns e.g. "move Archive · forward to a@b.org".
   */
  protected ruleSummary(activity: MailRuleActivity): string {
    return activitySummary(activity);
  }

  /**
   * Open the docked assistant on a new conversation with this mail attached.
   *
   * @param mail - Open mail.
   */
  protected chatAbout(mail: MailDetail): void {
    const attachment = mailAttachment(mail.id, mail.subject);
    this.chatDock.chatAbout({ files: [], attachments: attachment === null ? [] : [attachment] });
  }

  /**
   * Open the docked assistant on a new conversation with every selected mail attached.
   */
  protected chatAboutSelected(): void {
    const subjects = new Map(this.rows().map((row) => [row.id, row.subject]));
    const attachments = this.selectedIds()
      .map((id) => mailAttachment(id, subjects.get(id)))
      .filter((item): item is ChatAttachment => item !== null);
    if (attachments.length === 0) {
      return;
    }
    this.chatDock.chatAbout({ files: [], attachments });
    this.clearSelection();
  }

  /**
   * Undo what a rule did to the open mail.
   *
   * @param activity - Rule activity.
   */
  protected async undoRule(activity: MailRuleActivity): Promise<void> {
    const problems = await this.mail.undoRuleActivity(activity.id);
    if (problems.length > 0) {
      this.notify.warn('Partly undone', problems.join(' '));
    } else {
      this.notify.success('Undone');
    }
  }

  /** Re-list the server folders of the shown accounts. */
  protected async reloadFolders(): Promise<void> {
    if (this.reloadingFolders()) {
      return;
    }
    this.reloadingFolders.set(true);
    try {
      const results = await this.mail.reloadFolders(this.accountIds());
      const failed = results.filter((result) => result.error !== null);
      if (failed.length > 0) {
        this.notify.error('Folder reload failed', failed.map((result) => result.error).join('\n'));
      }
    } finally {
      this.reloadingFolders.set(false);
    }
  }

  /** Open the add-folder form (shown account, else the first one; inside the open folder). */
  protected startNewFolder(): void {
    const merged = this.sharedFolder();
    const open = this.folder();
    this.newFolder.set({
      accountIds: merged?.accountIds ?? this.defaultFolderAccounts(open),
      parent: merged?.name ?? open?.name ?? null,
      name: '',
    });
  }

  /**
   * Accounts a new folder goes to by default: the open folder's, else the shown one.
   *
   * @param open - Open single-account folder.
   * @returns Account ids (one).
   */
  private defaultFolderAccounts(open: MailFolder | null): string[] {
    if (open !== null) {
      return [open.account_id];
    }
    const first = this.accountIds()[0] ?? this.accountList()[0]?.id;
    return first === undefined ? [] : [first];
  }

  /** Create the folder of the form on the server (it shows in the panel after reload). */
  protected async createFolder(): Promise<void> {
    const draft = this.newFolder();
    if (draft === null || draft.name.trim() === '') {
      return;
    }
    const created: string[] = [];
    for (const accountId of draft.accountIds) {
      created.push(await this.mail.createFolder(accountId, draft.parent, draft.name.trim()));
    }
    this.newFolder.set(null);
    const where = created.length > 1 ? ` in ${String(created.length)} accounts` : '';
    this.notify.success(`Created ${created[0] ?? draft.name}${where}`);
  }

  /**
   * Edit the open folder's name in the list title.
   *
   * @param folder - Open folder.
   */
  protected startRename(folder: MailFolder): void {
    this.renameText.set(folder.path.at(-1) ?? folder.name);
    this.renamingFolder.set(true);
  }

  /**
   * Rename a folder on the server; the open folder follows its new name.
   *
   * @param folder - Folder.
   */
  protected async confirmRename(folder: MailFolder): Promise<void> {
    const leaf = this.renameText().trim();
    this.renamingFolder.set(false);
    if (leaf === '' || leaf === folder.path.at(-1)) {
      return;
    }
    const name = await this.mail.renameFolder(folder.account_id, folder.name, leaf);
    this.setPins(renamePins(this.pins(), folder.account_id, folder.name, name));
    const open = this.folder();
    if (open !== null && isWithin(open, folder)) {
      this.folder.set(
        open.name === folder.name
          ? { ...open, name, path: [...folder.path.slice(0, -1), leaf] }
          : null,
      );
    }
    this.notify.success(`Renamed to ${leaf}`);
  }

  /**
   * Ask, then delete a folder with its subfolders and mail on the server.
   *
   * @param folder - Folder.
   */
  protected confirmDeleteFolder(folder: MailFolder): void {
    this.confirm.confirm({
      header: 'Delete folder',
      message: `Delete "${folderLabel(folder)}", its subfolders and their mail (${String(folder.total)} here) on the server? This cannot be undone.`,
      acceptButtonProps: { label: 'Delete', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.deleteFolder(folder),
    });
  }

  /**
   * Delete a folder; leave it when its mail is listed.
   *
   * @param folder - Folder.
   */
  private async deleteFolder(folder: MailFolder): Promise<void> {
    await this.mail.deleteFolder(folder.account_id, folder.name);
    this.setPins(removePins(this.pins(), folder.account_id, folder.name));
    const open = this.folder();
    if (open !== null && isWithin(open, folder)) {
      this.openView(this.view());
    }
    this.notify.info(`Deleted ${folderLabel(folder)}`);
  }

  /**
   * Whether a folder is pinned on top of the sidebar.
   *
   * @param folder - Folder (account SHARED_ACCOUNT for a merged one).
   * @returns True when pinned.
   */
  protected isFolderPinned(folder: Pick<MailFolder, 'account_id' | 'name'>): boolean {
    return isPinned(this.pins(), folder);
  }

  /**
   * Pin a folder on top of the sidebar, or unpin it.
   *
   * @param folder - Folder (account SHARED_ACCOUNT for a merged one).
   */
  protected togglePinned(folder: Pick<MailFolder, 'account_id' | 'name'>): void {
    this.setPins(togglePin(this.pins(), folder));
  }

  /**
   * Show and remember the pinned folders.
   *
   * @param pins - Pins in pin order.
   */
  private setPins(pins: readonly PinnedFolder[]): void {
    this.pins.set(pins);
    savePins(pins);
  }

  /**
   * Fold or unfold a folder category.
   *
   * @param key - Category row key.
   */
  protected toggleFolderGroup(key: string): void {
    this.collapsedFolders.update((set) => toggled(set, key));
  }

  /**
   * Accounts of listed or open messages.
   *
   * @param ids - Message ids.
   * @returns Distinct account ids.
   */
  private accountsOf(ids: readonly string[]): string[] {
    const wanted = new Set(ids);
    const opened = this.openMessage();
    const known: MailSummary[] = opened === null ? this.rows() : [...this.rows(), opened];
    const accounts = known.filter((mail) => wanted.has(mail.id)).map((mail) => mail.account_id);
    return [...new Set(accounts)];
  }

  /**
   * Open the Move menu for some messages.
   *
   * @param ids - Message ids.
   * @param menu - Popup menu.
   * @param event - Click (positions the menu).
   */
  protected openMoveMenu(ids: readonly string[], menu: Menu, event: Event): void {
    this.moveIds.set(ids);
    menu.toggle(event);
  }

  /**
   * Move messages to a folder on the server, then leave the open message if it moved.
   *
   * @param ids - Message ids.
   * @param target - Folder.
   */
  protected async moveTo(ids: readonly string[], target: MoveTarget): Promise<void> {
    const moved = await this.mail.moveMessages(ids, target.name);
    this.clearSelection();
    const summary = `${String(moved)} of ${String(ids.length)} moved to ${target.label}`;
    if (moved < ids.length) {
      this.notify.warn(summary);
    } else {
      this.notify.info(`${String(moved)} moved to ${target.label}`);
    }
    const open = this.selectedId();
    if (open !== null && ids.includes(open)) {
      this.backToList();
    }
  }

  /**
   * Start dragging a row: the selection when the row is in it, else the row alone.
   *
   * @param row - Dragged message.
   * @param event - Drag start.
   */
  protected onRowDragStart(row: MailSummary, event: DragEvent): void {
    this.longPress.cancel();
    const selection = this.selected();
    this.dragIds = selection.has(row.id) ? [...selection] : [row.id];
    if (event.dataTransfer) {
      event.dataTransfer.setData(MAIL_DRAG_TYPE, JSON.stringify(this.dragIds));
      event.dataTransfer.effectAllowed = 'move';
    }
  }

  /** Drag over (dropped or cancelled). */
  protected onRowDragEnd(): void {
    this.dragIds = [];
    this.dropKey.set(null);
  }

  /**
   * Accept dragged mail over a folder of its account.
   *
   * @param folder - Folder under the pointer.
   * @param key - Folder row key.
   * @param event - Drag over (default prevented to allow the drop).
   */
  protected onFolderDragOver(folder: MailFolder, key: string, event: DragEvent): void {
    const accounts = this.accountsOf(this.dragIds);
    if (accounts.length !== 1 || accounts[0] !== folder.account_id) {
      return;
    }
    event.preventDefault();
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = 'move';
    }
    this.dropKey.set(key);
  }

  /**
   * Clear the drop highlight when the pointer leaves a folder.
   *
   * @param key - Folder row key.
   */
  protected onFolderDragLeave(key: string): void {
    if (this.dropKey() === key) {
      this.dropKey.set(null);
    }
  }

  /**
   * Move the dragged mail into the folder row it was dropped on (merged: each mail's own).
   *
   * @param row - Folder row.
   * @param event - Drop.
   */
  protected onRowDrop(row: FolderRow, event: DragEvent): void {
    event.preventDefault();
    const ids = this.dragIds;
    this.onRowDragEnd();
    if (ids.length > 0 && row.folder !== null) {
      void this.moveTo(ids, { name: row.folder.name, label: folderLabel(row.folder) });
    }
  }

  /**
   * Accept dragged mail over a folder row: its account's mail, or for a merged folder,
   * mail of accounts that all have it.
   *
   * @param row - Folder row.
   * @param shared - Row of the merged section.
   * @param event - Drag over.
   */
  protected onRowDragOver(row: FolderRow, shared: boolean, event: DragEvent): void {
    if (row.folder === null) {
      return;
    }
    if (!shared) {
      this.onFolderDragOver(row.folder, row.key, event);
      return;
    }
    const owners = new Set(this.sharedByName().get(row.folder.name)?.accountIds ?? []);
    const accounts = this.accountsOf(this.dragIds);
    if (accounts.length === 0 || !accounts.every((accountId) => owners.has(accountId))) {
      return;
    }
    event.preventDefault();
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = 'move';
    }
    this.dropKey.set(row.key);
  }

  /**
   * Whether a folder row's mail is listed.
   *
   * @param row - Folder row.
   * @param shared - Row of the merged section.
   * @returns True when open.
   */
  protected isRowOpen(row: FolderRow, shared: boolean): boolean {
    if (row.folder === null || this.mode() !== 'mail') {
      return false;
    }
    return shared ? this.sharedFolder()?.name === row.folder.name : this.isOpenFolder(row.folder);
  }

  /**
   * Open a folder row: one account's folder, or the merged folder of every account.
   *
   * @param row - Folder row.
   * @param shared - Row of the merged section.
   */
  protected openRow(row: FolderRow, shared: boolean): void {
    if (row.folder === null) {
      return;
    }
    const merged = shared ? this.sharedByName().get(row.folder.name) : undefined;
    if (merged === undefined) {
      this.openFolder(row.folder);
      return;
    }
    this.openFolder(row.folder);
    this.folder.set(null);
    this.sharedFolder.set(merged);
  }

  /**
   * Tooltip of a folder row.
   *
   * @param row - Folder row.
   * @param shared - Row of the merged section.
   * @returns Path and mail count (and accounts for merged folders).
   */
  protected rowTooltip(row: FolderRow, shared: boolean): string {
    if (row.folder === null) {
      return row.label;
    }
    const base = `${folderLabel(row.folder)} · ${String(row.folder.total)} mails`;
    const accounts = this.sharedByName().get(row.folder.name)?.accountIds.length ?? 0;
    return shared ? `${base} in ${String(accounts)} accounts` : base;
  }

  /**
   * Address of an account.
   *
   * @param accountId - Account id.
   * @returns Email, empty when unknown.
   */
  protected accountEmail(accountId: string): string {
    return this.accountList().find((account) => account.id === accountId)?.email ?? '';
  }

  /**
   * Whether the list shows only this account.
   *
   * @param accountId - Account id.
   * @returns True when it is the one account filtered on.
   */
  protected isOnlyAccount(accountId: string): boolean {
    const ids = this.accountIds();
    return ids.length === 1 && ids[0] === accountId;
  }

  /**
   * Show only one account's mail; clicking the shown account again shows all of them.
   *
   * @param accountId - Account id.
   */
  protected toggleAccount(accountId: string): void {
    this.accountIds.set(this.isOnlyAccount(accountId) ? [] : [accountId]);
    if (this.folder()?.account_id !== accountId) {
      this.folder.set(null);
      this.sharedFolder.set(null);
      this.sharedFolder.set(null);
    }
    this.limit.set(PAGE_SIZE);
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
   * Ask before leaving the mailing list of a message.
   *
   * @param message - Newsletter.
   */
  protected confirmUnsubscribe(message: MailDetail): void {
    this.confirm.confirm({
      header: 'Unsubscribe',
      message: `Unsubscribe from ${message.sender_name || message.sender_email}'s mailing list?`,
      acceptButtonProps: { label: 'Unsubscribe' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.unsubscribe(message),
    });
  }

  /**
   * Leave the mailing list of a message (one-click, by mail, or its web page).
   *
   * @param message - Newsletter.
   */
  private async unsubscribe(message: MailDetail): Promise<void> {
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
      void this.downloadAttachment(mail.id, index, filename);
      return;
    }
    this.attachmentPreview.set({ messageId: mail.id, index, filename });
  }

  /**
   * Fetch an attachment then save it, flagged as downloading meanwhile (chip spinner).
   *
   * @param messageId - Message id.
   * @param index - Attachment position.
   * @param filename - Saved file name.
   */
  private async downloadAttachment(
    messageId: string,
    index: number,
    filename: string,
  ): Promise<void> {
    const key = attachmentKey(messageId, index);
    if (this.downloadingAttachments().has(key)) {
      return;
    }
    this.downloadingAttachments.update((keys) => new Set(keys).add(key));
    try {
      saveBlob(await this.mail.attachment(messageId, index), filename);
    } catch {
      this.notify.error('Download failed', filename);
    } finally {
      this.downloadingAttachments.update((keys) => {
        const next = new Set(keys);
        next.delete(key);
        return next;
      });
    }
  }

  /**
   * Mark opened messages read, each once.
   *
   * @param unread - Unread messages of the open conversation.
   */
  private markRead(unread: readonly MailDetail[]): void {
    const ids = unread.map((mail) => mail.id).filter((id) => !this.markedRead.has(id));
    if (ids.length === 0) {
      return;
    }
    for (const id of ids) {
      this.markedRead.add(id);
    }
    void this.mail.batch(ids, 'read');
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
    this.folder.set(null);
    this.sharedFolder.set(null);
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
    this.startSyncProgress();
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
      this.stopSyncProgress();
      this.syncing.set(false);
    }
  }

  /** Poll the step of the running sync for the label beside the spinner. */
  private startSyncProgress(): void {
    this.stopSyncProgress();
    const poll = async (): Promise<void> => {
      try {
        const steps = await this.mail.syncProgress();
        if (this.syncPoll !== null) {
          const [first] = steps;
          this.syncStep.set(first === undefined ? null : this.syncStepLabel(first));
        }
      } catch {
        // Progress is cosmetic: a failed poll keeps the last step shown.
      }
    };
    this.syncPoll = setInterval(() => void poll(), SYNC_PROGRESS_POLL_MS);
    void poll();
  }

  /** Stop polling the sync step and clear its label. */
  private stopSyncProgress(): void {
    if (this.syncPoll !== null) {
      clearInterval(this.syncPoll);
      this.syncPoll = null;
    }
    this.syncStep.set(null);
  }

  /**
   * Label of a sync step, prefixed by its account when several are synced.
   *
   * @param step - Step reported by the backend.
   * @returns Text shown beside the spinner.
   */
  private syncStepLabel(step: MailSyncStep): string {
    const accounts = this.accountList();
    if (accounts.length < 2) {
      return `${step.step}…`;
    }
    const account = accounts.find((item) => item.id === step.account_id);
    return `${account?.label ?? 'Mail'}: ${step.step}…`;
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

  /**
   * Jump to a message picked in the tree.
   *
   * @param id - Message id.
   */
  protected jumpTo(id: string): void {
    const color = this.laneColors().get(id) ?? laneColor(0);
    this.treeJump.set({ id, color });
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
