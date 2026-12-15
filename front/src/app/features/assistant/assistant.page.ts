import { NgTemplateOutlet } from '@angular/common';
import {
  afterRenderEffect,
  booleanAttribute,
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  type ElementRef,
  inject,
  input,
  linkedSignal,
  model,
  output,
  resource,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { pageSidebar } from '../../core/layout/page-sidebar.service';
import { ViewportService } from '../../core/layout/viewport.service';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { PopoverModule } from 'primeng/popover';
import { TextareaModule } from 'primeng/textarea';
import { TooltipModule } from 'primeng/tooltip';
import type {
  ChatAnswerStats,
  ChatAnswerTokens,
  ChatAttachment,
  ChatCalendar,
  ChatRouting,
  ChatFile,
  ChatMessage,
  ChatPreset,
  ChatSession,
  ChatToolDecision,
  ContextItem,
  ContextKind,
  ThinkingEffort,
} from '@domain/contracts';
import { fileNameOf, isSharedFilePath } from '@domain/files';
import { formatAnswerStats, parsePresets } from '@domain/mappers';
import { type ChatAboutRequest, ChatDock, optionalRequest } from '../../core/chat/chat-dock';
import { ChatStream } from '../../core/chat/chat-stream';
import { ChatApi } from '../../core/chat/chat.api';
import { PeekService } from '../../core/files/peek.service';
import { NotifyService } from '../../core/notify/notify.service';
import { SettingsStore } from '../../core/settings/settings.store';
import { DataSync } from '../../core/state/data-sync.service';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import { PresetsDialogComponent } from './presets-dialog.component';
import { type PresetOverride, presetOverrides } from './preset-overrides';
import { ContextPickerComponent } from './context-picker.component';
import {
  attachmentKey,
  attachmentLink,
  attachmentRecap,
  mailAttachment,
  recapLabel,
  type KindCount,
  type AttachmentLink,
  kindIcon,
} from './context-kinds';
import { ToolApprovalComponent } from './tool-approval.component';
import { ToolTraceComponent } from './tool-trace.component';
import { ToolsMenuComponent } from './tools-menu.component';
import { PlanViewComponent } from './plan-view.component';
import { ThinkingBoxComponent } from './thinking-box.component';
import { ChatModelPickerComponent, EFFORT_OPTIONS } from './chat-model-picker.component';
import { routingOf } from './chat-routing';
import { groupSessions } from './session-groups';
import { contextGauge } from './context-gauge';
import { chatTokensSummary, formatAnswerTokens } from './answer-tokens';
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
/** Setting holding the thinking effort picked in the composer. */
const EFFORT_SETTING = 'chat_thinking_effort';

/**
 * Read a stored thinking effort.
 *
 * @param value - Setting value.
 * @returns Effort, `default` when unknown.
 */
function toEffort(value: unknown): ThinkingEffort {
  return EFFORT_OPTIONS.some((option) => option.value === value)
    ? (value as ThinkingEffort)
    : 'default';
}

/** Message sent by the Continue button after an answer stopped early (budget, repeated calls). */
const CONTINUE_MESSAGE = 'Continue where you stopped.';
/** Query parameters that attach items, dropped once the conversation changes. */
const CLEARED_LINK_PARAMS = { attach: null, mail: null, subject: null } as const;

/** Assistant: chat sessions grounded on attached files, time entries and (optionally) RAG. */
@Component({
  selector: 'ac-assistant-page',
  imports: [
    FormsModule,
    NgTemplateOutlet,
    ButtonModule,
    DialogModule,
    InputTextModule,
    PopoverModule,
    TextareaModule,
    TooltipModule,
    ContextPickerComponent,
    RouterLink,
    MarkdownViewComponent,
    PresetsDialogComponent,
    ToolApprovalComponent,
    ToolTraceComponent,
    ToolsMenuComponent,
    ChatModelPickerComponent,
    PlanViewComponent,
    ThinkingBoxComponent,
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
  protected readonly chatDock = inject(ChatDock);
  protected readonly peek = inject(PeekService);
  protected readonly stream = inject(ChatStream);
  protected readonly toolChoices = inject(ToolChoices);

  /** Query parameter: session id (one route, so the page survives session switches). */
  readonly session = input<string | undefined>(undefined);
  /** Query parameter: files to attach (from the viewer or a selection). */
  readonly attach = input<string | string[] | undefined>(undefined);
  /** Query parameter: mail id to attach (from Mail's "Chat about it"). */
  readonly mail = input<string | undefined>(undefined);
  /** Query parameter: subject of `mail`, shown on its chip. */
  readonly subject = input<string | undefined>(undefined);
  /** Shown in the floating dock: no conversation list, session changes go to `sessionChange`. */
  readonly embedded = input(false, { transform: booleanAttribute });
  /** Dock: start a new conversation with these items (a new object each time). */
  readonly request = input<ChatAboutRequest | null, ChatAboutRequest | null | undefined>(null, {
    transform: optionalRequest,
  });
  /** Dock: conversation list shown (retractable, the page always shows it). */
  readonly listOpen = model(false);
  /** Dock: the conversation opened or created (the dock feeds it back as `session`). */
  readonly sessionChange = output<string | undefined>();

  protected readonly draft = signal('');
  protected readonly files = signal<readonly string[]>([]);
  protected readonly calendars = signal<readonly ChatCalendar[]>([]);
  protected readonly attachments = signal<readonly ChatAttachment[]>([]);
  /** Counts by kind of what the composer attaches. */
  protected readonly composerRecap = computed(() =>
    attachmentRecap(this.attachments(), this.files().length, this.calendars().length),
  );
  protected readonly fileOrigin = FILE_ORIGIN;
  protected readonly pickingContext = signal(false);
  protected readonly sending = signal(false);
  protected readonly managingPresets = signal(false);
  protected readonly editing = signal<{ title: string; description: string } | null>(null);
  /** Phone and portrait tablet: the conversation list folds into the page bubble. */
  private readonly stacked = inject(ViewportService).stacked;
  /** Phone or tablet: token details open in a popup instead of hover tooltips. */
  protected readonly handheld = inject(ViewportService).handheld;
  protected readonly conversations = pageSidebar(
    'Conversations',
    'pi pi-history',
    computed(() => !this.embedded() && this.stacked()),
  );

  protected readonly sessions = resource({
    params: () => this.sync.version('chat')(),
    loader: () => this.chat.sessions(),
  });
  /** Conversations split into pinned (on top) and the others. */
  protected readonly sessionGroups = computed(() => groupSessions(this.sessions.value() ?? []));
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
  /** How full the model's context is for the next message (refreshed after each answer). */
  private readonly contextSize = resource({
    params: () => ({
      id: this.id(),
      tools: this.toolChoices.picked(),
      version: this.sync.version('chat')(),
    }),
    loader: ({ params }) => this.chat.contextSize(params.id, params.tools),
  });
  protected readonly gauge = computed(() =>
    this.contextSize.hasValue() ? contextGauge(this.contextSize.value(), this.draft()) : null,
  );
  /** Tokens all answers of the conversation used. */
  protected readonly chatTokens = computed(() => chatTokensSummary(this.history()));
  /** Plan mode: the assistant proposes a plan, reviewed before it acts (kept until switched off). */
  protected readonly planMode = signal(false);
  /** Thinking effort of the next messages (saved as the Assistant setting). */
  protected readonly effort = linkedSignal<ThinkingEffort>(() =>
    toEffort(this.settings.values()[EFFORT_SETTING]),
  );
  /** User message being edited: sending it branches the conversation before it. */
  protected readonly editingMessage = signal<ChatMessage | null>(null);
  /** The last answer stopped early (budget, repeated calls): offer to continue. */
  protected readonly canContinue = computed(() => {
    const last = this.history().at(-1);
    return last?.role === 'assistant' && last.roundsExhausted && !this.stream.running();
  });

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
    this.acceptUrlAttachments();
  }

  /** Attach files and mails passed in the URL (viewer, selections) or by the dock. */
  private acceptUrlAttachments(): void {
    effect(() => {
      const request = this.request();
      untracked(() => {
        if (request !== null) {
          this.startWith(request);
        }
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
    effect(() => {
      const attachment = mailAttachment(this.mail(), this.subject());
      untracked(() => {
        if (attachment !== null) {
          this.addAttachment(attachment);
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
   * Attach picked items: post-its and files as files, the rest as attachments (no duplicates).
   *
   * @param items - Picked items.
   */
  protected addContext(items: readonly ContextItem[]): void {
    const paths = items
      .filter((item) => item.kind === 'note' || item.kind === 'file')
      .map((item) => item.ref);
    this.files.update((files) => [...new Set([...files, ...paths])]);
    for (const item of items) {
      if (item.kind !== 'note' && item.kind !== 'file') {
        this.addAttachment({ kind: item.kind, ref: item.ref, title: item.title });
      }
    }
  }

  /**
   * Reset the composer to a new conversation's attachments.
   *
   * @param request - Files and attachments.
   */
  private startWith(request: ChatAboutRequest): void {
    this.files.set([...new Set(request.files)]);
    this.attachments.set([]);
    this.calendars.set([]);
    this.draft.set('');
    request.attachments.forEach((attachment) => {
      this.addAttachment(attachment);
    });
  }

  /**
   * Attach an item to the next message, unless already attached.
   *
   * @param attachment - Attachment.
   */
  private addAttachment(attachment: ChatAttachment): void {
    const key = attachmentKey(attachment);
    this.attachments.update((current) =>
      current.some((other) => attachmentKey(other) === key) ? current : [...current, attachment],
    );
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
   * Counts by kind of what a message attached.
   *
   * @param message - Message.
   * @returns Recap, kinds with at least one item.
   */
  protected recapOf(message: ChatMessage): KindCount[] {
    return attachmentRecap(message.attachments, message.files.length, message.calendars.length);
  }

  /**
   * Accessible summary of a recap.
   *
   * @param recap - Counts by kind.
   * @returns E.g. `2 Mail, 3 Files`.
   */
  protected recapText(recap: readonly KindCount[]): string {
    return recapLabel(recap);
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
   * Caption of an answer's token use.
   *
   * @param tokens - Token use.
   * @returns Label (`12.4k tokens (10k in · 2.4k out: 1.2k thinking, 300 actions, 900 text)`).
   */
  protected tokensOf(tokens: ChatAnswerTokens): string {
    return formatAnswerTokens(tokens);
  }

  /**
   * Pin a conversation on top of the list, or unpin it.
   *
   * @param item - Conversation.
   */
  protected async togglePinned(item: ChatSession): Promise<void> {
    await this.chat.setPinned(item.id, item.pinned !== true);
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
      const id = await this.targetSession(content);
      await this.chat.send(id, {
        content,
        files: this.files(),
        calendars: this.calendars(),
        attachments: this.attachments(),
        ...this.toolChoices.request(),
        plan: this.planMode(),
        effort: this.effort(),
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
   * Session the next message goes to: a branch when editing, the open one, or a new one.
   *
   * @param content - Message text (titles a new session).
   * @returns Session id.
   */
  private async targetSession(content: string): Promise<string> {
    const edited = this.editingMessage();
    const current = this.id();
    if (edited === null || current === undefined) {
      return current ?? (await this.newSession(content, this.routing()));
    }
    const branch = await this.chat.fork(current, edited.id);
    this.editingMessage.set(null);
    await this.goTo(branch);
    return branch;
  }

  /**
   * Edit a past message: its text and attachments go back to the composer.
   *
   * @param message - User message.
   */
  protected editMessage(message: ChatMessage): void {
    this.editingMessage.set(message);
    this.draft.set(message.content);
    this.files.set(
      message.files.filter((file) => file.source === 'manual').map((file) => file.path),
    );
    this.calendars.set(message.calendars);
    this.attachments.set(message.attachments);
  }

  /**
   * Use a thinking effort for the next messages and keep it for later conversations.
   *
   * @param level - Effort.
   */
  protected setEffort(level: ThinkingEffort): void {
    this.effort.set(level);
    void this.settings.set(EFFORT_SETTING, level);
  }

  /** Stop editing a past message. */
  protected cancelEdit(): void {
    this.editingMessage.set(null);
    this.draft.set('');
  }

  /** Ask the assistant to go on after its answer stopped early. */
  protected continueAnswer(): void {
    this.draft.set(CONTINUE_MESSAGE);
    void this.send();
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
    await this.chat.regenerate(id, {
      ...this.toolChoices.request(),
      plan: this.planMode(),
      effort: this.effort(),
    });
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
   * Put a preset's text in the composer and apply the AI settings it overrides.
   *
   * @param preset - Preset.
   */
  protected async usePreset(preset: ChatPreset): Promise<void> {
    this.draft.set(preset.message);
    if (preset.effort !== null) {
      this.effort.set(preset.effort);
    }
    if (preset.plan !== null) {
      this.planMode.set(preset.plan);
    }
    if (preset.routing !== null) {
      await this.setRouting(preset.routing);
    }
  }

  /**
   * Icons of the AI settings a preset applies.
   *
   * @param preset - Preset.
   * @returns Icon and label per override.
   */
  protected overridesOf(preset: ChatPreset): readonly PresetOverride[] {
    return presetOverrides(preset, this.settings.values());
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
    this.editingMessage.set(null);
    this.files.set([]);
    this.calendars.set([]);
    this.draft.set('');
    void this.goTo(undefined);
  }

  /**
   * Open a session.
   *
   * @param id - Session id.
   */
  protected open(id: string): void {
    this.conversations.close();
    this.editingMessage.set(null);
    if (this.embedded() && this.stacked()) {
      this.listOpen.set(false);
    }
    this.files.set([]);
    this.calendars.set([]);
    void this.goTo(id);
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
    await this.goTo(id);
    return id;
  }

  /**
   * Show a conversation: in the URL on the page, through `sessionChange` in the dock.
   *
   * @param id - Session id, `undefined` for a new conversation.
   */
  private async goTo(id: string | undefined): Promise<void> {
    if (this.embedded()) {
      this.sessionChange.emit(id);
      return;
    }
    await this.router.navigate(['/assistant'], {
      queryParams: { session: id ?? null, ...CLEARED_LINK_PARAMS },
    });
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
