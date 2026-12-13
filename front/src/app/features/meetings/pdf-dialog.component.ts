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
import { CheckboxModule } from 'primeng/checkbox';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { formatLocalDate } from '@domain/time';
import {
  type MeetingDetail,
  type MeetingPdfParts,
  MeetingsApi,
} from '../../core/meetings/meetings.api';
import { NotifyService } from '../../core/notify/notify.service';
import { saveBlob } from '../../core/files/files.api';
import { writtenKinds } from './note-kinds';

/** Darker backdrop than the default dialog mask. */
const MASK_STYLE = { background: 'rgba(0, 0, 0, 0.75)' };

/** Pick what goes in a meeting's PDF, then download it or save it to the library. */
@Component({
  selector: 'ac-meeting-pdf-dialog',
  imports: [FormsModule, ButtonModule, CheckboxModule, DialogModule, InputTextModule],
  template: `
    <p-dialog
      header="Generate PDF"
      [modal]="true"
      [dismissableMask]="true"
      [maskStyle]="maskStyle"
      [visible]="visible()"
      (visibleChange)="$event ? null : closed.emit()"
      [style]="{ width: 'min(480px, 98vw)' }"
    >
      <div class="form">
        <fieldset>
          <legend>Meeting</legend>
          <label class="check">
            <p-checkbox
              [binary]="true"
              [ngModel]="overview()"
              (ngModelChange)="overview.set($event)"
            />
            Overview <small class="ac-muted">date, length, people</small>
          </label>
          <label class="check">
            <p-checkbox
              [binary]="true"
              [ngModel]="speakers()"
              (ngModelChange)="speakers.set($event)"
            />
            Speaking times
          </label>
        </fieldset>
        @if (kinds().length > 0) {
          <fieldset>
            <legend>AI notes</legend>
            @for (kind of kinds(); track kind.key) {
              <label class="check">
                <p-checkbox
                  [binary]="true"
                  [ngModel]="notes().includes(kind.key)"
                  (ngModelChange)="toggleNote(kind.key, $event)"
                />
                <i [class]="kind.icon" aria-hidden="true"></i> {{ kind.label }}
              </label>
            }
          </fieldset>
        }
        <fieldset>
          <legend>Transcript</legend>
          <label class="check">
            <p-checkbox
              [binary]="true"
              [ngModel]="transcript()"
              (ngModelChange)="transcript.set($event)"
              [disabled]="!hasTranscript()"
            />
            Full transcript
          </label>
          <label class="check nested">
            <p-checkbox
              [binary]="true"
              [ngModel]="timestamps()"
              (ngModelChange)="timestamps.set($event)"
              [disabled]="!transcript()"
            />
            Timestamps
          </label>
        </fieldset>
        <label class="field">
          <span>Library folder <small class="ac-muted">(for Save to library)</small></span>
          <input pInputText [ngModel]="folder()" (ngModelChange)="folder.set($event)" />
        </label>
      </div>
      <ng-template #footer>
        <p-button label="Cancel" severity="secondary" [text]="true" (onClick)="closed.emit()" />
        <p-button
          label="Save to library"
          icon="pi pi-save"
          severity="secondary"
          [outlined]="true"
          [loading]="busy() === 'save'"
          [disabled]="busy() !== null || !folder().trim() || empty()"
          (onClick)="save()"
        />
        <p-button
          label="Download"
          icon="pi pi-download"
          [loading]="busy() === 'download'"
          [disabled]="busy() !== null || empty()"
          (onClick)="download()"
        />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .form {
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    fieldset {
      display: flex;
      flex-direction: column;
      gap: 8px;
      margin: 0;
      padding: 0;
      border: 0;
    }
    legend {
      margin-bottom: 6px;
      font-weight: 600;
    }
    .check {
      display: flex;
      gap: 8px;
      align-items: center;
      cursor: pointer;
    }
    .nested {
      padding-left: 28px;
    }
    .field {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MeetingPdfDialogComponent {
  private readonly api = inject(MeetingsApi);
  private readonly notify = inject(NotifyService);

  /** Meeting to export. */
  readonly meeting = input.required<MeetingDetail>();
  /** Dialog shown. */
  readonly visible = input(false);
  /** Closed. */
  readonly closed = output();
  /** Saved to the library: path. */
  readonly saved = output<string>();

  protected readonly maskStyle = MASK_STYLE;
  /** AI notes written for this meeting. */
  protected readonly kinds = computed(() => writtenKinds(this.meeting().notes));
  protected readonly hasTranscript = computed(() => this.meeting().segments.length > 0);
  protected readonly overview = signal(true);
  protected readonly speakers = signal(true);
  protected readonly notes = signal<readonly string[]>([]);
  protected readonly transcript = signal(false);
  protected readonly timestamps = signal(true);
  protected readonly folder = signal('');
  protected readonly busy = signal<'download' | 'save' | null>(null);
  /** Nothing chosen besides the title. */
  protected readonly empty = computed(
    () => !this.overview() && !this.speakers() && this.notes().length === 0 && !this.transcript(),
  );

  /** Choose every written note each time the dialog opens. */
  constructor() {
    effect(() => {
      if (this.visible()) {
        untracked(() => void this.prefill());
      }
    });
  }

  /**
   * Add or remove a note kind.
   *
   * @param key - Note kind.
   * @param checked - Included.
   */
  protected toggleNote(key: string, checked: boolean): void {
    this.notes.update((notes) =>
      checked ? [...notes, key] : notes.filter((note) => note !== key),
    );
  }

  /** Download the PDF. */
  protected async download(): Promise<void> {
    this.busy.set('download');
    try {
      const blob = await this.api.pdf(this.meeting().id, this.parts());
      saveBlob(blob, `${this.meeting().title || 'Meeting'}.pdf`);
      this.closed.emit();
    } catch (error) {
      this.notify.error('Cannot make the PDF', error instanceof Error ? error.message : '');
    } finally {
      this.busy.set(null);
    }
  }

  /** Write the PDF to the library, in the meeting's day folder. */
  protected async save(): Promise<void> {
    this.busy.set('save');
    try {
      const { path } = await this.api.savePdf(this.meeting().id, {
        ...this.parts(),
        date: formatLocalDate(new Date(this.meeting().created)),
        folder: this.folder().trim(),
      });
      this.saved.emit(path);
    } finally {
      this.busy.set(null);
    }
  }

  /** Defaults: overview, speaking times and every written note; folder of meetings. */
  private async prefill(): Promise<void> {
    this.notes.set(this.kinds().map((kind) => kind.key));
    this.transcript.set(this.kinds().length === 0 && this.hasTranscript());
    const { default: folder } = await this.api.folders();
    this.folder.set(folder);
  }

  /**
   * Parts chosen.
   *
   * @returns Parts.
   */
  private parts(): MeetingPdfParts {
    return {
      overview: this.overview(),
      speakers: this.speakers(),
      notes: this.notes(),
      transcript: this.transcript(),
      timestamps: this.timestamps(),
    };
  }
}
