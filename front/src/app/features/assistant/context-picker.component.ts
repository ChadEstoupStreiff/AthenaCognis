import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  inject,
  input,
  model,
  output,
  resource,
  signal,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { DialogModule } from 'primeng/dialog';
import { IconFieldModule } from 'primeng/iconfield';
import { InputIconModule } from 'primeng/inputicon';
import { InputTextModule } from 'primeng/inputtext';
import { SelectButtonModule } from 'primeng/selectbutton';
import type { ContextItem, ContextKind } from '@domain/contracts';
import { ChatApi } from '../../core/chat/chat.api';
import { attachmentKey, CONTEXT_KINDS } from './context-kinds';

const SEARCH_DEBOUNCE_MS = 250;

/** Search tasks, mail, post-its, people or projects and pick some to attach to a message. */
@Component({
  selector: 'ac-context-picker',
  imports: [
    FormsModule,
    ButtonModule,
    CheckboxModule,
    DialogModule,
    IconFieldModule,
    InputIconModule,
    InputTextModule,
    SelectButtonModule,
  ],
  template: `
    <p-dialog
      header="Attach to the message"
      [modal]="true"
      [(visible)]="visible"
      [style]="{ width: 'min(680px, 98vw)' }"
      (onShow)="reset()"
    >
      <div class="filters">
        <p-selectbutton
          [options]="kinds"
          optionLabel="label"
          optionValue="kind"
          [allowEmpty]="false"
          [ngModel]="kind()"
          (ngModelChange)="kind.set($event)"
          size="small"
          ariaLabel="Kind"
        >
          <ng-template #item let-option>
            <i [class]="option.icon" aria-hidden="true"></i> {{ option.label }}
          </ng-template>
        </p-selectbutton>
        <p-iconfield>
          <p-inputicon class="pi pi-search" />
          <input
            pInputText
            [placeholder]="'Search ' + kindLabel().toLowerCase() + '…'"
            [ngModel]="query()"
            (ngModelChange)="search($event)"
            aria-label="Search"
          />
        </p-iconfield>
      </div>
      <div class="list">
        @for (item of results.value() ?? []; track item.kind + item.ref) {
          <label class="row">
            <p-checkbox
              [binary]="true"
              [ngModel]="selected().has(key(item))"
              (ngModelChange)="toggle(item)"
            />
            <span class="main">
              <strong>{{ item.title }}</strong>
              @if (item.subtitle) {
                <small class="ac-muted">{{ item.subtitle }}</small>
              }
            </span>
            @if (item.date) {
              <small class="ac-muted date">{{ item.date }}</small>
            }
          </label>
        } @empty {
          <p class="ac-muted empty">{{ results.isLoading() ? 'Searching…' : 'Nothing found.' }}</p>
        }
      </div>
      <ng-template #footer>
        <p-button
          label="Cancel"
          severity="secondary"
          [text]="true"
          (onClick)="visible.set(false)"
        />
        <p-button
          [label]="'Attach ' + picked().length"
          icon="pi pi-paperclip"
          [disabled]="picked().length === 0"
          (onClick)="attach()"
        />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .filters {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 8px;
    }
    .filters p-iconfield {
      flex: 1;
      min-width: 200px;
    }
    .filters input {
      width: 100%;
    }
    .list {
      display: flex;
      flex-direction: column;
      max-height: 55vh;
      overflow-y: auto;
    }
    .row {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 6px 4px;
      border-bottom: 1px solid var(--ac-panel-border);
      cursor: pointer;
    }
    .main {
      display: flex;
      flex: 1;
      flex-direction: column;
      min-width: 0;
    }
    .main strong,
    .main small {
      overflow: hidden;
      white-space: nowrap;
      text-overflow: ellipsis;
    }
    .date {
      white-space: nowrap;
    }
    .empty {
      padding: 16px 4px;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ContextPickerComponent {
  private readonly chat = inject(ChatApi);
  private timer: ReturnType<typeof setTimeout> | null = null;

  /** Dialog visibility. */
  readonly visible = model(false);
  /** Kind shown when the dialog opens. */
  readonly initialKind = input<ContextKind>('task');
  /** Picked items (several kinds can be picked in one go). */
  readonly chosen = output<ContextItem[]>();

  protected readonly kinds = [...CONTEXT_KINDS];
  protected readonly kind = signal<ContextKind>('task');
  protected readonly query = signal('');
  private readonly debouncedQuery = signal('');
  protected readonly selected = signal<ReadonlyMap<string, ContextItem>>(new Map());
  protected readonly picked = computed(() => [...this.selected().values()]);
  protected readonly kindLabel = computed(
    () => CONTEXT_KINDS.find((meta) => meta.kind === this.kind())?.label ?? '',
  );
  protected readonly results = resource({
    params: () =>
      this.visible() ? { kind: this.kind(), query: this.debouncedQuery() } : undefined,
    loader: ({ params }) => this.chat.searchContext(params.kind, params.query),
  });
  protected readonly key = attachmentKey;

  /** Clear the search when switching kind; stop the debounce timer on destroy. */
  constructor() {
    effect(() => {
      this.kind();
      untracked(() => {
        this.query.set('');
        this.debouncedQuery.set('');
      });
    });
    inject(DestroyRef).onDestroy(() => {
      this.clearTimer();
    });
  }

  /** Start fresh on open, on the requested kind. */
  protected reset(): void {
    this.selected.set(new Map());
    this.kind.set(this.initialKind());
  }

  /**
   * Search after a short pause in typing.
   *
   * @param text - Search text.
   */
  protected search(text: string): void {
    this.query.set(text);
    this.clearTimer();
    this.timer = setTimeout(() => {
      this.debouncedQuery.set(text);
    }, SEARCH_DEBOUNCE_MS);
  }

  /**
   * Pick or unpick an item.
   *
   * @param item - Item.
   */
  protected toggle(item: ContextItem): void {
    this.selected.update((selected) => {
      const next = new Map(selected);
      if (!next.delete(attachmentKey(item))) {
        next.set(attachmentKey(item), item);
      }
      return next;
    });
  }

  /** Hand the picked items over and close. */
  protected attach(): void {
    this.chosen.emit(this.picked());
    this.visible.set(false);
  }

  /** Cancel a pending search. */
  private clearTimer(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
  }
}
