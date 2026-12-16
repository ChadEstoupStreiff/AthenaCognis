import {
  afterRenderEffect,
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  type ElementRef,
  inject,
  input,
  resource,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { ChatDock } from '../../core/chat/chat-dock';
import { ConfirmationService, type MenuItem } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { IconFieldModule } from 'primeng/iconfield';
import { InputIconModule } from 'primeng/inputicon';
import { InputTextModule } from 'primeng/inputtext';
import { MenuModule } from 'primeng/menu';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TooltipModule } from 'primeng/tooltip';
import {
  buildSharedPath,
  extensionOf,
  fileNameOf,
  isSharedFilePath,
  parseSharedPath,
  splitExtension,
} from '@domain/files';
import { formatFileTime, formatLocalDate, parseLocalDate } from '@domain/time';
import { ACTIVITY_PROJECT, type ContextItem } from '@domain/contracts';
import { ActivityApi } from '../../core/activity/activity.api';
import { FileDetailsApi } from '../../core/files/file-details.api';
import { FilesApi } from '../../core/files/files.api';
import { NoteHistoryApi } from '../../core/files/note-history.api';
import { Logger } from '../../core/logging/logger.service';
import { ProjectsApi } from '../../core/projects/projects.api';
import { NotifyService } from '../../core/notify/notify.service';
import { AutosaveController } from '../../core/state/autosave';
import { DataSync } from '../../core/state/data-sync.service';
import { SettingsStore } from '../../core/settings/settings.store';
import { pageSidebar } from '../../core/layout/page-sidebar.service';
import { ViewportService } from '../../core/layout/viewport.service';
import { FilePickerDialogComponent } from '../../shared/files/file-picker-dialog.component';
import { viewerCommands } from '../../shared/files/file-row';
import {
  extractHeadings,
  type Heading,
  textStats,
  toggleTask,
} from '../../shared/text/markdown-structure';
import { AiAssistComponent } from '../../shared/ui/ai-assist.component';
import { ContextPickerComponent } from '../assistant/context-picker.component';
import {
  type FileUploader,
  MarkdownEditorComponent,
  type SlashCommand,
} from '../../shared/ui/markdown-editor.component';
import { MarkdownToolbarComponent } from '../../shared/ui/markdown-toolbar.component';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import { persistedWidth } from '../../shared/ui/persisted-width';
import { ResizeHandleComponent } from '../../shared/ui/resize-handle.component';
import { SaveStatusComponent } from '../../shared/ui/save-status.component';
import { AGENDA_SOURCE, agendaMarkdown } from './note-agenda';
import { NoteCompletions } from './note-completions';
import { type ExportFormat, NoteExport } from './note-export';
import { NoteHistoryDialogComponent } from './note-history-dialog.component';
import { NoteFeed } from './note-feed';
import { filterPinnedNotes, groupNotesByDay } from './note-list';
import { fileMarkdown, smartLinkMarkdown } from './note-references';
import { NoteRelations } from './note-relations';
import { NoteScrollSync } from './note-scroll-sync';
import { SearchHistoryDirective } from '../../shared/search/search-history.directive';
import { InViewDirective } from '../../shared/directives/in-view.directive';
import { readPref, writePref } from '../../core/device/device-prefs';

/** Editor layouts. */
type NotesLayout = 'split' | 'edit' | 'preview' | 'rich';

/** Pending autosave. */
interface NoteDraft {
  readonly path: string;
  readonly content: string;
}

const NOTES_FOLDER = 'notes';
const PREVIEW_WIDTH_KEY = 'ac.notes.previewWidth';
const SYNC_SCROLL_KEY = 'ac.notes.syncScroll';
const SIDEBAR_COLLAPSED_KEY = 'ac.notes.sidebarCollapsed';
/** No stored width: editor and preview split the space evenly. */
const EVEN_SPLIT = 0;
const OUTLINE_HEIGHT_KEY = 'ac.notes.outlineHeight';
/** No stored height: the outline takes a third of the sidebar. */
const DEFAULT_OUTLINE_HEIGHT = 0;
const NEW_NOTE = '# New post-it\n\n';
const MAX_NOTE_BYTES = 5_242_880;
const DAY_MS = 86_400_000;
const HEADING_SELECTOR = 'h1, h2, h3, h4, h5, h6';
const OUTLINE_INDENT_PX = 12;
/** Wait after the last keystroke before searching post-its on the server. */
const SEARCH_DEBOUNCE_MS = 250;
const AI_CONTEXT =
  'This is a markdown note: keep markdown formatting, use bullet points and emojis when useful.';
