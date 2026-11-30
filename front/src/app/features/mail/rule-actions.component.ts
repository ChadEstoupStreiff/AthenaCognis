import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { MailRuleAction, MailRuleActionType } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { MultiSelectModule } from 'primeng/multiselect';
import { SelectModule } from 'primeng/select';
import { TextareaModule } from 'primeng/textarea';
import type { MoveTarget } from './folder-tree';
import { ACTION_TYPES, addableActions, DEFAULT_COOLDOWN_DAYS, newAction } from './rule-model';

const MAX_COOLDOWN_DAYS = 365;

const REPLY_ROWS = 3;

/** Editor of what a rule does: move (or AI pick), auto-reply, forward, trash later. */
@Component({
  selector: 'ac-rule-actions',
  imports: [
    FormsModule,
    ButtonModule,
    InputTextModule,
    MultiSelectModule,
    SelectModule,
    TextareaModule,
  ],
  template: `
    @if (actions().length === 0) {
      <p class="ac-muted empty">
        No action: matching mail is left as it is, and the rules below are skipped.
      </p>
    }
    <ul class="actions">
      @for (action of actions(); track $index; let index = $index) {
        <li>
          <div class="line">
            <strong class="label">{{ labelOf(action.type) }}</strong>
            @switch (action.type) {
              @case ('move') {
                <p-select
                  [options]="targets()"
                  optionLabel="label"
                  optionValue="name"
                  [ngModel]="value(action, 'folder')"
                  (ngModelChange)="patch(index, { folder: $event })"
                  placeholder="Folder"
                  [filter]="true"
                  appendTo="body"
                  size="small"
                  ariaLabel="Target folder"
                />
              }
              @case ('ai_folder') {
                <p-multiselect
                  [options]="targets()"
                  optionLabel="label"
                  optionValue="name"
                  [ngModel]="value(action, 'folders')"
                  (ngModelChange)="patch(index, { folders: $event ?? [] })"
                  placeholder="Among all folders"
                  [filter]="true"
                  appendTo="body"
                  size="small"
                  ariaLabel="Folders the AI picks from"
                />
              }
              @case ('forward') {
                <input
                  pInputText
                  pSize="small"
                  class="wide"
                  type="email"
                  placeholder="name@example.org"
                  [ngModel]="value(action, 'to')"
                  (ngModelChange)="patch(index, { to: $event })"
                  aria-label="Forward to"
                />
              }
              @case ('trash_after') {
                <input
                  pInputText
                  pSize="small"
                  class="number"
                  type="number"
                  min="1"
                  max="365"
                  [ngModel]="value(action, 'days')"
                  (ngModelChange)="patch(index, { days: toDays($event) })"
                  aria-label="Days before the Trash"
                />
                <span class="ac-muted">days</span>
              }
              @case ('reply') {
                <input
                  pInputText
                  pSize="small"
                  class="wide"
                  placeholder="Subject (default: Re: original subject)"
                  [ngModel]="value(action, 'subject')"
                  (ngModelChange)="patch(index, { subject: $event })"
                  aria-label="Reply subject"
                />
                <span class="ac-muted">again after</span>
                <input
                  pInputText
                  pSize="small"
                  class="number"
                  type="number"
                  min="0"
                  max="365"
                  [ngModel]="value(action, 'cooldown_days') ?? 4"
                  (ngModelChange)="patch(index, { cooldown_days: toCooldown($event) })"
                  aria-label="Days before answering the same sender again (0 = every mail)"
                />
                <span class="ac-muted">days</span>
              }
            }
            <p-button
              icon="pi pi-times"
              [text]="true"
              size="small"
              severity="secondary"
              ariaLabel="Remove action"
              (onClick)="removeAt(index)"
            />
          </div>
          @if (action.type === 'reply') {
            <textarea
              pTextarea
              [rows]="replyRows"
              placeholder="Reply text. Never sent to mailing lists or robots; 0 days answers every mail."
              [ngModel]="value(action, 'body')"
              (ngModelChange)="patch(index, { body: $event })"
              aria-label="Reply text"
            ></textarea>
          }
        </li>
      }
    </ul>
    <p-select
      [options]="addable()"
      optionLabel="label"
      optionValue="type"
      [ngModel]="null"
      (ngModelChange)="add($event)"
      placeholder="+ Action"
      appendTo="body"
      size="small"
      ariaLabel="Add action"
    />
  `,
  styles: `
    .empty {
      margin: 0 0 6px;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .actions {
      display: flex;
      flex-direction: column;
      gap: 6px;
      margin: 0 0 6px;
      padding: 0;
      list-style: none;
    }
    li {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .line {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .label {
      min-width: 150px;
      font-weight: 500;
    }
    .wide {
      flex: 1 1 220px;
      min-width: 160px;
    }
    .number {
      width: 80px;
    }
    textarea {
      width: 100%;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RuleActionsComponent {
  /** Actions edited. */
  readonly actions = input.required<readonly MailRuleAction[]>();
  /** Folders of the rule's account. */
  readonly targets = input.required<MoveTarget[]>();
  /** New action list after an edit. */
  readonly actionsChange = output<MailRuleAction[]>();

  protected readonly replyRows = REPLY_ROWS;
  /** Action types still addable (one move or AI pick per rule). */
  protected readonly addable = computed(() => addableActions(this.actions()));

  /**
   * Label of an action type.
   *
   * @param type - Type.
   * @returns Label.
   */
  protected labelOf(type: MailRuleActionType): string {
    return ACTION_TYPES.find((entry) => entry.type === type)?.label ?? type;
  }

  /**
   * Read a field of an action (each type has its own fields).
   *
   * @param action - Action.
   * @param key - Field name.
   * @returns Value, null when absent.
   */
  protected value(action: MailRuleAction, key: string): unknown {
    return (action as Readonly<Record<string, unknown>>)[key] ?? null;
  }

  /**
   * Change fields of one action.
   *
   * @param index - Action position.
   * @param change - Fields to set.
   */
  protected patch(index: number, change: Readonly<Record<string, unknown>>): void {
    this.actionsChange.emit(
      this.actions().map((action, position) =>
        position === index ? { ...action, ...change } : action,
      ),
    );
  }

  /**
   * Remove one action.
   *
   * @param index - Action position.
   */
  protected removeAt(index: number): void {
    this.actionsChange.emit(this.actions().filter((_, position) => position !== index));
  }

  /**
   * Append an action of a type (a move defaults to the first folder).
   *
   * @param type - Type picked, null when the select was cleared.
   */
  protected add(type: MailRuleActionType | null): void {
    if (type !== null) {
      const action = newAction(type, this.targets()[0]?.name ?? '');
      this.actionsChange.emit([...this.actions(), action]);
    }
  }

  /**
   * Cooldown typed, 0 to 365 days.
   *
   * @param value - Input value.
   * @returns Whole days.
   */
  protected toCooldown(value: unknown): number {
    const days = Math.round(Number(value));
    return Number.isFinite(days)
      ? Math.min(MAX_COOLDOWN_DAYS, Math.max(0, days))
      : DEFAULT_COOLDOWN_DAYS;
  }

  /**
   * Day count typed, at least 1.
   *
   * @param value - Input value.
   * @returns Whole days.
   */
  protected toDays(value: unknown): number {
    const days = Math.round(Number(value));
    return Number.isFinite(days) && days >= 1 ? days : 1;
  }
}
