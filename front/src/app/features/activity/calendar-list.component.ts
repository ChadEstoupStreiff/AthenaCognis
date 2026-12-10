import { ChangeDetectionStrategy, Component, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { AgendaCalendar } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { NEW_CALENDAR, removeCalendar, updateCalendar } from './agenda-calendars';
import { maskLink } from './mask-link';

/** New list of a calendars field; immediate = skip the debounce (toggles, add, remove). */
export interface CalendarsEdit {
  readonly calendars: AgendaCalendar[];
  readonly immediate: boolean;
}

/** Editable list of agendas: name, secret link and privacy toggles per calendar. */
@Component({
  selector: 'ac-calendar-list',
  imports: [FormsModule, ButtonModule, InputTextModule, ToggleSwitchModule],
  template: `
    @for (calendar of calendars(); track $index; let index = $index) {
      <div class="calendar" role="group" [attr.aria-label]="'Calendar ' + (index + 1)">
        <div class="top">
          <input
            pInputText
            class="name"
            placeholder="Name (e.g. Work)"
            [ngModel]="calendar.name"
            (ngModelChange)="edit(index, { name: $event }, false)"
            [attr.aria-label]="'Name of calendar ' + (index + 1)"
          />
          <p-button
            icon="pi pi-trash"
            size="small"
            severity="danger"
            [text]="true"
            (onClick)="remove(index)"
            [ariaLabel]="'Remove calendar ' + (index + 1)"
          />
        </div>
        @if (isHidden(index, calendar)) {
          <div class="masked">
            <code>{{ maskLink(calendar.link) }}</code>
            <p-button
              icon="pi pi-pencil"
              label="Edit"
              size="small"
              [text]="true"
              (onClick)="reveal(index)"
              [ariaLabel]="'Edit link of calendar ' + (index + 1)"
            />
          </div>
        } @else {
          <input
            pInputText
            class="link"
            autocomplete="off"
            placeholder="https://… or webcal://…"
            [ngModel]="calendar.link"
            (ngModelChange)="editLink(index, $event)"
            [attr.aria-label]="'Link of calendar ' + (index + 1)"
          />
        }
        <label class="toggle">
          <p-toggleswitch
            [ngModel]="calendar.skip_all_day"
            (ngModelChange)="edit(index, { skip_all_day: $event }, true)"
            [ariaLabel]="'Skip all-day events of calendar ' + (index + 1)"
          />
          <span>Skip all-day events</span>
        </label>
        <label class="toggle">
          <p-toggleswitch
            [ngModel]="calendar.share_people"
            (ngModelChange)="edit(index, { share_people: $event }, true)"
            [ariaLabel]="'Share attendees, location and notes of calendar ' + (index + 1)"
          />
          <span>Share attendees, location and notes with AI</span>
        </label>
      </div>
    } @empty {
      <small class="ac-muted">No calendar linked.</small>
    }
    <p-button
      icon="pi pi-plus"
      label="Add calendar"
      size="small"
      [outlined]="true"
      (onClick)="add()"
    />
  `,
  styles: `
    :host {
      display: flex;
      flex-direction: column;
      align-items: flex-start;
      gap: 10px;
    }
    .calendar {
      align-self: stretch;
      display: flex;
      flex-direction: column;
      gap: 8px;
      padding: 10px 12px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 10px;
    }
    .top {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .name {
      flex: 1;
      min-width: 0;
    }
    .link {
      width: 100%;
    }
    .masked {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      min-width: 0;
    }
    .masked code {
      min-width: 0;
      overflow-wrap: anywhere;
    }
    .toggle {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: calc(13px * var(--ac-font-scale));
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class CalendarListComponent {
  /** Calendars of the field. */
  readonly calendars = input.required<readonly AgendaCalendar[]>();
  /** Emitted with the whole new list on every change. */
  readonly calendarsChange = output<CalendarsEdit>();

  /** Masks a secret link. */
  protected readonly maskLink = maskLink;

  /** Positions of the calendars whose link is open for editing. */
  private readonly revealed = signal<ReadonlySet<number>>(new Set());

  /**
   * Tell whether a calendar shows its masked link instead of an input.
   *
   * @param index - Position of the calendar.
   * @param calendar - Calendar.
   * @returns True when the link is set and not opened for editing.
   */
  protected isHidden(index: number, calendar: AgendaCalendar): boolean {
    return calendar.link.trim() !== '' && !this.revealed().has(index);
  }

  /**
   * Open the link of a calendar for editing.
   *
   * @param index - Position of the calendar.
   */
  protected reveal(index: number): void {
    this.revealed.update((positions) => new Set(positions).add(index));
  }

  /**
   * Change fields of one calendar.
   *
   * @param index - Position of the calendar.
   * @param change - Fields to set.
   * @param immediate - Save without debounce.
   */
  protected edit(index: number, change: Partial<AgendaCalendar>, immediate: boolean): void {
    this.calendarsChange.emit({
      calendars: updateCalendar(this.calendars(), index, change),
      immediate,
    });
  }

  /**
   * Change the link of a calendar, keeping it open while typed in.
   *
   * @param index - Position of the calendar.
   * @param link - New link.
   */
  protected editLink(index: number, link: string): void {
    this.reveal(index);
    this.edit(index, { link }, false);
  }

  /** Append an empty calendar, its link open for typing. */
  protected add(): void {
    this.reveal(this.calendars().length);
    this.calendarsChange.emit({ calendars: [...this.calendars(), NEW_CALENDAR], immediate: true });
  }

  /**
   * Remove a calendar; every link is masked again (positions shift).
   *
   * @param index - Position of the calendar.
   */
  protected remove(index: number): void {
    this.revealed.set(new Set());
    this.calendarsChange.emit({
      calendars: removeCalendar(this.calendars(), index),
      immediate: true,
    });
  }
}
