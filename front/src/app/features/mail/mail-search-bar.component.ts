import { DOCUMENT } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  linkedSignal,
  model,
  resource,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { MailApi } from '../../core/mail/mail.api';
import { latestValue } from '../../core/state/latest-value';
import {
  pushSearchHistory,
  readSearchHistory,
  writeSearchHistory,
} from '../../shared/search/search-history';
import { avatarColorsOf, initialsOf } from './mail-model';
import {
  commitDraft,
  composeQuery,
  parseSearch,
  type SearchOperator,
  splitDraft,
} from './mail-search-query';
import {
  type AddressContext,
  addressContext,
  addressSuggestions,
  localSuggestions,
  MAX_SUGGESTIONS,
  type SearchSuggestion,
} from './mail-search-suggest';

/** Search history key (shared with the former history dropdown). */
const HISTORY_KEY = 'mail';
const ADDRESS_DEBOUNCE_MS = 150;
const DROPDOWN_GAP_PX = 4;
/** Operators whose value is an address (pill shows an avatar). */
const ADDRESS_OPERATORS = new Set(['from', 'to', 'cc']);

/** Initials avatar. */
interface Avatar {
  readonly initials: string;
  readonly background: string;
  readonly color: string;
}

/** Screen box of the dropdown. */
interface DropdownBox {
  readonly top: number;
  readonly left: number;
  readonly width: number;
}

/**
 * Row selected by default: completions of an operator value, none for free text.
 *
 * @param suggestions - Rows.
 * @returns Index, -1 for none.
 */
function defaultActive(suggestions: readonly SearchSuggestion[]): number {
  const first = suggestions[0];
  return first !== undefined && (first.kind === 'address' || first.kind === 'value') ? 0 : -1;
}

/**
 * Next highlighted row; -1 (no row) sits between the last and the first one.
 *
 * @param index - Current row, -1 for none.
 * @param step - +1 down, -1 up.
 * @param count - Rows.
 * @returns New row, -1 for none.
 */
export function cycleIndex(index: number, step: number, count: number): number {
  const next = index + step;
  if (next < -1) {
    return count - 1;
  }
  return next >= count ? -1 : next;
}

/**
 * Initials avatar of a name or address.
 *
 * @param name - Name or address.
 * @returns Initials and colors.
 */
function avatarOf(name: string): Avatar {
  return { initials: initialsOf(name), ...avatarColorsOf(name) };
}

