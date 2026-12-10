import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import type {
  MailSender,
  MailCondition,
  MailConditionGroup,
  MailConditionNode,
  MailConditionType,
} from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { InputTextModule } from 'primeng/inputtext';
import { MultiSelectModule } from 'primeng/multiselect';
import { SelectModule } from 'primeng/select';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TextareaModule } from 'primeng/textarea';
import { TooltipModule } from 'primeng/tooltip';
import {
  CONDITION_TYPES,
  isGroup,
  MAX_GROUP_DEPTH,
  newCondition,
  type SenderOption,
  senderOptions,
  withItem,
} from './rule-model';

const OP_OPTIONS = [
  { value: 'all', label: 'All' },
  { value: 'any', label: 'Any' },
];
const FIELD_OPTIONS = [
  { value: 'from', label: 'Sender' },
  { value: 'to', label: 'Recipients' },
  { value: 'subject', label: 'Subject' },
  { value: 'body', label: 'Body' },
  { value: 'any', label: 'Anything' },
];
const SENDER_OPTIONS = [
  { value: 'contact', label: 'in People' },
  { value: 'vip', label: 'VIP' },
  { value: 'unknown', label: 'unknown (not in People, not VIP)' },
  { value: 'first', label: 'writing for the first time' },
  { value: 'listed', label: 'one of these addresses' },
];
const ATTACHMENT_OPTIONS = [
  { value: 'any', label: 'any file' },
  { value: 'pdf', label: 'PDF' },
  { value: 'image', label: 'image' },
  { value: 'document', label: 'document (Office, text, CSV)' },
  { value: 'archive', label: 'archive (zip, rar…)' },
];
/** Weekday toggles, Monday first (0 = Monday, as the server counts). */
const DAYS = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];
/** Longest AI condition description the back accepts. */
const AI_DESCRIPTION_MAX_CHARS = 10000;

