import { ChangeDetectionStrategy, Component, computed, model } from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { TooltipModule } from 'primeng/tooltip';
import {
  categoryPicked,
  DIGEST_PART_CATEGORIES,
  DIGEST_PARTS,
  type DigestPartCategory,
  orderParts,
  toggleCategory,
  toggleEveryPart,
  togglePart,
} from '../digest-parts';

/** Popup picking the parts of the morning digest: one box per part, sorted in categories. */
@Component({
  selector: 'ac-digest-part-picker',
  imports: [ButtonModule, DialogModule, TooltipModule],
  template: `
    <p-dialog
      header="Content of the morning digest"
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
          [class.selected]="everyPart()"
          [attr.aria-pressed]="everyPart()"
          (click)="pickAll()"
        >
          <i class="pi pi-globe" aria-hidden="true"></i>
          <span class="text">
            <strong>Every part</strong>
            <small>Everything below, in this order.</small>
          </span>
        </button>
        @for (category of categories; track category.label) {
          <div class="category">
            <h4><i [class]="category.icon" aria-hidden="true"></i>{{ category.label }}</h4>
            <p-button
              [label]="isCategoryOn(category) ? 'Unpick all' : 'Pick all'"
              size="small"
              severity="secondary"
              [text]="true"
              (onClick)="pickCategory(category)"
            />
          </div>
          <div class="boxes">
            @for (part of category.parts; track part.key) {
              <button
                type="button"
                class="box"
                [class.selected]="isOn(part.key)"
                [attr.aria-pressed]="isOn(part.key)"
                [pTooltip]="part.caption"
                tooltipPosition="top"
                [showDelay]="300"
                (click)="pickPart(part.key)"
              >
                <i [class]="part.icon" aria-hidden="true"></i>
                <span class="text">
                  <strong>{{ part.label }}</strong>
                  <small>{{ part.caption }}</small>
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
export class DigestPartPickerComponent {
  readonly visible = model(false);
  /** Picked part keys, in display order. */
  readonly selection = model<readonly string[]>([]);
  protected readonly categories = DIGEST_PART_CATEGORIES;
  protected readonly everyPart = computed(
    () => orderParts(this.selection()).length === DIGEST_PARTS.length,
  );

  /** Pick or unpick every part. */
  protected pickAll(): void {
    this.selection.update(toggleEveryPart);
  }

  /**
   * Pick or unpick one part.
   *
   * @param key - Part key.
   */
  protected pickPart(key: string): void {
    this.selection.update((selection) => togglePart(selection, key));
  }

  /**
   * Pick or unpick a whole category.
   *
   * @param category - Category.
   */
  protected pickCategory(category: DigestPartCategory): void {
    this.selection.update((selection) => toggleCategory(selection, category));
  }

  /**
   * Tell whether a part is picked.
   *
   * @param key - Part key.
   * @returns True when picked.
   */
  protected isOn(key: string): boolean {
    return this.selection().includes(key);
  }

  /**
   * Tell whether a whole category is picked.
   *
   * @param category - Category.
   * @returns True when all its parts are picked.
   */
  protected isCategoryOn(category: DigestPartCategory): boolean {
    return categoryPicked(this.selection(), category);
  }
}
