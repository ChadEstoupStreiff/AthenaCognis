import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { DialogModule } from 'primeng/dialog';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TooltipModule } from 'primeng/tooltip';
import { APPROVAL_OPTIONS, ToolChoices } from '../../core/chat/tool-choices';

/** Composer "Tools" button: a dialog to pick each tool and its approval (auto or ask first). */
@Component({
  selector: 'ac-tools-menu',
  imports: [
    FormsModule,
    ButtonModule,
    CheckboxModule,
    DialogModule,
    SelectButtonModule,
    TooltipModule,
  ],
  template: `
    @if (choices.toolsAllowed() && choices.offered().length > 0) {
      <button
        type="button"
        class="toggle"
        [class.on]="choices.picked().length > 0"
        pTooltip="Tools the assistant may use, and which ones ask first"
        (click)="open.set(true)"
      >
        <i class="pi pi-wrench" aria-hidden="true"></i> Tools
        <span class="count">{{ choices.picked().length }}</span>
        @if (choices.asked().length > 0) {
          <i class="pi pi-lock" aria-hidden="true"></i>
          <span class="count">{{ choices.asked().length }}</span>
        }
      </button>
    }
    <p-dialog
      header="Assistant tools"
      [modal]="true"
      [(visible)]="open"
      [style]="{ width: 'min(680px, 98vw)' }"
    >
      <p class="ac-muted intro">
        Ticked tools are offered to the assistant. <strong>Ask first</strong>: it says which tool it
        wants to use and with what, and waits for your approval. Saved for every conversation.
      </p>
      @for (group of groups(); track group.title) {
        @if (group.tools.length > 0) {
          <section class="group">
            <div class="head">
              <h4><i [class]="group.icon" aria-hidden="true"></i> {{ group.title }}</h4>
              <span class="bulk">
                <button type="button" (click)="choices.setGroup(group.tools, true)">All</button>
                <button type="button" (click)="choices.setGroup(group.tools, false)">None</button>
              </span>
            </div>
            <small class="ac-muted">{{ group.hint }}</small>
            @for (tool of group.tools; track tool.name) {
              <div class="tool" [class.off]="choices.disabled().has(tool.name)">
                <label class="entry">
                  <p-checkbox
                    [binary]="true"
                    [ngModel]="!choices.disabled().has(tool.name)"
                    (ngModelChange)="choices.setTool(tool.name, $event)"
                  />
                  <span class="text">
                    <code>{{ tool.name }}</code>
                    <small class="ac-muted">{{ tool.description }}</small>
                  </span>
                </label>
                <p-selectbutton
                  [options]="approvalOptions"
                  optionLabel="label"
                  optionValue="value"
                  [allowEmpty]="false"
                  [ngModel]="choices.approval(tool.name)"
                  (ngModelChange)="choices.setApproval(tool.name, $event)"
                  [disabled]="choices.disabled().has(tool.name)"
                  size="small"
                  [ariaLabel]="'Approval of ' + tool.name"
                />
              </div>
            }
          </section>
        }
      }
      <ng-template #footer>
        <p-button label="Done" (onClick)="open.set(false)" />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .toggle {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      margin-left: 4px;
      padding: 4px 10px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 999px;
      background: transparent;
      color: var(--ac-muted);
      font: inherit;
      font-size: calc(12px * var(--ac-font-scale));
      cursor: pointer;
    }
    .toggle.on {
      border-color: var(--p-primary-color);
      background: color-mix(in srgb, var(--p-primary-color) 12%, transparent);
      color: var(--p-primary-color);
    }
    .count {
      opacity: 0.7;
    }
    .intro {
      margin: 0 0 8px;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .group {
      display: flex;
      flex-direction: column;
      gap: 4px;
      margin-top: 12px;
    }
    .head {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
    }
    h4 {
      margin: 0;
      font-size: calc(13px * var(--ac-font-scale));
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--ac-muted);
    }
    .bulk button {
      border: none;
      background: none;
      color: var(--p-primary-color);
      font: inherit;
      font-size: calc(12px * var(--ac-font-scale));
      cursor: pointer;
    }
    .tool {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 8px 0;
      border-bottom: 1px solid var(--ac-panel-border);
    }
    .tool.off .text {
      opacity: 0.55;
    }
    .entry {
      display: flex;
      flex: 1;
      align-items: flex-start;
      gap: 10px;
      min-width: 0;
      cursor: pointer;
    }
    .text {
      display: flex;
      flex-direction: column;
      gap: 2px;
      min-width: 0;
      font-size: calc(13px * var(--ac-font-scale));
    }
    @media (max-width: 600px) {
      .tool {
        flex-direction: column;
        align-items: stretch;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ToolsMenuComponent {
  protected readonly choices = inject(ToolChoices);
  protected readonly open = signal(false);
  protected readonly approvalOptions = [...APPROVAL_OPTIONS];
  protected readonly groups = computed(() => [
    {
      title: 'Search',
      hint: 'Look things up: files, tasks, time, people, mail, conversation context.',
      icon: 'pi pi-search',
      tools: this.choices.searchTools(),
    },
    {
      title: 'Edit actions',
      hint: 'Change things: the conversation context, tasks, time entries, project files.',
      icon: 'pi pi-pencil',
      tools: this.choices.editTools(),
    },
  ]);
}
