import { DOCUMENT } from '@angular/common';
import { DestroyRef, Directive, ElementRef, inject, input } from '@angular/core';
import {
  matchSearchHistory,
  pushSearchHistory,
  readSearchHistory,
  writeSearchHistory,
} from './search-history';

const LIST_GAP_PX = 4;
let nextListId = 0;

/**
 * Remembers the last searches of an input and suggests them in a dropdown.
 *
 * Queries are recorded on Enter, on blur and when picked. Picking an entry
 * fills the input (ngModel follows) and submits the enclosing form, if any.
 */
@Directive({
  selector: 'input[acSearchHistory]',
  host: {
    role: 'combobox',
    'aria-autocomplete': 'list',
    'aria-expanded': 'false',
    '(focus)': 'open()',
    '(input)': 'open()',
    '(blur)': 'onBlur()',
    '(keydown)': 'onKey($event)',
  },
})
export class SearchHistoryDirective {
  /** Storage key, one per search bar. */
  readonly acSearchHistory = input.required<string>();

  private readonly document = inject(DOCUMENT);
  private readonly input = inject<ElementRef<HTMLInputElement>>(ElementRef).nativeElement;
  private readonly listId = `ac-search-history-${String(nextListId++)}`;
  private list: HTMLUListElement | null = null;
  private entries: string[] = [];
  private active = -1;
  private readonly reposition = (): void => {
    this.place();
  };

  /** Remove the dropdown with the host. */
  constructor() {
    inject(DestroyRef).onDestroy(() => {
      this.close();
    });
  }

  /** Show the entries matching the current value. */
  protected open(): void {
    this.entries = matchSearchHistory(readSearchHistory(this.acSearchHistory()), this.input.value);
    this.active = -1;
    if (this.entries.length === 0) {
      this.close();
      return;
    }
    this.render();
  }

  /** Record the value and hide the dropdown. */
  protected onBlur(): void {
    this.record(this.input.value);
    this.close();
  }

  /**
   * Navigate, pick or dismiss with the keyboard.
   *
   * @param event - Key pressed in the input.
   */
  protected onKey(event: KeyboardEvent): void {
    const isOpen = this.list !== null;
    if (event.key === 'Enter') {
      const chosen = isOpen ? this.entries.at(this.active) : undefined;
      if (this.active >= 0 && chosen !== undefined) {
        event.preventDefault();
        this.pick(chosen);
        return;
      }
      this.record(this.input.value);
      this.close();
      return;
    }
    if (!isOpen) {
      return;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      this.setActive((this.active + step + this.entries.length) % this.entries.length);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      this.close();
    }
  }

  /**
   * Fill the input with an entry and run the search.
   *
   * @param query - Chosen entry.
   */
  private pick(query: string): void {
    this.input.value = query;
    this.input.dispatchEvent(new Event('input', { bubbles: true }));
    this.record(query);
    this.close();
    this.input.form?.requestSubmit();
  }

  /**
   * Add a query to the stored history.
   *
   * @param query - Query to record.
   */
  private record(query: string): void {
    const key = this.acSearchHistory();
    writeSearchHistory(key, pushSearchHistory(readSearchHistory(key), query));
  }

  /**
   * Delete an entry from the stored history.
   *
   * @param query - Entry to forget.
   */
  private forget(query: string): void {
    const key = this.acSearchHistory();
    writeSearchHistory(
      key,
      readSearchHistory(key).filter((entry) => entry !== query),
    );
    this.open();
  }

  /**
   * Highlight an entry.
   *
   * @param index - Entry index, -1 for none.
   */
  private setActive(index: number): void {
    this.active = index;
    this.list?.querySelectorAll('li').forEach((item, itemIndex) => {
      item.classList.toggle('active', itemIndex === index);
      item.setAttribute('aria-selected', String(itemIndex === index));
    });
    this.input.setAttribute(
      'aria-activedescendant',
      index >= 0 ? `${this.listId}-${String(index)}` : '',
    );
  }

  /** Build (or rebuild) the dropdown under the input. */
  private render(): void {
    if (this.list === null) {
      this.list = this.document.createElement('ul');
      this.list.id = this.listId;
      this.list.className = 'ac-search-history';
      this.list.setAttribute('role', 'listbox');
      this.list.addEventListener('mousedown', (event) => {
        event.preventDefault();
      });
      this.document.body.appendChild(this.list);
      this.document.defaultView?.addEventListener('scroll', this.reposition, true);
      this.document.defaultView?.addEventListener('resize', this.reposition);
    }
    this.list.replaceChildren(...this.entries.map((entry, index) => this.renderItem(entry, index)));
    this.input.setAttribute('aria-expanded', 'true');
    this.input.setAttribute('aria-controls', this.listId);
    this.place();
  }

  /**
   * One dropdown row: clock icon, query and a remove button.
   *
   * @param entry - Stored query.
   * @param index - Row index.
   * @returns List item element.
   */
  private renderItem(entry: string, index: number): HTMLLIElement {
    const item = this.document.createElement('li');
    item.id = `${this.listId}-${String(index)}`;
    item.setAttribute('role', 'option');
    item.setAttribute('aria-selected', 'false');
    const icon = this.document.createElement('i');
    icon.className = 'pi pi-history';
    icon.setAttribute('aria-hidden', 'true');
    const label = this.document.createElement('span');
    label.className = 'label';
    label.textContent = entry;
    const remove = this.document.createElement('button');
    remove.type = 'button';
    remove.className = 'remove pi pi-times';
    remove.setAttribute('aria-label', `Remove “${entry}” from history`);
    remove.addEventListener('click', (event) => {
      event.stopPropagation();
      this.forget(entry);
    });
    item.append(icon, label, remove);
    item.addEventListener('click', () => {
      this.pick(entry);
    });
    item.addEventListener('mouseenter', () => {
      this.setActive(index);
    });
    return item;
  }

  /** Align the dropdown with the input. */
  private place(): void {
    if (this.list === null) {
      return;
    }
    const rect = this.input.getBoundingClientRect();
    this.list.style.top = `${String(rect.bottom + LIST_GAP_PX)}px`;
    this.list.style.left = `${String(rect.left)}px`;
    this.list.style.width = `${String(rect.width)}px`;
  }

  /** Remove the dropdown. */
  private close(): void {
    this.active = -1;
    this.input.setAttribute('aria-expanded', 'false');
    this.input.removeAttribute('aria-activedescendant');
    if (this.list === null) {
      return;
    }
    this.list.remove();
    this.list = null;
    this.document.defaultView?.removeEventListener('scroll', this.reposition, true);
    this.document.defaultView?.removeEventListener('resize', this.reposition);
  }
}