/** Editor of a group of rule conditions (All / Any), nesting sub-groups. */
@Component({
  selector: 'ac-rule-conditions',
  imports: [
    FormsModule,
    ButtonModule,
    CheckboxModule,
    InputTextModule,
    MultiSelectModule,
    SelectModule,
    SelectButtonModule,
    TextareaModule,
    TooltipModule,
  ],
  template: `
    <div class="group" [class.nested]="depth() > 0">
      <div class="head">
        <p-selectbutton
          [options]="opOptions"
          optionLabel="label"
          optionValue="value"
          [ngModel]="group().op"
          (ngModelChange)="emit({ op: $event })"
          [allowEmpty]="false"
          size="small"
          ariaLabel="All or any"
        />
        <span class="ac-muted">of these match</span>
        <label class="negate" pTooltip="Match when this group does NOT match">
          <p-checkbox
            [binary]="true"
            [ngModel]="!!group().not"
            (ngModelChange)="emit({ not: $event })"
          />
          not
        </label>
        @if (depth() > 0) {
          <p-button
            icon="pi pi-times"
            [text]="true"
            size="small"
            severity="secondary"
            ariaLabel="Remove group"
            (onClick)="remove.emit()"
          />
        }
      </div>
      @for (item of group().items; track $index; let index = $index) {
        @if (asGroup(item); as sub) {
          <ac-rule-conditions
            [group]="sub"
            [depth]="depth() + 1"
            [senders]="senders()"
            (groupChange)="setItem(index, $event)"
            (remove)="setItem(index, null)"
          />
        } @else if (asCondition(item); as condition) {
          <div class="condition">
            <label class="negate" pTooltip="Match when this condition does NOT match">
              <p-checkbox
                [binary]="true"
                [ngModel]="!!condition.not"
                (ngModelChange)="patch(index, { not: $event })"
              />
              not
            </label>
            <p-select
              [options]="conditionTypes"
              optionLabel="label"
              optionValue="type"
              [ngModel]="condition.type"
              (ngModelChange)="retype(index, $event)"
              appendTo="body"
              size="small"
              ariaLabel="Condition"
            />
            @switch (condition.type) {
              @case ('regex') {
                <p-select
                  [options]="fieldOptions"
                  optionLabel="label"
                  optionValue="value"
                  [ngModel]="value(condition, 'field')"
                  (ngModelChange)="patch(index, { field: $event })"
                  appendTo="body"
                  size="small"
                  ariaLabel="Text"
                />
                <input
                  pInputText
                  pSize="small"
                  class="wide mono"
                  placeholder="regex, e.g. @shop\\.com"
                  [ngModel]="value(condition, 'pattern')"
                  (ngModelChange)="patch(index, { pattern: $event })"
                  aria-label="Regex"
                />
              }
              @case ('ai') {
                <textarea
                  pTextarea
                  pSize="small"
                  class="wide ai-description"
                  [rows]="1"
                  [autoResize]="true"
                  [maxlength]="aiDescriptionMaxChars"
                  placeholder="e.g. invoices and receipts from online shops"
                  [ngModel]="value(condition, 'description')"
                  (ngModelChange)="patch(index, { description: $event })"
                  aria-label="Mail description"
                ></textarea>
              }
              @case ('sender') {
                <p-select
                  [options]="senderOptions"
                  optionLabel="label"
                  optionValue="value"
                  [ngModel]="value(condition, 'value')"
                  (ngModelChange)="patch(index, { value: $event })"
                  appendTo="body"
                  size="small"
                  ariaLabel="Sender kind"
                />
                @if (value(condition, 'value') === 'listed') {
                  <p-multiselect
                    class="wide"
                    [options]="optionsFor(condition)"
                    optionLabel="label"
                    optionValue="email"
                    [ngModel]="emailsOf(condition)"
                    (ngModelChange)="patch(index, { emails: $event ?? [] })"
                    display="chip"
                    [filter]="true"
                    filterPlaceholder="Search senders"
                    placeholder="Pick senders"
                    appendTo="body"
                    size="small"
                    ariaLabel="Sender addresses"
                  />
                  <input
                    pInputText
                    pSize="small"
                    class="add-address"
                    type="email"
                    placeholder="+ other address, Enter"
                    (keydown.enter)="addAddress(index, condition, $event)"
                    aria-label="Add a sender address"
                  />
                }
              }
              @case ('attachment') {
                <p-select
                  [options]="attachmentOptions"
                  optionLabel="label"
                  optionValue="value"
                  [ngModel]="value(condition, 'kind')"
                  (ngModelChange)="patch(index, { kind: $event })"
                  appendTo="body"
                  size="small"
                  ariaLabel="Attachment kind"
                />
                <span class="ac-muted">min</span>
                <input
                  pInputText
                  pSize="small"
                  class="number"
                  type="number"
                  min="0"
                  placeholder="0"
                  [ngModel]="value(condition, 'min_kb')"
                  (ngModelChange)="patch(index, { min_kb: toKb($event) })"
                  aria-label="Minimum total size in KB"
                />
                <span class="ac-muted">KB</span>
              }
              @case ('time') {
                <span class="days" role="group" aria-label="Days (none = every day)">
                  @for (letter of days; track $index; let day = $index) {
                    <button
                      type="button"
                      class="day"
                      [class.on]="hasDay(condition, day)"
                      [attr.aria-pressed]="hasDay(condition, day)"
                      (click)="toggleDay(index, condition, day)"
                    >
                      {{ letter }}
                    </button>
                  }
                </span>
                <input
                  pInputText
                  pSize="small"
                  type="time"
                  [ngModel]="value(condition, 'start')"
                  (ngModelChange)="patch(index, { start: $event })"
                  aria-label="From"
                />
                <span class="ac-muted">to</span>
                <input
                  pInputText
                  pSize="small"
                  type="time"
                  [ngModel]="value(condition, 'end')"
                  (ngModelChange)="patch(index, { end: $event })"
                  aria-label="To"
                />
                <span class="ac-muted zone">{{ value(condition, 'tz') }}</span>
              }
              @case ('header') {
                <input
                  pInputText
                  pSize="small"
                  class="header-name"
                  placeholder="List-Id"
                  [ngModel]="value(condition, 'name')"
                  (ngModelChange)="patch(index, { name: $event })"
                  aria-label="Header name"
                />
                <input
                  pInputText
                  pSize="small"
                  class="wide mono"
                  placeholder="regex"
                  [ngModel]="value(condition, 'pattern')"
                  (ngModelChange)="patch(index, { pattern: $event })"
                  aria-label="Header regex"
                />
              }
            }
            <p-button
              icon="pi pi-times"
              [text]="true"
              size="small"
              severity="secondary"
              ariaLabel="Remove condition"
              (onClick)="setItem(index, null)"
            />
          </div>
        }
      }
      @if (group().items.length === 0) {
        <p class="ac-muted empty">
          {{
            depth() === 0
              ? 'No condition: every new mail matches.'
              : 'Empty group: matches every mail.'
          }}
        </p>
      }
      <div class="add">
        <p-select
          [options]="conditionTypes"
          optionLabel="label"
          optionValue="type"
          [ngModel]="null"
          (ngModelChange)="add($event)"
          placeholder="+ Condition"
          appendTo="body"
          size="small"
          ariaLabel="Add condition"
        />
        @if (canNest()) {
          <p-button
            label="Group"
            icon="pi pi-plus"
            [text]="true"
            size="small"
            pTooltip="Add a sub-group with its own All / Any"
            (onClick)="addGroup()"
          />
        }
      </div>
    </div>
  `,
  styles: `
    .group {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .nested {
      padding: 8px 10px;
      border-left: 3px solid var(--p-primary-color);
      border-radius: 6px;
      background: color-mix(in srgb, var(--p-primary-color) 5%, transparent);
    }
    .head,
    .condition,
    .add {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .empty {
      margin: 0;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .negate {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      color: var(--ac-muted);
      font-size: calc(12px * var(--ac-font-scale));
    }
    .wide {
      flex: 1 1 200px;
      min-width: 140px;
    }
    .ai-description {
      resize: vertical;
      max-height: 60vh;
      overflow-y: auto;
    }
    .mono {
      font-family: var(--ac-mono-font, monospace);
    }
    .add-address {
      width: 200px;
    }
    .number {
      width: 80px;
    }
    .header-name {
      width: 130px;
    }
    .zone {
      font-size: calc(11px * var(--ac-font-scale));
    }
    .days {
      display: inline-flex;
      gap: 2px;
    }
    .day {
      width: 24px;
      height: 24px;
      padding: 0;
      border: 1px solid var(--ac-panel-border);
      border-radius: 6px;
      background: none;
      color: inherit;
      font: inherit;
      font-size: calc(11px * var(--ac-font-scale));
      cursor: pointer;
    }
    .day.on {
      border-color: var(--p-primary-color);
      background: var(--p-primary-color);
      color: var(--p-primary-contrast-color);
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RuleConditionsComponent {
  /** Group edited. */
  readonly group = input.required<MailConditionGroup>();
  /** Known senders offered by "sender is one of" pickers. */
  readonly senders = input<readonly Pick<MailSender, 'email' | 'name'>[]>([]);
  /** Nesting level (0 = the rule's root group). */
  readonly depth = input(0);
  /** New group after an edit. */
  readonly groupChange = output<MailConditionGroup>();
  /** Remove this (nested) group. */
  readonly remove = output();

  protected readonly opOptions = OP_OPTIONS;
  protected readonly aiDescriptionMaxChars = AI_DESCRIPTION_MAX_CHARS;
  protected readonly fieldOptions = FIELD_OPTIONS;
  protected readonly senderOptions = SENDER_OPTIONS;
  protected readonly attachmentOptions = ATTACHMENT_OPTIONS;
  protected readonly conditionTypes = [...CONDITION_TYPES];
  protected readonly days = DAYS;
  protected readonly canNest = computed(() => this.depth() < MAX_GROUP_DEPTH - 1);

  /**
   * The item as a group, null for a condition.
   *
   * @param node - Item.
   * @returns Group or null.
   */
  protected asGroup(node: MailConditionNode): MailConditionGroup | null {
    return isGroup(node) ? node : null;
  }

  /**
   * The item as a condition, null for a group.
   *
   * @param node - Item.
   * @returns Condition or null.
   */
  protected asCondition(node: MailConditionNode): MailCondition | null {
    return isGroup(node) ? null : node;
  }

  /**
   * Read a field of a condition (each type has its own fields).
   *
   * @param condition - Condition.
   * @param key - Field name.
   * @returns Value, null when absent.
   */
  protected value(condition: MailCondition, key: string): unknown {
    return (condition as Readonly<Record<string, unknown>>)[key] ?? null;
  }

  /**
   * Addresses picked in a "sender is one of" condition.
   *
   * @param condition - Sender condition.
   * @returns Addresses.
   */
  protected emailsOf(condition: MailCondition): readonly string[] {
    return condition.type === 'sender' ? (condition.emails ?? []) : [];
  }

  /**
   * Addresses the picker offers for a condition (known senders and its own picks).
   *
   * @param condition - Sender condition.
   * @returns Options.
   */
  protected optionsFor(condition: MailCondition): SenderOption[] {
    return senderOptions(this.senders(), this.emailsOf(condition));
  }

  /**
   * Add a typed address to a "sender is one of" condition.
   *
   * @param index - Item position.
   * @param condition - Sender condition.
   * @param event - Enter in the address field (cleared once added).
   */
  protected addAddress(index: number, condition: MailCondition, event: Event): void {
    event.preventDefault();
    const field = event.target as HTMLInputElement;
    const email = field.value.trim();
    if (!email.includes('@') || /\s/.test(email)) {
      return;
    }
    const emails = this.emailsOf(condition);
    if (!emails.some((known) => known.toLowerCase() === email.toLowerCase())) {
      this.patch(index, { emails: [...emails, email] });
    }
    field.value = '';
  }

  /**
   * Emit the group with some of its own fields changed.
   *
   * @param change - Fields to set.
   */
  protected emit(change: Partial<MailConditionGroup>): void {
    this.groupChange.emit({ ...this.group(), ...change });
  }

  /**
   * Replace or remove one item.
   *
   * @param index - Item position.
   * @param node - New item, null to remove.
   */
  protected setItem(index: number, node: MailConditionNode | null): void {
    this.groupChange.emit(withItem(this.group(), index, node));
  }

  /**
   * Change fields of one condition.
   *
   * @param index - Item position.
   * @param change - Fields to set.
   */
  protected patch(index: number, change: Readonly<Record<string, unknown>>): void {
    const item = this.group().items[index];
    if (item !== undefined) {
      this.setItem(index, { ...item, ...change });
    }
  }

  /**
   * Turn a condition into another type (fresh defaults, negation kept).
   *
   * @param index - Item position.
   * @param type - New type.
   */
  protected retype(index: number, type: MailConditionType): void {
    const item = this.group().items[index];
    const negated = item !== undefined && !isGroup(item) && item.not === true;
    this.setItem(index, { ...newCondition(type), not: negated });
  }

  /**
   * Append a condition of a type.
   *
   * @param type - Type picked, null when the select was cleared.
   */
  protected add(type: MailConditionType | null): void {
    if (type !== null) {
      this.emit({ items: [...this.group().items, newCondition(type)] });
    }
  }

  /** Append a sub-group with one sender condition. */
  protected addGroup(): void {
    const group: MailConditionGroup = { op: 'any', items: [newCondition('sender')] };
    this.emit({ items: [...this.group().items, group] });
  }

  /**
   * Whether a time condition includes a weekday.
   *
   * @param condition - Time condition.
   * @param day - 0 = Monday.
   * @returns True when selected.
   */
  protected hasDay(condition: MailCondition, day: number): boolean {
    return condition.type === 'time' && condition.days.includes(day);
  }

  /**
   * Add or remove a weekday of a time condition.
   *
   * @param index - Item position.
   * @param condition - Time condition.
   * @param day - 0 = Monday.
   */
  protected toggleDay(index: number, condition: MailCondition, day: number): void {
    if (condition.type !== 'time') {
      return;
    }
    const days = condition.days.includes(day)
      ? condition.days.filter((other) => other !== day)
      : [...condition.days, day].sort();
    this.patch(index, { days });
  }

  /**
   * Minimum size typed, null when empty.
   *
   * @param value - Input value.
   * @returns Whole KB or null.
   */
  protected toKb(value: unknown): number | null {
    const number = Number(value);
    return value === '' || value === null || !Number.isFinite(number)
      ? null
      : Math.max(0, Math.round(number));
  }
}
