import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  inject,
  input,
  resource,
  signal,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { IconFieldModule } from 'primeng/iconfield';
import { InputIconModule } from 'primeng/inputicon';
import { InputTextModule } from 'primeng/inputtext';
import { MultiSelectModule } from 'primeng/multiselect';
import type { ContactDetail, TaskDetail } from '@domain/contracts';
import { TabsModule } from 'primeng/tabs';
import { CaptureService, NO_DEFAULTS } from '../../core/capture/capture.service';
import { CatalogStore } from '../../core/catalog/catalog.store';
import { type ContactLink, ContactsApi } from '../../core/people/contacts.api';
import { AutosaveController } from '../../core/state/autosave';
import { TimelineApi } from '../../core/timeline/timeline.api';
import { pageSidebar } from '../../core/layout/page-sidebar.service';
import { ViewportService } from '../../core/layout/viewport.service';
import { DataSync } from '../../core/state/data-sync.service';
import { WorkApi } from '../../core/work/work.api';
import { FileCollectionComponent } from '../../shared/files/file-collection.component';
import { FilePickerDialogComponent } from '../../shared/files/file-picker-dialog.component';
import { AiTextareaComponent } from '../../shared/ui/ai-textarea.component';
import { ContactAvatarComponent } from '../../shared/ui/contact-avatar.component';
import { EmptyStateComponent } from '../../shared/ui/empty-state.component';
import { SaveStatusComponent } from '../../shared/ui/save-status.component';
import { TagChipComponent } from '../../shared/ui/tag-chip.component';
import { TimelineComponent } from '../../shared/ui/timeline.component';
import { ContactDialogComponent } from './contact-dialog.component';
import { PersonLinksComponent } from './person-links.component';
import { TaskDialogComponent } from '../work/task-dialog.component';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import { ContactMailsComponent } from '../mail/contact-mails.component';
import { SearchHistoryDirective } from '../../shared/search/search-history.directive';

const SEARCH_DEBOUNCE_MS = 250;
const AVATAR_SIZE = 72;
const NOTE_ROWS = 10;

/** One tab of a person. */
interface PersonTab {
  readonly value: string;
  readonly label: string;
  readonly icon: string;
}

/** Tabs: the person, then everything that can be linked to them. */
const TABS: readonly PersonTab[] = [
  { value: 'about', label: 'About', icon: 'pi pi-id-card' },
  { value: 'timeline', label: 'Timeline', icon: 'pi pi-history' },
  { value: 'notes', label: 'Notes', icon: 'pi pi-pen-to-square' },
  { value: 'mail', label: 'Mail', icon: 'pi pi-envelope' },
  { value: 'meetings', label: 'Meetings', icon: 'pi pi-microphone' },
  { value: 'tasks', label: 'Tasks', icon: 'pi pi-check-square' },
  { value: 'time', label: 'Time', icon: 'pi pi-clock' },
  { value: 'projects', label: 'Projects', icon: 'pi pi-briefcase' },
  { value: 'tags', label: 'Tags', icon: 'pi pi-tags' },
  { value: 'files', label: 'Files', icon: 'pi pi-paperclip' },
];

