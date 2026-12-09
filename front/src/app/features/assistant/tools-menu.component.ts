import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { TooltipModule } from 'primeng/tooltip';
import { ToolChoices } from '../../core/chat/tool-choices';
import { ToolModePickerComponent } from './tool-mode-picker.component';

/** Composer "Tools" button: a popup of tool cards, each click cycles Disabled → Ask first → Auto. */
@Component({
  selector: 'ac-tools-menu',
  imports: [ButtonModule, DialogModule, TooltipModule, ToolModePickerComponent],
  template: `
    @if (choices.toolsAllowed() && choices.offered().length > 0) {
      <button
        type="button"
        class="toggle"
        [class.on]="choices.picked().length > 0"
        pTooltip="Tools the assistant may use, and which ones ask first"
        aria-label="Tools"
        (click)="open.set(true)"
      >
        <i class="pi pi-wrench" aria-hidden="true"></i>
        <span class="caption">Tools</span>
        <span class="detail">
          <span class="count">{{ choices.picked().length }}</span>
          @if (choices.asked().length > 0) {
            <i class="pi pi-lock" aria-hidden="true"></i>
            <span class="count">{{ choices.asked().length }}</span>
          }
        </span>
      </button>
    }
    <p-dialog
      header="Assistant tools"
      [modal]="true"
      [(visible)]="open"
      [style]="{ width: 'min(960px, 96vw)', maxHeight: '90vh' }"
      [dismissableMask]="true"
      appendTo="body"
    >
      <ac-tool-mode-picker [tools]="choices.offered()" />
      <ng-template #footer>
        <p-button label="Done" size="small" (onClick)="open.set(false)" />
      </ng-template>
    </p-dialog>
  `,
  styleUrl: './tools-menu.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ToolsMenuComponent {
  protected readonly choices = inject(ToolChoices);
  protected readonly open = signal(false);
}