const LAYOUTS = [
  { value: 'edit', icon: 'pi pi-pencil', label: 'Edit' },
  { value: 'split', icon: 'pi pi-pause', label: 'Split' },
  { value: 'preview', icon: 'pi pi-eye', label: 'Preview' },
  { value: 'rich', icon: 'pi pi-align-left', label: 'Rich text' },
];

/**
 * Narrow a stored setting to a notes layout.
 *
 * @param value - Stored `notes_default_layout` value.
 * @returns Matching layout, or rich text when unknown.
 */
function asLayout(value: string): NotesLayout {
  return LAYOUTS.some((option) => option.value === value) ? (value as NotesLayout) : 'rich';
}

/**
 * Read a persisted on/off preference.
 *
 * @param key - Storage key.
 * @param fallback - Value when nothing is stored (or storage is unavailable).
 * @returns Stored value.
 */
function storedFlag(key: string, fallback: boolean): boolean {
  const value = readPref(key);
  return value === null ? fallback : value === '1';
}

/**
 * Persist an on/off preference.
 *
 * @param key - Storage key.
 * @param enabled - Value.
 */
function storeFlag(key: string, enabled: boolean): void {
  writePref(key, enabled ? '1' : '0');
}

/**
 * Message of an unknown error.
 *
 * @param error - Error.
 * @returns Message, if any.
 */
function messageOf(error: unknown): string | undefined {
  return error instanceof Error ? error.message : undefined;
}

