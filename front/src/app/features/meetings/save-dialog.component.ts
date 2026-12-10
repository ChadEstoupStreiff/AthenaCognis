import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { DatePickerModule } from 'primeng/datepicker';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { MultiSelectModule } from 'primeng/multiselect';
import { formatLocalDate } from '@domain/time';
import { CatalogStore } from '../../core/catalog/catalog.store';
import { type MeetingDetail, MeetingsApi } from '../../core/meetings/meetings.api';
import { TagChipComponent } from '../../shared/ui/tag-chip.component';
import { isMeetingProject } from './meeting-view';

/** Save a meeting to the library: title, date, folder, projects, tags. */
@Component({
  selector: 'ac-save-meeting-dialog',
  imports: [
    FormsModule,
    ButtonModule,
    DatePickerModule,
    DialogModule,
    InputTextModule,
    MultiSelectModule,
    TagChipComponent,
  ],
  template: `
    <p-dialog
      header="Save to library"
      [modal]="true"
      [visible]="visible()"
      (visibleChange)="$event ? null : closed.emit()"
      [style]="{ width: 'min(560px, 98vw)' }"
    >
      <div class="form">
        <label class="field">
          <span>Title</span>
          <input pInputText [ngModel]="title()" (ngModelChange)="title.set($event)" />
        </label>
        <label class="field">
          <span>Date</span>
          <p-datepicker
            [ngModel]="date()"
            (ngModelChange)="date.set($event)"
            dateFormat="yy-mm-dd"
            [showIcon]="true"
            [fluid]="true"
            appendTo="body"
          />
        </label>
        <label class="field">
          <span>Folder</span>
          <input
            pInputText
            list="meeting-folders"
            [ngModel]="folder()"
            (ngModelChange)="folder.set($event)"
          />
          <datalist id="meeting-folders">
            @for (name of folders(); track name) {
              <option [value]="name"></option>
            }
          </datalist>
        </label>
        <label class="field">
          <span>Projects</span>
          <p-multiselect
            [options]="projectOptions()"
            [ngModel]="projects()"
            (ngModelChange)="projects.set($event)"
            [filter]="true"
            display="chip"
            placeholder="None"
            [fluid]="true"
            appendTo="body"
          >
            <ng-template #item let-name><ac-tag-chip [name]="name" kind="project" /></ng-template>
          </p-multiselect>
        </label>
        <label class="field">
          <span>Tags</span>
          <p-multiselect
            [options]="tagOptions()"
            [ngModel]="tags()"
            (ngModelChange)="tags.set($event)"
            [filter]="true"
            display="chip"
            placeholder="None"
            [fluid]="true"
            appendTo="body"
          >
            <ng-template #item let-name><ac-tag-chip [name]="name" /></ng-template>
          </p-multiselect>
        </label>
        <small class="ac-muted">
          Saves the recording ({{ meeting().source === 'live' ? 'MP3' : 'original file' }}) and a
          Markdown transcript with speaker names.
        </small>
      </div>
      <ng-template #footer>
        <p-button label="Cancel" severity="secondary" [text]="true" (onClick)="closed.emit()" />
        <p-button
          label="Save"
          icon="pi pi-save"
          [loading]="busy()"
          [disabled]="!title().trim() || !folder().trim()"
          (onClick)="save()"
        />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .form {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .field {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SaveMeetingDialogComponent {
  private readonly api = inject(MeetingsApi);
  private readonly catalog = inject(CatalogStore);

  /** Meeting to save. */
  readonly meeting = input.required<MeetingDetail>();
  /** Dialog shown. */
  readonly visible = input(false);
  /** Closed without saving. */
  readonly closed = output();
  /** Saved: library paths. */
  readonly saved = output<string[]>();

  protected readonly title = signal('');
  protected readonly date = signal(new Date());
  protected readonly folder = signal('');
  protected readonly folders = signal<readonly string[]>([]);
  protected readonly projects = signal<readonly string[]>([]);
  protected readonly tags = signal<readonly string[]>([]);
  protected readonly busy = signal(false);
  protected readonly projectOptions = computed(() =>
    this.catalog.projectList().map((project) => project.name),
  );
  protected readonly tagOptions = computed(() => this.catalog.tagList().map((tag) => tag.name));

  /** Fill the form each time the dialog opens. */
  constructor() {
    effect(() => {
      if (this.visible()) {
        untracked(() => void this.prefill());
      }
    });
  }

  /** Default values: meeting title and date, default folder, the Meeting project. */
  private async prefill(): Promise<void> {
    const meeting = this.meeting();
    this.title.set(meeting.title);
    this.date.set(new Date(meeting.created));
    this.projects.set(this.projectOptions().filter(isMeetingProject).slice(0, 1));
    this.tags.set([]);
    const { folders, default: folder } = await this.api.folders();
    this.folders.set(folders);
    this.folder.set(folder);
  }

  /** Save and report the written files. */
  protected async save(): Promise<void> {
    this.busy.set(true);
    try {
      const files = await this.api.save(this.meeting().id, {
        title: this.title().trim(),
        date: formatLocalDate(this.date()),
        folder: this.folder().trim(),
        projects: this.projects(),
        tags: this.tags(),
      });
      this.saved.emit(files);
    } finally {
      this.busy.set(false);
    }
  }
}
