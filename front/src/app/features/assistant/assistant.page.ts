import {
  afterRenderEffect,
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  type ElementRef,
  inject,
  input,
  linkedSignal,
  resource,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { pageSidebar } from '../../core/layout/page-sidebar.service';
import { ViewportService } from '../../core/layout/viewport.service';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ConfirmationService, type MenuItem } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { MenuModule } from 'primeng/menu';
import { PopoverModule } from 'primeng/popover';
import { TextareaModule } from 'primeng/textarea';
import { TooltipModule } from 'primeng/tooltip';
import type {
  CalendarRecord,
  ChatAnswerStats,
  ChatAttachment,
  ChatCalendar,
  ChatRouting,
  ChatFile,
  ChatMessage,
  ChatToolDecision,
  ContextItem,
  ContextKind,
} from '@domain/contracts';
import { fileNameOf, isSharedFilePath } from '@domain/files';
import { formatAnswerStats, parsePresets, toChatCalendar } from '@domain/mappers';
import { ChatStream } from '../../core/chat/chat-stream';
import { ChatApi } from '../../core/chat/chat.api';
import { PeekService } from '../../core/files/peek.service';
import { NotifyService } from '../../core/notify/notify.service';
import { SettingsStore } from '../../core/settings/settings.store';
import { DataSync } from '../../core/state/data-sync.service';
import { FilePickerDialogComponent } from '../../shared/files/file-picker-dialog.component';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import { CalendarPickerComponent } from './calendar-picker.component';
import { PresetsDialogComponent } from './presets-dialog.component';
import { ContextPickerComponent } from './context-picker.component';
import {
  attachmentKey,
  attachmentLink,
  type AttachmentLink,
  CONTEXT_KINDS,
  kindIcon,
} from './context-kinds';
import { ToolApprovalComponent } from './tool-approval.component';
import { ToolTraceComponent } from './tool-trace.component';
import { ToolsMenuComponent } from './tools-menu.component';
import { ChatModelPickerComponent } from './chat-model-picker.component';
import { routingOf } from './chat-routing';
import { ToolChoices } from '../../core/chat/tool-choices';

const TITLE_LENGTH = 60;
/** Icon and tooltip of a message file, by where it came from. */
const FILE_ORIGIN: Readonly<Record<ChatFile['source'], { icon: string; label: string }>> = {
  manual: { icon: 'pi pi-paperclip', label: 'Attached' },
  retrieved: { icon: 'pi pi-search', label: 'Found by search (RAG)' },
  agent: { icon: 'pi pi-sparkles', label: 'Added to the context by the assistant' },
};
/** Distance from the bottom (px) under which new content keeps the view scrolled down. */
const STICK_THRESHOLD_PX = 80;

