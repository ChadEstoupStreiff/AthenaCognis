import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  model,
  signal,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { FileSearch } from '../../core/search/file-search';
import { SettingsStore } from '../../core/settings/settings.store';
import { EMPTY_SEARCH_FORM, type SearchFormState, toSearchQuery } from '../search/search-form';
import { SearchPanelComponent } from '../search/search-panel.component';
import { SearchStatusComponent } from '../search/search-status.component';
import { FileCollectionComponent } from './file-collection.component';

/** Library search (filters, search modes, file list) where a click selects a file. */
@Component({
  selector: 'ac-file-search-picker',
  imports: [
    FormsModule,
    ToggleSwitchModule,
    SearchPanelComponent,
    SearchStatusComponent,
    FileCollectionComponent,
  ],
  providers: [FileSearch],
  template: `
    <div class="picker">
      <aside>
        <ac-search-panel [value]="form()" (valueChange)="form.set($event)" (submitted)="run()" />
      </aside>
      <section>
        <div class="toolbar">
          <ac-search-status [search]="search" />
          <label class="select-all">
            <span>Select all</span>
            <p-toggleswitch
              [ngModel]="allSelected()"
              (ngModelChange)="toggleAll($event)"
              [disabled]="selectable().length === 0"
              ariaLabel="Select all"
            />
          </label>
        </div>
        <ac-file-collection
          [paths]="search.results()"
          mode="list"
          clickAction="select"
          [(selection)]="selection"
          [emptyTitle]="search.running() ? 'Searching…' : 'No files'"
        />
      </section>
    </div>
  `,
  styles: `
    .picker {
      display: grid;
      grid-template-columns: 280px minmax(0, 1fr);
      gap: 16px;
      min-height: 60vh;
    }
    aside {
      max-height: 65vh;
      overflow: auto;
    }
    section {
      display: flex;
      flex-direction: column;
      gap: 10px;
      max-height: 65vh;
      overflow: auto;
    }
    .toolbar {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .toolbar > ac-search-status {
      flex: 1;
      min-width: 0;
    }
    .select-all {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-left: auto;
      white-space: nowrap;
      cursor: pointer;
    }
    @media (max-width: 760px) {
      .picker {
        grid-template-columns: 1fr;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class FileSearchPickerComponent {
  protected readonly search = inject(FileSearch);
  private readonly settings = inject(SettingsStore);

  /** Searches only while shown (an open dialog, the active tab). */
  readonly active = input(true);
  /** Paths that cannot be picked (e.g. the current file). */
  readonly exclude = input<readonly string[]>([]);
  /** Selected paths (two-way). */
  readonly selection = model<readonly string[]>([]);

  protected readonly form = signal<SearchFormState>({
    ...EMPTY_SEARCH_FORM,
    range: 'all',
    mode: 0,
  });
  /** Result paths that can be picked (results minus excluded). */
  protected readonly selectable = computed(() => {
    const excluded = new Set(this.exclude());
    return this.search.results().filter((path) => !excluded.has(path));
  });
  /** True when every selectable result is selected. */
  protected readonly allSelected = computed(() => {
    const paths = this.selectable();
    const selected = new Set(this.selection());
    return paths.length > 0 && paths.every((path) => selected.has(path));
  });

  /** Search when shown and when filters change. */
  constructor() {
    effect(() => {
      this.form();
      if (this.active()) {
        untracked(() => void this.run());
      }
    });
  }

  /** Run the search. */
  protected async run(): Promise<void> {
    const query = toSearchQuery(this.form(), {
      today: new Date(),
      defaultDays: this.settings.get('search_default_timeframe_days'),
      threshold: this.settings.get('semantic_similarity_threshold'),
    });
    await this.search.run(query);
  }

  /**
   * Select or deselect every selectable result, keeping other selections.
   *
   * @param checked - True to select all, false to clear them.
   */
  protected toggleAll(checked: boolean): void {
    const paths = this.selectable();
    if (checked) {
      this.selection.update((current) => [...new Set([...current, ...paths])]);
      return;
    }
    const removed = new Set(paths);
    this.selection.update((current) => current.filter((path) => !removed.has(path)));
  }
}
