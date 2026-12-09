import { ChangeDetectionStrategy, Component, computed, inject, model } from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { TooltipModule } from 'primeng/tooltip';
import { NotificationCatalogStore } from '../notification-catalog.store';
import {
  coveredByWildcard,
  type EventSection,
  eventSections,
  sectionSelected,
  toggleAll,
  toggleEvent,
  toggleSection,
} from '../notification-events';
import { ALL_EVENTS } from '../notifications';

/** Popup picking the events of a route: one box per event, sorted in categories. */
@Component({
  selector: 'ac-notification-event-picker',
  imports: [ButtonModule, DialogModule, TooltipModule],
  template: `
    <p-dialog
      header="Events of the route"
      [modal]="true"
      [(visible)]="visible"
      [style]="{ width: 'min(960px, 96vw)', maxHeight: '90vh' }"
      [dismissableMask]="true"
      appendTo="body"
    >
      <div class="picker">
        <button
          type="button"
          class="box every"
          [class.selected]="everyEvent()"
          [attr.aria-pressed]="everyEvent()"
          (click)="pickAll()"
        >
          <i class="pi pi-globe" aria-hidden="true"></i>
          <span class="text">
            <strong>Every event</strong>
            <small>Anything the app sends, now and later.</small>
          </span>
        </button>
        @for (section of sections(); track section.category.label) {
          <div class="category">
            <h4>
              <i [class]="section.category.icon" aria-hidden="true"></i>{{ section.category.label }}
            </h4>
            <p-button
              [label]="isSectionOn(section) ? 'Unpick all' : 'Pick all'"
              size="small"
              severity="secondary"
              [text]="true"
              [disabled]="everyEvent()"
              (onClick)="pickSection(section)"
            />
          </div>
          <div class="boxes">
            @for (box of section.boxes; track box.key) {
              <button
                type="button"
                class="box"
                [class.selected]="isOn(box.key)"
                [disabled]="isCovered(box.key)"
                [attr.aria-pressed]="isOn(box.key)"
                [pTooltip]="box.caption + ' (' + box.key + ')'"
                tooltipPosition="top"
                [showDelay]="300"
                (click)="pickEvent(box.key)"
              >
                <i [class]="box.icon" aria-hidden="true"></i>
                <span class="text">
                  <strong>{{ box.label }}</strong>
                  <small>{{ box.caption }}</small>
                </span>
              </button>
            }
          </div>
        }
      </div>
      <ng-template #footer>
        <p-button label="Done" size="small" (onClick)="visible.set(false)" />
      </ng-template>
    </p-dialog>
  `,
  styleUrl: './picker-boxes.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotificationEventPickerComponent {
  private readonly catalog = inject(NotificationCatalogStore);
  readonly visible = model(false);
  /** Picked keys, `group.*` wildcards or `*`. */
  readonly selection = model<readonly string[]>([]);
  protected readonly sections = computed(() => eventSections(this.catalog.events()));
  protected readonly everyEvent = computed(() => this.selection().includes(ALL_EVENTS));

  /** Pick or unpick every event. */
  protected pickAll(): void {
    this.selection.update(toggleAll);
  }

  /**
   * Pick or unpick one event.
   *
   * @param key - Event key.
   */
  protected pickEvent(key: string): void {
    this.selection.update((selection) => toggleEvent(selection, key));
  }

  /**
   * Pick or unpick a whole category.
   *
   * @param section - Section.
   */
  protected pickSection(section: EventSection): void {
    this.selection.update((selection) => toggleSection(selection, section));
  }

  /**
   * Tell whether an event box shows as picked.
   *
   * @param key - Event key.
   * @returns True when picked alone or through a wildcard.
   */
  protected isOn(key: string): boolean {
    return this.selection().includes(key) || this.isCovered(key);
  }

  /**
   * Tell whether a wildcard already picks an event.
   *
   * @param key - Event key.
   * @returns True when `*` or its category is picked.
   */
  protected isCovered(key: string): boolean {
    return coveredByWildcard(this.selection(), key);
  }

  /**
   * Tell whether a whole category is picked.
   *
   * @param section - Section.
   * @returns True when every wildcard of it is picked.
   */
  protected isSectionOn(section: EventSection): boolean {
    return sectionSelected(this.selection(), section);
  }
}