/** Assistant: chat sessions grounded on attached files, time entries and (optionally) RAG. */
@Component({
  selector: 'ac-assistant-page',
  imports: [
    FormsModule,
    ButtonModule,
    DialogModule,
    InputTextModule,
    PopoverModule,
    TextareaModule,
    TooltipModule,
    CalendarPickerComponent,
    ContextPickerComponent,
    MenuModule,
    RouterLink,
    FilePickerDialogComponent,
    MarkdownViewComponent,
    PresetsDialogComponent,
    ToolApprovalComponent,
    ToolTraceComponent,
    ToolsMenuComponent,
    ChatModelPickerComponent,
  ],
  providers: [ChatStream],
  templateUrl: './assistant.page.html',
  styleUrl: './assistant.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AssistantPage {
  private readonly chat = inject(ChatApi);
  private readonly settings = inject(SettingsStore);
  private readonly sync = inject(DataSync);
  private readonly notify = inject(NotifyService);
  private readonly confirm = inject(ConfirmationService);
  private readonly router = inject(Router);
  protected readonly peek = inject(PeekService);
  protected readonly stream = inject(ChatStream);
  private readonly toolChoices = inject(ToolChoices);

  /** Query parameter: session id (one route, so the page survives session switches). */
  readonly session = input<string | undefined>(undefined);
  /** Query parameter: files to attach (from the viewer or a selection). */
  readonly attach = input<string | string[] | undefined>(undefined);

  protected readonly draft = signal('');
  protected readonly files = signal<readonly string[]>([]);
  protected readonly calendars = signal<readonly ChatCalendar[]>([]);
  protected readonly attachments = signal<readonly ChatAttachment[]>([]);
  protected readonly fileOrigin = FILE_ORIGIN;
  protected readonly pickingContext = signal(false);
  protected readonly contextKind = signal<ContextKind>('task');
  /** Attach menu: files and time entries keep their pickers, the rest share one. */
  protected readonly attachItems: MenuItem[] = [
    {
      label: 'Files',
      icon: 'pi pi-file',
      command: (): void => {
        this.pickingFiles.set(true);
      },
    },
    {
      label: 'Time entries',
      icon: 'pi pi-clock',
      command: (): void => {
        this.pickingCalendars.set(true);
      },
    },
    { separator: true },
    ...CONTEXT_KINDS.map((meta) => ({
      label: meta.label,
      icon: meta.icon,
      command: (): void => {
        this.openContext(meta.kind);
      },
    })),
  ];
  protected readonly sending = signal(false);
  protected readonly pickingFiles = signal(false);
  protected readonly pickingCalendars = signal(false);
  protected readonly managingPresets = signal(false);
  protected readonly editing = signal<{ title: string; description: string } | null>(null);
  /** Phone and portrait tablet: the conversation list folds into the page bubble. */
  protected readonly conversations = pageSidebar(
    'Conversations',
    'pi pi-history',
    inject(ViewportService).stacked,
  );

  protected readonly sessions = resource({
    params: () => this.sync.version('chat')(),
    loader: () => this.chat.sessions(),
  });
  protected readonly id = computed(() => this.session());
  protected readonly messages = resource({
    params: () => {
      const id = this.id();
      return id === undefined ? undefined : { id, version: this.sync.version('chat')() };
    },
    loader: ({ params }) => this.chat.messages(params.id),
  });
  /**
   * Messages shown: kept while the conversation reloads (no flash, no jump to the top),
   * emptied when switching to another conversation.
   */
  protected readonly history = linkedSignal<
    { id: string | undefined; list: readonly ChatMessage[] | undefined },
    readonly ChatMessage[]
  >({
    source: () => ({
      id: this.id(),
      list: this.messages.hasValue() ? this.messages.value() : undefined,
    }),
    computation: (current, previous) =>
      current.list ??
      (previous !== undefined && previous.source.id === current.id ? previous.value : []),
  });
  /** Follow new content: true while the view sits at the bottom (reset when a chat opens). */
  private readonly stickToBottom = linkedSignal({
    source: this.id,
    computation: () => true,
  });
  private readonly messagesBox = viewChild<ElementRef<HTMLElement>>('messagesBox');
  /** The conversation ends on a question with no answer (lost to a restart or a failed save). */
  protected readonly unanswered = computed(() => {
    const last = this.history().at(-1);
    return (
      last?.role === 'user' &&
      !this.stream.running() &&
      !this.sending() &&
      !this.messages.isLoading()
    );
  });
  protected readonly canRetry = computed(() => {
    const last = this.history().at(-1);
    return (
      (last?.role === 'error' || last?.role === 'cancelled' || this.unanswered()) &&
      !this.stream.running()
    );
  });
  protected readonly current = computed(
    () => (this.sessions.value() ?? []).find((session) => session.id === this.id()) ?? null,
  );
  /** Provider and model of the conversation; picked before the first message of a new one. */
  protected readonly routing = linkedSignal<
    { id: string | undefined; routing: ChatRouting | null },
    ChatRouting | null
  >({
    source: () => ({ id: this.id(), routing: routingOf(this.current()) }),
    computation: (current, previous) =>
      current.id === undefined && previous?.source.id === undefined
        ? (previous?.value ?? null)
        : current.routing,
    equal: (a, b) => a?.provider === b?.provider && a?.model === b?.model,
  });
  protected readonly presets = computed(() => parsePresets(this.settings.values()['chat_presets']));

  /** Restore attachments, follow running generations, accept attachments from the URL. */
  constructor() {
    effect(() => {
      const id = this.id();
      untracked(() => {
        this.stream.stop();
        if (id !== undefined) {
          this.stream.follow(id, () => {
            this.sync.invalidate('chat');
          });
        }
      });
    });
    afterRenderEffect(() => {
      this.history();
      this.stream.partial();
      this.stream.tools();
      this.stream.pending();
      const box = this.messagesBox()?.nativeElement;
      if (box !== undefined && untracked(this.stickToBottom)) {
        box.scrollTop = box.scrollHeight;
      }
    });
    effect(() => {
      const messages = this.messages.value();
      untracked(() => {
        this.restoreAttachments(messages ?? []);
      });
    });
    effect(() => {
      const attach = this.attach();
      untracked(() => {
        const paths = (
          Array.isArray(attach) ? attach : attach === undefined ? [] : [attach]
        ).filter(isSharedFilePath);
        if (paths.length > 0) {
          this.files.update((current) => [...new Set([...current, ...paths])]);
        }
      });
    });
  }

  /**
   * Remember whether the user scrolled away from the bottom.
   *
   * @param event - Scroll event of the message list.
   */
  protected onScroll(event: Event): void {
    const box = event.target as HTMLElement;
    this.stickToBottom.set(
      box.scrollHeight - box.scrollTop - box.clientHeight < STICK_THRESHOLD_PX,
    );
  }

  /**
   * Open the attach picker on a kind.
   *
   * @param kind - Kind shown first.
   */
  protected openContext(kind: ContextKind): void {
    this.contextKind.set(kind);
    this.pickingContext.set(true);
  }

  /**
   * Attach picked items: post-its as files, the rest as attachments (no duplicates).
   *
   * @param items - Picked items.
   */
  protected addContext(items: readonly ContextItem[]): void {
    const notes = items.filter((item) => item.kind === 'note').map((item) => item.ref);
    this.files.update((files) => [...new Set([...files, ...notes])]);
    const known = new Set(this.attachments().map(attachmentKey));
    const added = items.flatMap((item): ChatAttachment[] =>
      item.kind === 'note' || known.has(attachmentKey(item))
        ? []
        : [{ kind: item.kind, ref: item.ref, title: item.title }],
    );
    this.attachments.update((current) => [...current, ...added]);
  }

  /**
   * Remove an attachment from the next message.
   *
   * @param item - Attachment.
   */
  protected removeAttachment(item: ChatAttachment): void {
    const key = attachmentKey(item);
    this.attachments.update((current) => current.filter((other) => attachmentKey(other) !== key));
  }

  /**
   * Icon of an attached kind.
   *
   * @param kind - Kind.
   * @returns PrimeIcons class.
   */
  protected iconOf(kind: ContextKind): string {
    return kindIcon(kind);
  }

  /**
   * Page of an attachment.
   *
   * @param item - Attachment.
   * @returns Route.
   */
  protected linkOf(item: ChatAttachment): AttachmentLink {
    return attachmentLink(item);
  }

  /**
   * File name of a path.
   *
   * @param path - Path.
   * @returns Name.
   */
  protected nameOf(path: string): string {
    return fileNameOf(path);
  }

  /**
   * Caption of an answer's speed and duration.
   *
   * @param stats - Stats.
   * @returns Label (`42.3 tok/s · 12.4 s`).
   */
  protected statsOf(stats: ChatAnswerStats): string {
    return formatAnswerStats(stats);
  }

  /**
   * Choose the provider and model of the conversation (kept for the first message of a new one).
   *
   * @param routing - Provider and model, `null` for the settings.
   */
  protected async setRouting(routing: ChatRouting | null): Promise<void> {
    this.routing.set(routing);
    const id = this.id();
    if (id !== undefined) {
      await this.chat.setRouting(id, routing);
    }
  }

  /** Send the draft (creates a session on first message). */
  protected async send(): Promise<void> {
    const content = this.draft().trim();
    if (content === '' || this.sending() || this.stream.running()) {
      return;
    }
    this.sending.set(true);
    try {
      const id = this.id() ?? (await this.newSession(content, this.routing()));
      await this.chat.send(id, {
        content,
        files: this.files(),
        calendars: this.calendars(),
        attachments: this.attachments(),
        ...this.toolChoices.request(),
      });
      this.draft.set('');
      this.sync.invalidate('chat');
      this.stream.follow(
        id,
        () => {
          this.sync.invalidate('chat');
        },
        true,
      );
    } finally {
      this.sending.set(false);
    }
  }

  /**
   * Send on Enter (Shift+Enter adds a line).
   *
   * @param event - Key event.
   */
  protected onKey(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      void this.send();
    }
  }

  /** Ask the last question again (after an error or a stop). */
  protected retry(): void {
    const id = this.id();
    if (this.unanswered() && id !== undefined) {
      void this.regenerate(id);
      return;
    }
    const last = [...this.history()].reverse().find((message) => message.role === 'user');
    if (last !== undefined) {
      this.draft.set(last.content);
      void this.send();
    }
  }

  /**
   * Answer the unanswered question again.
   *
   * @param id - Session id.
   */
  private async regenerate(id: string): Promise<void> {
    await this.chat.regenerate(id, this.toolChoices.request());
    this.stream.follow(
      id,
      () => {
        this.sync.invalidate('chat');
      },
      true,
    );
  }

  /**
   * Send the decisions on the pending tool calls.
   *
   * @param decision - Decision per call, and whether later calls run without asking.
   */
  protected async approve(decision: ChatToolDecision): Promise<void> {
    const id = this.id();
    if (id !== undefined) {
      await this.chat.approve(id, decision);
    }
  }

  /** Stop the generation. */
  protected async stop(): Promise<void> {
    const id = this.id();
    if (id !== undefined) {
      await this.chat.cancel(id);
    }
  }

  /**
   * Insert a preset into the composer.
   *
   * @param message - Preset text.
   */
  protected usePreset(message: string): void {
    this.draft.set(message);
  }

  /**
   * Add picked files.
   *
   * @param paths - Files.
   */
  protected addFiles(paths: readonly string[]): void {
    this.files.update((current) => [...new Set([...current, ...paths])]);
  }

  /**
   * Add picked time entries.
   *
   * @param records - Records.
   */
  protected addCalendars(records: readonly CalendarRecord[]): void {
    const key = (calendar: ChatCalendar): string =>
      `${calendar.date}|${calendar.title}|${calendar.project}`;
    const known = new Set(this.calendars().map(key));
    this.calendars.update((current) => [
      ...current,
      ...records.map(toChatCalendar).filter((calendar) => !known.has(key(calendar))),
    ]);
  }

  /**
   * Copy a message.
   *
   * @param message - Message.
   */
  protected async copy(message: ChatMessage): Promise<void> {
    await navigator.clipboard.writeText(message.content);
    this.notify.info('Copied.');
  }

  /** Save the session title/description. */
  protected async saveSession(): Promise<void> {
    const id = this.id();
    const draft = this.editing();
    if (id !== undefined && draft !== null && draft.title.trim() !== '') {
      await this.chat.edit(id, draft.title.trim(), draft.description);
      this.editing.set(null);
    }
  }

  /** Confirm and delete the session. */
  protected removeSession(): void {
    const id = this.id();
    if (id === undefined) {
      return;
    }
    this.confirm.confirm({
      header: 'Delete conversation',
      message: 'Delete this conversation and its messages?',
      acceptButtonProps: { label: 'Delete', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () =>
        void this.chat.delete(id).then(() => {
          this.newConversation();
        }),
    });
  }

  /** Start a fresh conversation. */
  protected newConversation(): void {
    this.conversations.close();
    this.files.set([]);
    this.calendars.set([]);
    this.draft.set('');
    void this.router.navigate(['/assistant'], { queryParams: { session: null, attach: null } });
  }

  /**
   * Open a session.
   *
   * @param id - Session id.
   */
  protected open(id: string): void {
    this.conversations.close();
    this.files.set([]);
    this.calendars.set([]);
    void this.router.navigate(['/assistant'], { queryParams: { session: id, attach: null } });
  }

  /**
   * Create a session titled after the first message and open it.
   *
   * @param content - First message.
   * @param routing - Provider and model picked before it, `null` for the settings.
   * @returns Session id.
   */
  private async newSession(content: string, routing: ChatRouting | null): Promise<string> {
    const title =
      content.length > TITLE_LENGTH ? `${content.slice(0, TITLE_LENGTH - 1)}…` : content;
    const id = await this.chat.create(title);
    if (routing !== null) {
      await this.chat.setRouting(id, routing);
    }
    await this.router.navigate(['/assistant'], { queryParams: { session: id, attach: null } });
    return id;
  }

  /**
   * Restore manual attachments of the last user message (like the Streamlit front).
   *
   * @param messages - Messages of the session.
   */
  private restoreAttachments(messages: readonly ChatMessage[]): void {
    const last = [...messages].reverse().find((message) => message.role === 'user');
    if (last === undefined) {
      return;
    }
    if (this.files().length === 0) {
      this.files.set(
        last.files.filter((file) => file.source === 'manual').map((file) => file.path),
      );
    }
    if (this.calendars().length === 0) {
      this.calendars.set(last.calendars);
    }
    if (this.attachments().length === 0) {
      this.attachments.set(last.attachments);
    }
  }
}