/** People: searchable list and detail (photo, links, notes, files). */
@Component({
  selector: 'ac-people-page',
  imports: [
    SearchHistoryDirective,
    TimelineComponent,
    FormsModule,
    RouterLink,
    ButtonModule,
    IconFieldModule,
    InputIconModule,
    InputTextModule,
    MultiSelectModule,
    TabsModule,
    AiTextareaComponent,
    ContactAvatarComponent,
    ContactDialogComponent,
    EmptyStateComponent,
    FileCollectionComponent,
    FilePickerDialogComponent,
    SaveStatusComponent,
    TagChipComponent,
    MarkdownViewComponent,
    ContactMailsComponent,
    PersonLinksComponent,
    TaskDialogComponent,
  ],
  templateUrl: './people.page.html',
  styleUrl: './people.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PeoplePage {
  private readonly contacts = inject(ContactsApi);
  private readonly timelines = inject(TimelineApi);
  private readonly work = inject(WorkApi);
  private readonly sync = inject(DataSync);
  private readonly router = inject(Router);
  private readonly confirm = inject(ConfirmationService);
  private readonly capture = inject(CaptureService);
  protected readonly catalog = inject(CatalogStore);
  private readonly viewport = inject(ViewportService);
  private searchTimer: ReturnType<typeof setTimeout> | null = null;

  /** Route parameter: selected contact. */
  readonly id = input<string | undefined>(undefined);
  /** Phone and portrait tablet: while a person is open, the list folds into the page bubble. */
  protected readonly peopleList = pageSidebar(
    'People',
    'pi pi-users',
    computed(() => this.viewport.stacked() && this.id() !== undefined),
  );
  /** Query parameter: `1` opens the create dialog. */
  readonly new = input<string | undefined>(undefined);

  protected readonly query = signal('');
  private readonly debouncedQuery = signal('');
  protected readonly dialog = signal<'create' | 'edit' | null>(null);
  protected readonly picking = signal(false);
  protected readonly notes = signal('');
  protected readonly photoVersion = signal(0);
  protected readonly tab = signal<string>('about');
  protected readonly avatarSize = AVATAR_SIZE;
  protected readonly noteRows = NOTE_ROWS;
  protected readonly tabs = TABS;
  protected readonly openTask = signal<TaskDetail | null>(null);

  protected readonly list = resource({
    params: () => ({ query: this.debouncedQuery(), version: this.sync.version('contacts')() }),
    loader: ({ params }) => this.contacts.list(params.query),
  });
  protected readonly contact = resource({
    params: () => {
      const id = this.id();
      return id === undefined
        ? undefined
        : { id, version: this.sync.version('contacts')() + this.sync.version('files')() };
    },
    loader: ({ params }) => this.contacts.get(params.id),
  });
  protected readonly timeline = resource({
    params: () => {
      const id = this.id();
      return id === undefined || this.tab() !== 'timeline'
        ? undefined
        : {
            id,
            version:
              this.sync.version('files')() +
              this.sync.version('calendar')() +
              this.sync.version('tasks')(),
          };
    },
    loader: ({ params }) => this.timelines.contact(params.id),
  });
  /** Tasks, time entries and meetings of the person (counted in the tabs). */
  protected readonly links = resource({
    params: () => {
      const id = this.id();
      return id === undefined
        ? undefined
        : {
            id,
            version:
              this.sync.version('tasks')() +
              this.sync.version('calendar')() +
              this.sync.version('contacts')(),
          };
    },
    loader: ({ params }) => this.contacts.links(params.id),
  });
  protected readonly allTasks = resource({
    params: () => (this.openTask() === null ? undefined : this.sync.version('tasks')()),
    loader: () => this.work.tasks(),
  });
  protected readonly projectOptions = computed(() =>
    this.catalog.projectList().map((project) => project.name),
  );
  protected readonly tagOptions = computed(() => this.catalog.tagList().map((tag) => tag.name));
  protected readonly notesSave = new AutosaveController<{ id: string; notes: string }>(
    (value) => this.contacts.saveNotes(value.id, value.notes),
    inject(DestroyRef),
  );

  /** Load notes and preselect the contact for new captures. */
  constructor() {
    effect(() => {
      const contact = this.contact.value();
      untracked(() => {
        this.notes.set(contact?.notes ?? '');
        this.capture.setDefaults(
          contact === undefined ? NO_DEFAULTS : { ...NO_DEFAULTS, contacts: [contact.id] },
        );
      });
    });
    effect(() => {
      if (this.new() === '1') {
        untracked(() => {
          this.dialog.set('create');
          void this.router.navigate([], {
            queryParams: { new: null },
            queryParamsHandling: 'merge',
            replaceUrl: true,
          });
        });
      }
    });
    inject(DestroyRef).onDestroy(() => {
      this.capture.setDefaults(NO_DEFAULTS);
    });
  }

  /**
   * Debounced search.
   *
   * @param text - Query.
   */
  protected search(text: string): void {
    this.query.set(text);
    if (this.searchTimer !== null) {
      clearTimeout(this.searchTimer);
    }
    this.searchTimer = setTimeout(() => {
      this.debouncedQuery.set(text);
    }, SEARCH_DEBOUNCE_MS);
  }

  /**
   * Role and company line.
   *
   * @param role - Role.
   * @param company - Company.
   * @returns Subtitle.
   */
  protected subtitle(role: string | null, company: string | null): string {
    return [role, company].filter((part) => part !== null && part !== '').join(' · ');
  }

  /**
   * Record a notes edit.
   *
   * @param notes - Notes.
   */
  protected editNotes(notes: string): void {
    const contact = this.contact.value();
    this.notes.set(notes);
    if (contact !== undefined) {
      this.notesSave.schedule({ id: contact.id, notes });
    }
  }

  /**
   * Upload a new photo.
   *
   * @param event - File input change.
   */
  protected async uploadPhoto(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    const contact = this.contact.value();
    if (file !== undefined && contact !== undefined) {
      await this.contacts.uploadPhoto(contact.id, file);
      this.photoVersion.update((value) => value + 1);
    }
    input.value = '';
  }

  /**
   * Apply a new set of projects or tags.
   *
   * @param kind - Link kind.
   * @param names - New names.
   */
  protected async setLinks(
    kind: Extract<ContactLink, 'project' | 'tag'>,
    names: readonly string[],
  ): Promise<void> {
    const contact = this.contact.value();
    if (contact === undefined) {
      return;
    }
    const current = kind === 'project' ? contact.projects : contact.tags;
    for (const name of names.filter((value) => !current.includes(value))) {
      await this.contacts.setLink(contact.id, kind, name, true);
    }
    for (const name of current.filter((value) => !names.includes(value))) {
      await this.contacts.setLink(contact.id, kind, name, false);
    }
  }

  /**
   * Switch tab.
   *
   * @param value - Tab value.
   */
  protected selectTab(value: string | number | undefined): void {
    this.tab.set(String(value ?? 'about'));
  }

  /**
   * Number shown next to a tab label.
   *
   * @param tab - Tab value.
   * @param person - Open person.
   * @returns Count, 0 to hide it.
   */
  protected countOf(tab: string, person: ContactDetail): number {
    const links = this.links.value();
    const counts: Readonly<Record<string, number | undefined>> = {
      files: person.files.length,
      projects: person.projects.length,
      tags: person.tags.length,
      tasks: links?.tasks.length,
      time: links?.records.length,
      meetings: links?.meetings.length,
    };
    return counts[tab] ?? 0;
  }

  /**
   * Open a task in its dialog.
   *
   * @param id - Task id.
   */
  protected async openTaskById(id: string): Promise<void> {
    this.openTask.set(await this.work.task(id));
  }

  /**
   * Link picked files.
   *
   * @param paths - Files.
   */
  protected async linkFiles(paths: readonly string[]): Promise<void> {
    const contact = this.contact.value();
    for (const path of contact === undefined ? [] : paths) {
      await this.contacts.setLink(contact?.id ?? '', 'file', path, true);
    }
  }

  /**
   * Select a contact (after create).
   *
   * @param id - Contact id.
   */
  protected select(id: string): void {
    void this.router.navigate(['/people', id]);
  }

  /** Confirm, then forget the person's voice samples. */
  protected forgetVoice(): void {
    const contact = this.contact.value();
    if (contact === undefined) {
      return;
    }
    this.confirm.confirm({
      header: 'Forget voice',
      message: `Forget the voice of ${contact.name}? New meetings stop recognizing them until a speaker is linked to them again.`,
      acceptButtonProps: { label: 'Forget', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.contacts.forgetVoice(contact.id).then(() => this.links.reload()),
    });
  }

  /** Confirm and delete. */
  protected remove(): void {
    const contact = this.contact.value();
    if (contact === undefined) {
      return;
    }
    this.confirm.confirm({
      header: 'Delete contact',
      message: `Delete ${contact.name}? Their links to files, projects and tags are removed.`,
      acceptButtonProps: { label: 'Delete', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () =>
        void this.contacts.delete(contact.id).then(() => this.router.navigate(['/people'])),
    });
  }
}
