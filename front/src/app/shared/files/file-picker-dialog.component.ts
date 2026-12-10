import { ChangeDetectionStrategy, Component, input, model, output, signal } from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { FileSearchPickerComponent } from './file-search-picker.component';

/** Search and pick files (links, contacts, projects). */
@Component({
  selector: 'ac-file-picker-dialog',
  imports: [ButtonModule, DialogModule, FileSearchPickerComponent],
  template: `
    <p-dialog
      [header]="title()"
      [modal]="true"
      [(visible)]="visible"
      [style]="{ width: 'min(1100px, 98vw)' }"
      [maximizable]="true"
    >
      <ac-file-search-picker [active]="visible()" [exclude]="exclude()" [(selection)]="selection" />
      <ng-template #footer>
        <span class="ac-muted count">{{ selection().length }} selected</span>
        <p-button
          label="Cancel"
          severity="secondary"
          [text]="true"
          (onClick)="visible.set(false)"
        />
        <p-button
          [label]="confirmLabel()"
          icon="pi pi-check"
          [disabled]="selection().length === 0"
          (onClick)="confirm()"
        />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .count {
      margin-right: auto;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class FilePickerDialogComponent {
  /** Visibility (two-way). */
  readonly visible = model(false);
  /** Dialog title. */
  readonly title = input('Choose files');
  /** Confirm button label. */
  readonly confirmLabel = input('Add');
  /** Paths hidden from the results (e.g. the current file). */
  readonly exclude = input<readonly string[]>([]);
  /** Emits the chosen paths. */
  readonly picked = output<readonly string[]>();

  protected readonly selection = signal<readonly string[]>([]);

  /** Emit the selection and close. */
  protected confirm(): void {
    const excluded = new Set(this.exclude());
    this.picked.emit(this.selection().filter((path) => !excluded.has(path)));
    this.selection.set([]);
    this.visible.set(false);
  }
}