/** Mail search input: finished operators become inline pills, with completion suggestions. */
@Component({
  selector: 'ac-mail-search-bar',
  templateUrl: './mail-search-bar.component.html',
  styleUrl: './mail-search-bar.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MailSearchBarComponent {
  /** Whole query (pills then free text), as parsed by the mail list. */
  readonly query = model('');

  private readonly mail = inject(MailApi);
  private readonly document = inject(DOCUMENT);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly input = viewChild.required<ElementRef<HTMLInputElement>>('input');

  protected readonly pills = signal<readonly SearchOperator[]>([]);
  protected readonly draft = signal('');
  protected readonly focused = signal(false);
  private readonly dismissed = signal(false);
  private readonly history = signal<readonly string[]>(readSearchHistory(HISTORY_KEY));
  protected readonly box = signal<DropdownBox>({ top: 0, left: 0, width: 0 });
  private lastEmitted = '';

  private readonly word = computed(() => splitDraft(this.draft()).word);
  private readonly addressQuery = signal<AddressContext | null>(null);
  private readonly addresses = resource({
    params: () => this.addressQuery() ?? undefined,
    loader: ({ params }) => this.mail.suggestAddresses(params.value),
  });
  private readonly latestAddresses = latestValue(this.addresses, []);

  protected readonly suggestions = computed<readonly SearchSuggestion[]>(() => {
    const context = addressContext(this.word());
    if (context !== null) {
      return addressSuggestions(context, this.latestAddresses()).slice(0, MAX_SUGGESTIONS);
    }
    const query = composeQuery(this.pills(), this.draft());
    return localSuggestions(this.word(), this.draft(), query, this.history(), new Date());
  });
  protected readonly active = linkedSignal(() => defaultActive(this.suggestions()));
  protected readonly open = computed(
    () => this.focused() && !this.dismissed() && this.suggestions().length > 0,
  );
  protected readonly isEmpty = computed(
    () => this.pills().length === 0 && this.draft().trim() === '',
  );

  /** Follow outside query changes, debounce address lookups, keep the dropdown placed. */
  constructor() {
    effect(() => {
      const query = this.query();
      untracked(() => {
        this.adoptQuery(query);
      });
    });
    effect((onCleanup) => {
      const context = addressContext(this.word());
      const timer = setTimeout(() => {
        this.addressQuery.set(context);
      }, ADDRESS_DEBOUNCE_MS);
      onCleanup(() => {
        clearTimeout(timer);
      });
    });
    this.followViewport();
  }

  /**
   * Avatar of an address pill.
   *
   * @param pill - Pill.
   * @returns Initials and colors, null for other operators.
   */
  protected pillAvatar(pill: SearchOperator): Avatar | null {
    return ADDRESS_OPERATORS.has(pill.name) ? avatarOf(pill.value) : null;
  }

  /**
   * Avatar of a suggestion row.
   *
   * @param name - Name or address.
   * @returns Initials and colors.
   */
  protected rowAvatar(name: string): Avatar {
    return avatarOf(name);
  }

  /**
   * Take typed text, turning finished operators into pills.
   *
   * @param value - Input text.
   */
  protected onInput(value: string): void {
    const committed = commitDraft(value);
    if (committed.operators.length > 0) {
      this.pills.update((pills) => [...pills, ...committed.operators]);
    }
    this.setDraft(committed.text);
    this.dismissed.set(false);
    this.place();
    this.emit();
  }

  /**
   * Keyboard: move in the dropdown, pick, close, or edit the last pill.
   *
   * @param event - Key event.
   */
  protected onKeydown(event: KeyboardEvent): void {
    this.keyHandlers[event.key]?.(event);
  }

  /** Key handlers of the input, by key name. */
  private readonly keyHandlers: Readonly<Record<string, (event: KeyboardEvent) => void>> = {
    ArrowDown: (event) => {
      this.move(event, 1);
    },
    ArrowUp: (event) => {
      this.move(event, -1);
    },
    Enter: (event) => {
      this.onEnter(event);
    },
    Tab: (event) => {
      this.onTab(event);
    },
    Escape: () => {
      this.dismissed.set(true);
    },
    Backspace: (event) => {
      this.onBackspace(event);
    },
  };

  /**
   * Apply a suggestion.
   *
   * @param suggestion - Row picked.
   */
  protected pick(suggestion: SearchSuggestion): void {
    if (suggestion.kind === 'history') {
      this.adoptQuery(suggestion.insert, true);
      this.remember();
      this.dismissed.set(true);
      this.emit();
      return;
    }
    const { head } = splitDraft(this.draft());
    const operators = suggestion.commits ? parseSearch(suggestion.insert).operators : [];
    if (operators.length > 0) {
      this.pills.update((pills) => [...pills, ...operators]);
      this.setDraft(head);
    } else {
      this.setDraft(`${head}${suggestion.insert}`);
    }
    this.dismissed.set(false);
    this.input().nativeElement.focus();
    this.emit();
  }

  /**
   * Remove one pill.
   *
   * @param index - Pill position.
   */
  protected removePill(index: number): void {
    this.pills.update((pills) => pills.filter((_, position) => position !== index));
    this.input().nativeElement.focus();
    this.emit();
  }

  /** Empty the search. */
  protected clear(): void {
    this.pills.set([]);
    this.setDraft('');
    this.input().nativeElement.focus();
    this.emit();
  }

  /** Focus: show suggestions under the bar. */
  protected onFocus(): void {
    this.history.set(readSearchHistory(HISTORY_KEY));
    this.focused.set(true);
    this.dismissed.set(false);
    this.place();
  }

  /** Blur: hide suggestions and remember the search. */
  protected onBlur(): void {
    this.focused.set(false);
    this.remember();
  }

  /** Clicks on the bar's empty space focus the input. */
  protected focusInput(): void {
    this.input().nativeElement.focus();
  }

  /**
   * Show an outside query: its operators as pills, the rest in the input.
   *
   * @param query - Query.
   * @param force - Apply even when it is the query last sent.
   */
  private adoptQuery(query: string, force = false): void {
    if (!force && query === this.lastEmitted) {
      return;
    }
    const parsed = parseSearch(query);
    this.pills.set(parsed.operators);
    this.setDraft(parsed.text);
    this.lastEmitted = query;
  }

  /**
   * Set the input text (the DOM follows when it differs).
   *
   * @param text - Text.
   */
  private setDraft(text: string): void {
    this.draft.set(text);
    const element = this.input().nativeElement;
    if (element.value !== text) {
      element.value = text;
    }
  }

  /** Send the composed query to the list. */
  private emit(): void {
    const query = composeQuery(this.pills(), this.draft());
    if (query === this.lastEmitted) {
      return;
    }
    this.lastEmitted = query;
    this.query.set(query);
  }

  /**
   * Move the highlighted row.
   *
   * @param event - Key event (default scrolling prevented).
   * @param step - +1 down, -1 up.
   */
  private move(event: KeyboardEvent, step: number): void {
    if (!this.open()) {
      return;
    }
    event.preventDefault();
    const count = this.suggestions().length;
    this.active.update((index) => cycleIndex(index, step, count));
  }

  /**
   * Enter: pick the highlighted row, or finish the typed operators and search.
   *
   * @param event - Key event.
   */
  private onEnter(event: KeyboardEvent): void {
    event.preventDefault();
    if (this.open() && this.active() >= 0) {
      this.pickActive();
      return;
    }
    const parsed = parseSearch(this.draft());
    if (parsed.operators.length > 0) {
      this.pills.update((pills) => [...pills, ...parsed.operators]);
      this.setDraft(parsed.text);
    }
    this.remember();
    this.dismissed.set(true);
    this.emit();
  }

  /**
   * Tab: complete with the highlighted row (focus moves on otherwise).
   *
   * @param event - Key event.
   */
  private onTab(event: KeyboardEvent): void {
    if (this.open() && this.active() >= 0) {
      event.preventDefault();
      this.pickActive();
    }
  }

  /**
   * Backspace in an empty input: edit the last pill.
   *
   * @param event - Key event.
   */
  private onBackspace(event: KeyboardEvent): void {
    if (this.draft() === '' && this.pills().length > 0) {
      event.preventDefault();
      this.editLastPill();
    }
  }

  /** Apply the highlighted row. */
  private pickActive(): void {
    const suggestion = this.suggestions()[this.active()];
    if (suggestion !== undefined) {
      this.pick(suggestion);
    }
  }

  /** Put the last pill back into the input for editing. */
  private editLastPill(): void {
    const last = this.pills().at(-1);
    if (last === undefined) {
      return;
    }
    this.pills.update((pills) => pills.slice(0, -1));
    this.setDraft(last.token);
    this.emit();
  }

  /** Add the current query to the search history. */
  private remember(): void {
    const query = composeQuery(this.pills(), this.draft());
    if (query === '') {
      return;
    }
    const history = pushSearchHistory(readSearchHistory(HISTORY_KEY), query);
    writeSearchHistory(HISTORY_KEY, history);
    this.history.set(history);
  }

  /** Place the dropdown under the bar (fixed: never clipped by scrolling panes). */
  private place(): void {
    const rect = this.host.getBoundingClientRect();
    this.box.set({ top: rect.bottom + DROPDOWN_GAP_PX, left: rect.left, width: rect.width });
  }

  /** Re-place the dropdown on scroll and resize while focused. */
  private followViewport(): void {
    const view = this.document.defaultView;
    const reposition = (): void => {
      if (this.focused()) {
        this.place();
      }
    };
    view?.addEventListener('scroll', reposition, true);
    view?.addEventListener('resize', reposition);
    inject(DestroyRef).onDestroy(() => {
      view?.removeEventListener('scroll', reposition, true);
      view?.removeEventListener('resize', reposition);
    });
  }
}
