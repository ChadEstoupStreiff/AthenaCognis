import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  inject,
  model,
  resource,
  signal,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { ManualActivityApi } from '../../core/activity/manual-activity.api';
import { AutosaveController } from '../../core/state/autosave';
import { MarkdownEditorComponent } from '../../shared/ui/markdown-editor.component';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import { SaveStatusComponent } from '../../shared/ui/save-status.component';
import { dayKey, entryMoment } from './manual-model';

/** Pending write of one day. */
interface ManualDraft {
  readonly day: Date;
  readonly content: string;
}

/** Markdown journal of one day, autosaved (Manual data source). */
@Component({
  selector: 'ac-manual-entry',
  imports: [
    FormsModule,
    DatePickerModule,
    MarkdownEditorComponent,
    MarkdownViewComponent,
    SaveStatusComponent,
  ],
  template: `
    <section class="entry" aria-label="Write what you did">
      <div class="head">
        <h3>What did you do?</h3>
        <ac-save-status [status]="autosave.status()" />
        <p-datepicker
          [ngModel]="day()"
          (ngModelChange)="pick($event)"
          [maxDate]="today"
          [readonlyInput]="true"
          [showIcon]="true"
          dateFormat="yy-mm-dd"
          appendTo="body"
          size="small"
          ariaLabel="Day of the entry"
        />
      </div>
      @if (entry.isLoading()) {
        <small class="ac-muted">Loading…</small>
      } @else {
        <div class="split">
          <div class="editor">
            <ac-markdown-editor [value]="text()" (valueChange)="edit($event)" />
          </div>
          <div class="preview">
            @if (text().trim()) {
              <ac-markdown-view [source]="text()" />
            } @else {
              <small class="ac-muted"
                >Write in Markdown what you did on {{ key() }}. Blank = no entry.</small
              >
            }
          </div>
        </div>
      }
    </section>
  `,
  styles: `
    :host {
      display: block;
      margin-bottom: 16px;
    }
    .head {
      display: flex;
      align-items: center;
      gap: 12px;
      margin-bottom: 10px;
    }
    h3 {
      margin: 0;
      margin-right: auto;
      font-size: calc(14px * var(--ac-font-scale));
    }
    .split {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
      min-height: 240px;
    }
    .editor,
    .preview {
      max-height: 50vh;
      overflow: auto;
      border: 1px solid var(--ac-panel-border);
      border-radius: 10px;
    }
    .preview {
      padding: 12px 14px;
    }
    @media (max-width: 900px) {
      .split {
        grid-template-columns: 1fr;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ManualEntryComponent {
  private readonly api = inject(ManualActivityApi);

  /** Day being written (two-way: the feed can pick one). */
  readonly day = model<Date>(new Date());

  protected readonly today = new Date();
  protected readonly key = computed(() => dayKey(this.day()));
  protected readonly text = signal('');
  protected readonly autosave = new AutosaveController<ManualDraft>(
    (draft) => this.persist(draft),
    inject(DestroyRef),
  );
  protected readonly entry = resource({
    params: () => this.key(),
    loader: ({ params }) => this.api.get(params),
  });

  /** Show the stored text of the picked day once loaded. */
  constructor() {
    effect(() => {
      if (!this.entry.hasValue()) {
        return;
      }
      const content = this.entry.value()?.content ?? '';
      untracked(() => {
        this.text.set(content);
      });
    });
  }

  /**
   * Switch day, saving the current one first.
   *
   * @param day - Picked day, null when cleared.
   */
  protected async pick(day: Date | null): Promise<void> {
    if (day === null || dayKey(day) === this.key()) {
      return;
    }
    await this.autosave.flush();
    this.day.set(day);
  }

  /**
   * Record an edit of the text.
   *
   * @param content - Markdown.
   */
  protected edit(content: string): void {
    this.text.set(content);
    this.autosave.schedule({ day: this.day(), content });
  }

  /**
   * Store one day.
   *
   * @param draft - Day and text.
   */
  private async persist(draft: ManualDraft): Promise<void> {
    await this.api.save(dayKey(draft.day), draft.content, entryMoment(draft.day));
  }
}