/** Daily Markdown notes with live preview, AI help, app links, history and autosave. */
@Component({
  selector: 'ac-notes-page',
  imports: [
    SearchHistoryDirective,
    InViewDirective,
    NgTemplateOutlet,
    FormsModule,
    ButtonModule,
    IconFieldModule,
    InputIconModule,
    InputTextModule,
    MenuModule,
    SelectButtonModule,
    TooltipModule,
    AiAssistComponent,
    ContextPickerComponent,
    FilePickerDialogComponent,
    MarkdownEditorComponent,
    MarkdownToolbarComponent,
    MarkdownViewComponent,
    NoteHistoryDialogComponent,
    ResizeHandleComponent,
    SaveStatusComponent,
  ],
  providers: [NoteCompletions, NoteRelations],
  templateUrl: './notes.page.html',
  styleUrl: './notes.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotesPage {
  private readonly files = inject(FilesApi);
  private readonly details = inject(FileDetailsApi);
  private readonly projects = inject(ProjectsApi);
  private readonly notify = inject(NotifyService);
  private readonly confirm = inject(ConfirmationService);
  private readonly sync = inject(DataSync);
  private readonly router = inject(Router);
  private readonly chatDock = inject(ChatDock);
  private readonly logger = inject(Logger);
  private readonly history = inject(NoteHistoryApi);
  private readonly settings = inject(SettingsStore);
  private readonly relations = inject(NoteRelations);
  private readonly exporter = inject(NoteExport);
  private readonly activity = inject(ActivityApi);
  private readonly scrollSync = new NoteScrollSync();
  protected readonly completions = inject(NoteCompletions);
  protected readonly editor = viewChild(MarkdownEditorComponent);
  private readonly previewPane = viewChild<ElementRef<HTMLElement>>('previewPane');

  /** Query parameter: note being edited. */
  readonly path = input<string | undefined>(undefined);
  /** Query parameter: `1` creates a note on arrival (from the New menu or palette). */
  readonly create = input<string | undefined>(undefined);

  protected readonly viewport = inject(ViewportService);
  /** Phone and portrait tablet: while a post-it is open, the list folds into the page bubble. */
  protected readonly postIts = pageSidebar(
    'Post-its',
    'pi pi-list',
    computed(() => this.viewport.stacked() && this.notePath() !== null),
  );
  /** Phone: with no post-it open, the search field folds into the page bubble. */
  protected readonly searchPanel = pageSidebar(
    'Search post-its',
    'pi pi-search',
    computed(() => this.viewport.phone() && this.notePath() === null),
  );
  /** Phones have no room for side-by-side panes: no split layout. */
  protected readonly layoutOptions = computed(() =>
    this.viewport.phone() ? LAYOUTS.filter((option) => option.value !== 'split') : LAYOUTS,
  );
  protected readonly outlineIndent = OUTLINE_INDENT_PX;
  protected readonly layout = signal<NotesLayout>('rich');
  /** Whether the user picked a layout on this visit (stops applying the default). */
  private layoutPicked = false;
  /** Apply the `notes_default_layout` setting until the user picks a layout. */
  protected readonly defaultLayout = effect(() => {
    const stored = this.settings.get('notes_default_layout');
    if (this.settings.snapshot.hasValue() && !this.layoutPicked) {
      this.layout.set(asLayout(stored));
    }
  });
  protected readonly content = signal('');
  protected readonly loaded = signal(false);
  protected readonly loading = signal(false);
  private loadToken = 0;
  protected readonly renaming = signal('');
  protected readonly syncScroll = signal(storedFlag(SYNC_SCROLL_KEY, true));
  protected readonly sidebarCollapsed = signal(storedFlag(SIDEBAR_COLLAPSED_KEY, false));
  protected readonly showHistory = signal(false);
  protected readonly showEmbedPicker = signal(false);
  protected readonly showSmartLink = signal(false);
  /** The smart link dialog inserts link previews (cards) instead of chips. */
  protected readonly smartLinkPreview = signal(false);
  protected readonly aiContext = AI_CONTEXT;
  protected readonly aiSource = (): string => this.editor()?.selectedText() ?? this.content();
  protected readonly notePath = computed(() => {
    const path = this.path();
    return path !== undefined && isSharedFilePath(path) ? path : null;
  });
  /** Day of the open note (agenda insertion). */
  protected readonly day = computed(
    () => parseSharedPath(this.notePath() ?? '')?.date ?? formatLocalDate(new Date()),
  );
  protected readonly query = signal('');
  protected readonly isMarkdown = computed(() =>
    ['md', 'markdown', 'txt'].includes(extensionOf(this.notePath() ?? '')),
  );
  protected readonly headings = computed(() => extractHeadings(this.content()));
  protected readonly stats = computed(() => textStats(this.content()));
  protected readonly exportItems: MenuItem[] = [
    { label: 'HTML', icon: 'pi pi-code', command: () => void this.exportNote('html') },
    { label: 'PDF (print)', icon: 'pi pi-file-pdf', command: () => void this.exportNote('pdf') },
    { label: 'Word (.doc)', icon: 'pi pi-file-word', command: () => void this.exportNote('word') },
  ];

  /** Note-specific entries of the rich text `/` menu. */
  protected readonly slashCommands: readonly SlashCommand[] = [
    {
      label: 'Link',
      icon: 'pi pi-link',
      description: 'Link a task, mail, post-it, file, person, project, meeting or time entry',
      section: 'Post-it',
      run: (): void => {
        this.pickSmartLink(false);
      },
    },
    {
      label: 'Link preview',
      icon: 'pi pi-id-card',
      description: 'Preview card of a task, mail, post-it, file, person, project or meeting',
      section: 'Post-it',
      run: (): void => {
        this.pickSmartLink(true);
      },
    },
    {
      label: 'Embed file',
      icon: 'pi pi-paperclip',
      description: 'Preview card of a library file',
      section: 'Post-it',
      run: (): void => {
        this.showEmbedPicker.set(true);
      },
    },
    {
      label: 'Agenda of the day',
      icon: 'pi pi-calendar',
      description: "Events of the post-it's day",
      section: 'Post-it',
      run: (): void => {
        void this.insertAgenda();
      },
    },
  ];

  /** Unpinned Markdown files (any folder) matching the search, newest first, loaded page by page. */
  protected readonly feed = new NoteFeed((query, offset, limit) =>
    this.files.notePage(query, offset, limit),
  );
  /** Pinned files (all kinds; intersected with notes). */
  private readonly pinnedResource = resource({
    params: () => ({ version: this.sync.version('pinned')() }),
    loader: () => this.details.pinnedFiles(),
  });
  protected readonly pinnedSet = computed<ReadonlySet<string>>(
    () => new Set(this.pinnedResource.hasValue() ? this.pinnedResource.value() : []),
  );
  /** Pinned post-its matching the search, by name. */
  protected readonly pinnedNotes = computed(() =>
    filterPinnedNotes(this.pinnedSet(), this.query()),
  );
  /** Loaded unpinned post-its, grouped by day, newest first. */
  protected readonly noteDays = computed(() => groupNotesByDay(this.feed.paths()));

  /**
   * Store a pasted, dropped or picked file in `notes/<note name>/assets` of the current note.
   *
   * @param file - File.
   * @returns Inline URL of the stored file.
   */
  protected readonly uploadFile: FileUploader = async (file) => {
    const path = this.notePath();
    if (path === null) {
      throw new Error('No post-it is open.');
    }
    try {
      return await this.files.uploadNoteAsset(path, file);
    } catch (error) {
      this.notify.error(`${file.name} not added.`, messageOf(error));
      throw error;
    }
  };

  /** Notes written by Activity generation (marked with a bolt). */
  private readonly generatedResource = resource({
    params: () => ({
      notes: this.sync.version('notes')(),
      projects: this.sync.version('projects')(),
    }),
    loader: () => this.projects.files(ACTIVITY_PROJECT),
  });
  protected readonly generated = computed<ReadonlySet<string>>(
    () => new Set(this.generatedResource.hasValue() ? this.generatedResource.value() : []),
  );

  protected readonly previewWidth = persistedWidth(PREVIEW_WIDTH_KEY, EVEN_SPLIT);
  protected readonly outlineHeight = persistedWidth(OUTLINE_HEIGHT_KEY, DEFAULT_OUTLINE_HEIGHT);
  protected readonly autosave = new AutosaveController<NoteDraft>(
    (draft) => this.save(draft),
    inject(DestroyRef),
  );

  /** Load the note whenever the path changes; keep the scroll sync attached. */
  constructor() {
    effect(() => {
      if (this.viewport.phone() && this.layout() === 'split') {
        this.layout.set('edit');
      }
    });
    effect(() => {
      const path = this.notePath();
      untracked(() => void this.load(path));
    });
    effect((onCleanup) => {
      const query = this.query().trim();
      this.sync.version('notes')();
      this.sync.version('pinned')();
      const timer = setTimeout(
        () => void this.reloadNotes(query),
        query === '' ? 0 : SEARCH_DEBOUNCE_MS,
      );
      onCleanup(() => {
        clearTimeout(timer);
      });
    });
    effect(() => {
      if (this.create() === '1') {
        untracked(() => void this.createNote());
      }
    });
    afterRenderEffect(() => {
      this.layout();
      this.syncScroll();
      this.refreshScrollSync();
    });
    inject(DestroyRef).onDestroy(() => {
      this.scrollSync.detach();
    });
  }

  /**
   * Load the post-it list again for a search.
   *
   * @param query - Search text.
   */
  private async reloadNotes(query: string): Promise<void> {
    try {
      await this.feed.reload(query);
    } catch (error) {
      this.notify.error('Post-its not loaded.', messageOf(error));
    }
  }

  /** Load the next page of post-its (list scrolled to its end). */
  protected async loadMoreNotes(): Promise<void> {
    try {
      await this.feed.loadMore();
    } catch (error) {
      this.notify.error('More post-its not loaded.', messageOf(error));
    }
  }

  /**
   * Switch layout on user request.
   *
   * @param layout - Picked layout.
   */
  protected pickLayout(layout: NotesLayout): void {
    this.layoutPicked = true;
    this.layout.set(layout);
  }

  /** Restore the even editor / preview split. */
  protected resetPreviewWidth(): void {
    this.previewWidth.set(EVEN_SPLIT);
  }

  /** Restore the default outline height (a third of the sidebar). */
  protected resetOutlineHeight(): void {
    this.outlineHeight.set(DEFAULT_OUTLINE_HEIGHT);
  }

  /**
   * Pin or unpin a note.
   *
   * @param path - Note path.
   * @param event - Click event (kept from opening the note).
   */
  protected async togglePin(path: string, event: Event): Promise<void> {
    event.stopPropagation();
    const pinned = !this.pinnedSet().has(path);
    try {
      await this.details.setPinned(path, pinned);
    } catch (error) {
      this.notify.error(pinned ? 'Post-it not pinned.' : 'Post-it not unpinned.', messageOf(error));
    }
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
   * Open a note.
   *
   * @param path - Note path.
   */
  protected open(path: string): void {
    void this.router.navigate([], {
      queryParams: { path, create: null },
      queryParamsHandling: 'merge',
    });
  }

  /**
   * Record an edit.
   *
   * @param text - New content.
   */
  protected onEdit(text: string): void {
    this.content.set(text);
    const path = this.notePath();
    if (path !== null && this.loaded()) {
      this.autosave.schedule({ path, content: text });
    }
  }

  /**
   * Tick or untick a task clicked in the preview.
   *
   * @param index - Task index.
   */
  protected toggleTask(index: number): void {
    this.onEdit(toggleTask(this.content(), index));
  }

  /** Create a note dated today and open it. */
  protected async createNote(): Promise<void> {
    const now = new Date();
    const path = buildSharedPath({
      date: formatLocalDate(now),
      folder: NOTES_FOLDER,
      name: `${formatFileTime(now)}.md`,
    });
    await this.files.writeText(path, NEW_NOTE, { summarize: false });
    this.open(path);
  }

  /** Rename the current note (its assets and history follow on the backend). */
  protected async rename(): Promise<void> {
    const path = this.notePath();
    const name = this.renaming().trim();
    if (path === null || name === '' || name === fileNameOf(path)) {
      return;
    }
    await this.autosave.flush();
    const target = extensionOf(name) === '' ? `${name}.md` : name;
    const newPath = await this.files.move({ path, name: target });
    this.relations.forget(path);
    this.notify.success('Post-it renamed.');
    this.open(newPath);
  }

  /**
   * Apply an AI suggestion to the selection (or the whole note).
   *
   * @param text - Suggestion.
   */
  protected applyAi(text: string): void {
    const editor = this.editor();
    if (editor === undefined) {
      this.onEdit(text);
      return;
    }
    editor.replaceSelection(text);
  }

  /** Open the note in the viewer. */
  protected openInViewer(): void {
    const path = this.notePath();
    if (path !== null) {
      void this.router.navigate(viewerCommands(path));
    }
  }

  /**
   * Save pending edits, then open the docked assistant with the note attached.
   *
   * @param path - Note path.
   */
  protected async chatAbout(path: string): Promise<void> {
    await this.autosave.flush();
    this.chatDock.chatAbout({ files: [path], attachments: [] });
  }

  /** Confirm and delete the current note. */
  protected remove(): void {
    const path = this.notePath();
    if (path === null) {
      return;
    }
    this.confirm.confirm({
      header: 'Delete post-it',
      message: `Delete ${fileNameOf(path)}? This cannot be undone.`,
      icon: 'pi pi-exclamation-triangle',
      acceptButtonProps: { label: 'Delete', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.deleteNow(path),
    });
  }

  /**
   * Delete a note and close it (pending edits are dropped).
   *
   * @param path - Note path.
   */
  private async deleteNow(path: string): Promise<void> {
    this.autosave.cancel();
    const [result] = await this.files.delete([path]);
    if (result?.ok !== true) {
      this.notify.error('Could not delete the post-it.', result?.message);
      return;
    }
    this.relations.forget(path);
    this.notify.success('Post-it deleted.');
    void this.router.navigate([], {
      queryParams: { path: null, create: null },
      queryParamsHandling: 'merge',
    });
  }

  /**
   * Smoothly scroll to a heading (the preview follows the editor when scroll sync is on).
   *
   * @param heading - Heading.
   * @param index - Heading index.
   */
  protected goToHeading(heading: Heading, index: number): void {
    const layout = this.layout();
    if (layout !== 'preview') {
      this.editor()?.revealLine(heading.line);
    }
    const followsEditor = layout === 'split' && this.syncScroll();
    if (layout !== 'edit' && layout !== 'rich' && !followsEditor) {
      const target = this.previewPane()?.nativeElement.querySelectorAll(HEADING_SELECTOR)[index];
      target?.scrollIntoView({ block: 'start', behavior: 'smooth' });
    }
  }

  /** Turn editor / preview scroll sync on or off. */
  protected toggleSyncScroll(): void {
    const enabled = !this.syncScroll();
    this.syncScroll.set(enabled);
    storeFlag(SYNC_SCROLL_KEY, enabled);
  }

  /** Collapse or expand the notes sidebar. */
  protected toggleSidebar(): void {
    const collapsed = !this.sidebarCollapsed();
    this.sidebarCollapsed.set(collapsed);
    storeFlag(SIDEBAR_COLLAPSED_KEY, collapsed);
  }

  /** Recompute scroll anchors (after each preview render or layout change). */
  protected refreshScrollSync(): void {
    const scroller = this.editor()?.scroller() ?? null;
    const preview = this.previewPane()?.nativeElement;
    if (
      !this.syncScroll() ||
      this.layout() !== 'split' ||
      scroller === null ||
      preview === undefined
    ) {
      this.scrollSync.detach();
      return;
    }
    const tops = this.editor()?.lineTops(this.headings().map((heading) => heading.line)) ?? [];
    this.scrollSync.attach({ editor: scroller, preview, editorHeadingTops: tops });
  }

  /**
   * Restore a previous version (the current text is saved as a version first).
   *
   * @param content - Version content.
   */
  protected async restoreVersion(content: string): Promise<void> {
    const path = this.notePath();
    if (path === null) {
      return;
    }
    await this.autosave.flush();
    await this.history.snapshot(path, true).catch((error: unknown) => {
      this.logger.warn('Could not save the current version before restoring.', error);
    });
    this.onEdit(content);
    this.notify.success('Version restored.');
  }

  /**
   * Embed picked files as preview cards.
   *
   * @param paths - Picked files.
   */
  protected embedFiles(paths: readonly string[]): void {
    const cards = paths.flatMap((path) => {
      const markdown = fileMarkdown(path, splitExtension(fileNameOf(path)).stem, true);
      return markdown === null ? [] : [markdown];
    });
    if (cards.length > 0) {
      this.editor()?.block(cards.join('\n'));
    }
  }

  /**
   * Insert links to the items picked in the smart link dialog at the cursor.
   *
   * @param items - Picked items.
   */
  protected insertSmartLinks(items: readonly ContextItem[]): void {
    const preview = this.smartLinkPreview();
    const links = items.flatMap((item) => smartLinkMarkdown(item, preview) ?? []);
    if (links.length === 0) {
      return;
    }
    if (preview) {
      this.editor()?.block(links.join('\n'));
    } else {
      this.editor()?.insert(links.join(' '));
    }
  }

  /**
   * Open the smart link dialog.
   *
   * @param preview - Insert link previews (cards) instead of chips.
   */
  protected pickSmartLink(preview: boolean): void {
    this.smartLinkPreview.set(preview);
    this.showSmartLink.set(true);
  }

  /** Insert the agenda of the note's day. */
  protected async insertAgenda(): Promise<void> {
    const day = parseLocalDate(this.day()) ?? new Date();
    try {
      const items = await this.activity.feed(AGENDA_SOURCE, {
        start: day,
        end: new Date(day.getTime() + DAY_MS),
      });
      this.editor()?.block(agendaMarkdown(items, this.day()));
    } catch (error) {
      this.notify.warn(
        'Agenda unavailable.',
        messageOf(error) ?? 'Add the Agenda source on the Activity page.',
      );
    }
  }

  /**
   * Export the note with its images.
   *
   * @param format - Format.
   */
  protected async exportNote(format: ExportFormat): Promise<void> {
    const title = splitExtension(fileNameOf(this.notePath() ?? 'post-it')).stem;
    try {
      await this.exporter.export(this.content(), title, format);
    } catch (error) {
      this.notify.error('Export failed.', messageOf(error));
    }
  }

  /**
   * Write a draft, then keep a version and link mentioned entities (best effort).
   *
   * @param draft - Path and content.
   */
  private async save(draft: NoteDraft): Promise<void> {
    await this.files.writeText(draft.path, draft.content, { silent: true });
    this.history.snapshot(draft.path).catch((error: unknown) => {
      this.logger.warn('Note version not saved.', error);
    });
    this.relations.sync(draft.path, draft.content).catch((error: unknown) => {
      this.logger.warn('Note links not synced.', error);
    });
  }

  /**
   * Load a note (pending edits of the previous note are saved first). The newest request wins:
   * a slower earlier load never replaces the note opened after it.
   *
   * @param path - Note path, or `null`.
   */
  private async load(path: string | null): Promise<void> {
    const token = ++this.loadToken;
    await this.autosave.flush();
    if (token !== this.loadToken) return;
    this.loaded.set(false);
    this.renaming.set(path === null ? '' : fileNameOf(path));
    if (path === null) {
      this.loading.set(false);
      this.content.set('');
      return;
    }
    this.loading.set(true);
    const head = await this.readHead(path);
    if (token !== this.loadToken) return;
    this.loading.set(false);
    if (head === null) return;
    this.content.set(head.text);
    this.autosave.status.set('idle');
    this.loaded.set(!head.truncated);
    if (head.truncated) {
      this.notify.warn('This post-it is too large to edit here.');
      return;
    }
    this.history.snapshot(path, true).catch((error: unknown) => {
      this.logger.warn('Opening version not saved.', error);
    });
  }

  /**
   * Read the start of a note.
   *
   * @param path - Note path.
   * @returns Text head, or `null` when it cannot be read (the user is told).
   */
  private async readHead(path: string): Promise<Awaited<ReturnType<FilesApi['textHead']>> | null> {
    try {
      return await this.files.textHead(path, MAX_NOTE_BYTES);
    } catch (error) {
      this.notify.error('Post-it not loaded.', messageOf(error));
      return null;
    }
  }
}
