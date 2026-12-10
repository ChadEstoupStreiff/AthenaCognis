import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  linkedSignal,
  resource,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { MailAccount, MailRule, MailRuleInput, MailRuleTestHit } from '@domain/contracts';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { MultiSelectModule } from 'primeng/multiselect';
import { SelectModule } from 'primeng/select';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { TooltipModule } from 'primeng/tooltip';
import { MailApi } from '../../core/mail/mail.api';
import { NotifyService } from '../../core/notify/notify.service';
import { DataSync } from '../../core/state/data-sync.service';
import { latestValue } from '../../core/state/latest-value';
import { commonFolders, type MoveTarget } from './folder-tree';
import { mailTime } from './mail-model';
import { RuleActionsComponent } from './rule-actions.component';
import { RuleConditionsComponent } from './rule-conditions.component';
import { RuleHistoryComponent } from './rule-history.component';
import { describeRule, fitActions, newAction, newTree } from './rule-model';

/** Views of a saved rule's card. */
type RuleTab = 'edit' | 'history';

/** Rule being edited: a saved one (id) or a new one (id null). */
export interface RuleDraft extends MailRuleInput {
  readonly id: string | null;
}

/**
 * Editable copy of a saved rule.
 *
 * @param rule - Saved rule.
 * @returns Draft.
 */
export function draftOf(rule: MailRule): RuleDraft {
  return {
    id: rule.id,
    account_ids: rule.account_ids,
    name: rule.name,
    enabled: rule.enabled,
    conditions: rule.conditions,
    actions: rule.actions,
  };
}

/**
 * Drafts after the saved rules reload: unsaved edits and new rules survive.
 *
 * @param rules - Rules as just loaded.
 * @param previous - Drafts and the rules they were made from, before the reload.
 * @returns Drafts: a rule edited and unchanged on the server keeps its edits.
 */
export function mergeDrafts(
  rules: readonly MailRule[],
  previous: { readonly rules: readonly MailRule[]; readonly drafts: readonly RuleDraft[] } | null,
): RuleDraft[] {
  const merged = rules.map((rule) => {
    const before = previous?.rules.find((old) => old.id === rule.id);
    const draft = previous?.drafts.find((old) => old.id === rule.id);
    // Only the on/off switch changed (saved at once): edits in progress are kept.
    const unchanged =
      before !== undefined &&
      JSON.stringify({ ...before, enabled: rule.enabled }) === JSON.stringify(rule);
    return unchanged && draft !== undefined ? { ...draft, enabled: rule.enabled } : draftOf(rule);
  });
  const unsaved = previous?.drafts.filter((draft) => draft.id === null) ?? [];
  return [...merged, ...unsaved];
}

/**
 * Drafts once a new rule is saved: its id-less draft becomes the saved rule, once.
 *
 * @param drafts - Current drafts (the reload may already have brought the saved rule).
 * @param draft - The new rule's draft that was saved.
 * @param saved - Rule as saved by the server.
 * @returns Drafts without a duplicate of the rule.
 */
export function adoptSaved(
  drafts: readonly RuleDraft[],
  draft: RuleDraft,
  saved: MailRule,
): RuleDraft[] {
  const kept = drafts.filter((other) => other !== draft);
  return kept.some((other) => other.id === saved.id) ? kept : [...kept, draftOf(saved)];
}

/**
 * Rule fields sent to the server.
 *
 * @param draft - Draft.
 * @returns Input.
 */
function inputOf(draft: RuleDraft): MailRuleInput {
  return {
    account_ids: draft.account_ids,
    name: draft.name.trim(),
    enabled: draft.enabled,
    conditions: draft.conditions,
    actions: draft.actions,
  };
}

/** Folder rules: conditions pick new mail, actions run on it (first match wins). */
@Component({
  selector: 'ac-mail-rules',
  imports: [
    FormsModule,
    ButtonModule,
    InputTextModule,
    MultiSelectModule,
    SelectModule,
    ToggleSwitchModule,
    TooltipModule,
    RuleActionsComponent,
    RuleConditionsComponent,
    RuleHistoryComponent,
  ],
  template: `
    <div class="head">
      <p-button label="Add rule" icon="pi pi-plus" size="small" (onClick)="addRule()" />
      <p-button
        label="Apply to inbox now"
        icon="pi pi-play"
        size="small"
        severity="secondary"
        [outlined]="true"
        [loading]="applying()"
        pTooltip="Run the enabled rules over mail already received"
        (onClick)="applyNow()"
      />
    </div>
    <p class="ac-muted help">
      Regex: case-insensitive Python syntax, e.g. <code>&#64;newsletter\\.com</code>. AI conditions
      and AI folder picks use Settings → Mail → AI routing → Folder routing. Headers and attachment
      sizes are known for mail received after this update.
    </p>
    <ol class="rules">
      @for (draft of drafts(); track draft.id ?? 'new-' + $index; let index = $index) {
        <li class="rule" [class.off]="!draft.enabled">
          <div class="line">
            <span class="order">{{ index + 1 }}</span>
            <span class="title">{{ draft.name || 'Untitled rule' }}</span>
            <span class="ac-muted rule-accounts">{{ accountsLabel(draft.account_ids) }}</span>
            <p-toggleswitch
              [ngModel]="draft.enabled"
              (ngModelChange)="toggleEnabled(index, $event)"
              pTooltip="Enabled (saved at once)"
              ariaLabel="Enabled"
            />
            <p-button
              icon="pi pi-arrow-up"
              [text]="true"
              size="small"
              severity="secondary"
              [disabled]="index === 0 || draft.id === null"
              ariaLabel="Run earlier"
              (onClick)="shift(index, -1)"
            />
            <p-button
              icon="pi pi-arrow-down"
              [text]="true"
              size="small"
              severity="secondary"
              [disabled]="index === savedCount() - 1 || draft.id === null"
              ariaLabel="Run later"
              (onClick)="shift(index, 1)"
            />
            @if (draft.id !== null) {
              <p-button
                icon="pi pi-pencil"
                [text]="tabOf(draft.id) !== 'edit'"
                size="small"
                severity="secondary"
                [pTooltip]="tabOf(draft.id) === 'edit' ? 'Back to info' : 'Edit rule'"
                [ariaLabel]="tabOf(draft.id) === 'edit' ? 'Back to info' : 'Edit rule'"
                [attr.aria-pressed]="tabOf(draft.id) === 'edit'"
                (onClick)="setTab(draft.id, tabOf(draft.id) === 'edit' ? 'history' : 'edit')"
              />
            }
            <p-button
              icon="pi pi-trash"
              [text]="true"
              size="small"
              severity="danger"
              ariaLabel="Delete rule"
              (onClick)="remove(index)"
            />
          </div>
          @if (draft.id !== null && tabOf(draft.id) === 'history') {
            <p class="description">{{ describe(draft) }}</p>
            <h4 class="history-title">History</h4>
            <ac-rule-history [ruleId]="draft.id" />
          } @else {
            <section class="part rule-meta">
              <input
                pInputText
                pSize="small"
                class="name"
                placeholder="Rule name"
                [ngModel]="draft.name"
                (ngModelChange)="edit(index, { name: $event })"
                aria-label="Rule name"
              />
              @if (accounts().length > 1) {
                <p-multiselect
                  [options]="accounts()"
                  optionLabel="email"
                  optionValue="id"
                  [ngModel]="draft.account_ids"
                  (ngModelChange)="changeAccounts(index, $event ?? [])"
                  display="chip"
                  placeholder="Accounts"
                  [showToggleAll]="true"
                  [filter]="false"
                  appendTo="body"
                  size="small"
                  ariaLabel="Accounts the rule runs on"
                />
              }
            </section>
            <section class="part">
              <h4>When</h4>
              <ac-rule-conditions
                [group]="draft.conditions"
                [senders]="senders()"
                (groupChange)="edit(index, { conditions: $event })"
              />
            </section>
            <section class="part">
              <h4>Then</h4>
              <ac-rule-actions
                [actions]="draft.actions"
                [targets]="targetsOf(draft.account_ids)"
                (actionsChange)="edit(index, { actions: $event })"
              />
            </section>
            <div class="line footer">
              <p-button
                label="Test"
                icon="pi pi-search"
                size="small"
                severity="secondary"
                [outlined]="true"
                [loading]="testing() === index"
                pTooltip="Show which recent inbox mail this rule would catch (nothing is done)"
                (onClick)="test(index)"
              />
              @if (isDirty(index)) {
                <p-button label="Save" icon="pi pi-check" size="small" (onClick)="save(index)" />
              }
            </div>
            @if (hitsFor(index); as hits) {
              <div class="hits">
                <strong>{{ hits.length }} recent mails caught</strong>
                <ul>
                  @for (hit of hits; track hit.id) {
                    <li>
                      <span class="hit-from">{{ hit.sender_name || hit.sender_email }}</span>
                      <span class="hit-subject">{{ hit.subject || '(no subject)' }}</span>
                      @if (hit.folder_label) {
                        <span class="ac-muted">→ {{ hit.folder_label }}</span>
                      }
                    </li>
                  } @empty {
                    <li class="ac-muted">No recent mail matches.</li>
                  }
                </ul>
              </div>
            }
          }
        </li>
      } @empty {
        <li class="ac-muted empty">No rule yet. Add one to sort incoming mail.</li>
      }
    </ol>
  `,
  styles: `
    /* The page scrolls inside its panel (the panel has a max height). */
    :host {
      display: block;
      flex: 1;
      min-height: 0;
      overflow-y: auto;
      padding-right: 4px;
    }
    /* Tab bar, then a divider above the history or the edit form. */
    .tabs {
      align-self: flex-start;
    }
    .description {
      margin: 0;
      line-height: 1.5;
    }
    .history-title {
      margin: 4px 0 0;
      color: var(--ac-muted);
      font-size: calc(12px * var(--ac-font-scale));
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }
    .head {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .help {
      margin: 8px 0;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .rules,
    .activity {
      display: flex;
      flex-direction: column;
      gap: 8px;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .rule {
      display: flex;
      flex-direction: column;
      gap: 10px;
      padding: 10px 12px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 10px;
    }
    .rule.off {
      opacity: 0.6;
    }
    .line {
      display: flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
    }
    .footer {
      justify-content: flex-end;
    }
    .order {
      flex: none;
      width: 22px;
      color: var(--ac-muted);
      font-weight: 600;
      text-align: center;
    }
    .title {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      font-weight: 600;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .rule-accounts {
      flex: none;
      max-width: 40%;
      overflow: hidden;
      font-size: calc(12px * var(--ac-font-scale));
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .rule-meta {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .name {
      flex: 1;
      min-width: 0;
    }
    .part h4 {
      margin: 0 0 6px;
      color: var(--ac-muted);
      font-size: calc(12px * var(--ac-font-scale));
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    .hits {
      padding: 8px 10px;
      border-radius: 8px;
      background: color-mix(in srgb, var(--p-primary-color) 6%, transparent);
      font-size: calc(13px * var(--ac-font-scale));
      ul {
        margin: 6px 0 0;
        padding: 0;
        list-style: none;
      }
      li {
        display: flex;
        gap: 8px;
        min-width: 0;
      }
    }
    .hit-from {
      flex: none;
      max-width: 180px;
      overflow: hidden;
      font-weight: 500;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .hit-subject,
    .activity-mail {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    h3 {
      margin: 18px 0 8px;
      font-size: calc(14px * var(--ac-font-scale));
    }
    .activity li {
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .activity li.undone {
      opacity: 0.6;
    }
    .rule-name {
      flex: none;
      font-weight: 500;
    }
    .empty {
      padding: 8px 0;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MailRulesComponent {
  private readonly mail = inject(MailApi);
  private readonly notify = inject(NotifyService);
  private readonly confirm = inject(ConfirmationService);
  private readonly sync = inject(DataSync);

  /** Accounts (rules belong to one). */
  readonly accounts = input.required<MailAccount[]>();

  protected readonly mailTime = mailTime;
  protected readonly applying = signal(false);
  /** Tab shown per saved rule (history by default). */
  private readonly tabs = signal<ReadonlyMap<string, RuleTab>>(new Map());
  /** Rule whose test is running, null when none. */
  protected readonly testing = signal<number | null>(null);
  /** Test results per draft position. */
  private readonly hits = signal<ReadonlyMap<number, readonly MailRuleTestHit[]>>(new Map());

  private readonly rulesResource = resource({
    // Own topic: mail refreshes (every minute) must not reset rules being edited.
    params: () => ({ version: this.sync.version('mail-rules')() }),
    loader: () => this.mail.rules(),
  });
  private readonly saved = latestValue(this.rulesResource, []);
  private readonly foldersResource = resource({
    params: () => ({ version: this.sync.version('mail')() }),
    loader: () => this.mail.folders([]),
  });
  private readonly folders = latestValue(this.foldersResource, []);
  private readonly sendersResource = resource({
    params: () => ({ version: this.sync.version('mail')() }),
    loader: () => this.mail.senders(null, ''),
  });
  /** Known senders, latest first (offered by "sender is one of" conditions). */
  protected readonly senders = latestValue(this.sendersResource, []);

  /** Saved rules being edited, then new unsaved ones (reset when the rules reload). */
  protected readonly drafts = linkedSignal<readonly MailRule[], RuleDraft[]>({
    source: this.saved,
    computation: (rules, previous) =>
      mergeDrafts(
        rules,
        previous === undefined ? null : { rules: previous.source, drafts: previous.value },
      ),
  });
  /** Saved rules (they head the list; new ones follow). */
  protected readonly savedCount = computed(() => this.saved().length);

  /**
   * Folders a rule can move mail to: those every one of its accounts has.
   *
   * @param accountIds - Accounts of the rule.
   * @returns Targets, labeled with their full path.
   */
  protected targetsOf(accountIds: readonly string[]): MoveTarget[] {
    return commonFolders(this.folders(), accountIds);
  }

  /**
   * Plain-English description of what a rule does (Info tab).
   *
   * @param draft - Rule as saved or edited.
   * @returns Description.
   */
  protected describe(draft: RuleDraft): string {
    const emails =
      this.accounts().length < 2
        ? []
        : draft.account_ids.map(
            (accountId) =>
              this.accounts().find((account) => account.id === accountId)?.email ?? accountId,
          );
    const labels = new Map(
      this.targetsOf(draft.account_ids).map((target) => [target.name, target.label]),
    );
    return describeRule(draft, {
      accountEmails: emails,
      folderLabel: (name) => labels.get(name) ?? name,
    });
  }

  /**
   * Short list of a rule's accounts for its title line.
   *
   * @param accountIds - Accounts of the rule.
   * @returns Emails, or "N accounts" when more than two.
   */
  protected accountsLabel(accountIds: readonly string[]): string {
    if (this.accounts().length < 2) {
      return '';
    }
    const emails = accountIds.map(
      (accountId) => this.accounts().find((account) => account.id === accountId)?.email ?? '?',
    );
    return emails.length > 2 ? `${String(emails.length)} accounts` : emails.join(', ');
  }

  /**
   * Test results of a draft.
   *
   * @param index - Draft position.
   * @returns Caught mail, null when not tested.
   */
  protected hitsFor(index: number): readonly MailRuleTestHit[] | null {
    return this.hits().get(index) ?? null;
  }

  /** Append a blank rule for the first account: one regex condition, move to a folder. */
  protected addRule(): void {
    const accountIds = this.accounts()
      .slice(0, 1)
      .map((account) => account.id);
    const folder = this.targetsOf(accountIds)[0]?.name ?? '';
    this.drafts.update((drafts) => [
      ...drafts,
      {
        id: null,
        account_ids: accountIds,
        name: '',
        enabled: true,
        conditions: newTree(),
        actions: [newAction('move', folder)],
      },
    ]);
  }

  /**
   * Change fields of one draft (its test results no longer apply).
   *
   * @param index - Draft position.
   * @param change - Fields to set.
   */
  protected edit(index: number, change: Partial<MailRuleInput>): void {
    this.drafts.update((drafts) =>
      drafts.map((draft, position) => (position === index ? { ...draft, ...change } : draft)),
    );
    this.hits.update((hits) => {
      const next = new Map(hits);
      next.delete(index);
      return next;
    });
  }

  /**
   * Change the accounts of a draft (folder actions follow the folders they all have).
   *
   * @param index - Draft position.
   * @param accountIds - Accounts picked.
   */
  protected changeAccounts(index: number, accountIds: readonly string[]): void {
    const draft = this.drafts()[index];
    if (draft === undefined) {
      return;
    }
    const folders = this.targetsOf(accountIds).map((target) => target.name);
    this.edit(index, { account_ids: accountIds, actions: fitActions(draft.actions, folders) });
  }

  /**
   * Whether a draft differs from its saved rule (new drafts always do).
   *
   * @param index - Draft position.
   * @returns True when Save applies.
   */
  protected isDirty(index: number): boolean {
    const draft = this.drafts()[index];
    const rule = this.saved().find((saved) => saved.id === draft?.id);
    if (draft === undefined || rule === undefined) {
      return draft !== undefined;
    }
    return JSON.stringify(inputOf(draft)) !== JSON.stringify(inputOf(draftOf(rule)));
  }

  /**
   * Save one draft (the server checks conditions, regexes, folders and actions).
   *
   * @param index - Draft position.
   */
  protected async save(index: number): Promise<void> {
    const draft = this.drafts()[index];
    if (draft === undefined) {
      return;
    }
    const saved = await this.mail.saveRule(inputOf(draft), draft.id);
    if (draft.id === null) {
      this.drafts.update((drafts) => adoptSaved(drafts, draft, saved));
    }
    this.notify.success('Rule saved');
  }

  /**
   * List the recent inbox mail a draft would catch.
   *
   * @param index - Draft position.
   */
  protected async test(index: number): Promise<void> {
    const draft = this.drafts()[index];
    if (draft === undefined) {
      return;
    }
    this.testing.set(index);
    try {
      const hits = await this.mail.testRule(inputOf(draft));
      this.hits.update((current) => new Map(current).set(index, hits));
    } finally {
      this.testing.set(null);
    }
  }

  /**
   * Delete a saved rule, or drop an unsaved one.
   *
   * @param index - Draft position.
   */
  protected remove(index: number): void {
    const draft = this.drafts()[index];
    if (draft?.id === null) {
      this.drafts.update((drafts) => drafts.filter((_, position) => position !== index));
      return;
    }
    const ruleId = draft?.id;
    if (draft === undefined || ruleId === undefined) {
      return;
    }
    this.confirm.confirm({
      header: 'Delete rule',
      message: `Delete the rule "${draft.name || 'Untitled rule'}"? Its history is kept, mail it moved stays where it is.`,
      acceptButtonProps: { label: 'Delete', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.mail.deleteRule(ruleId),
    });
  }

  /**
   * Switch a rule on or off; a saved rule is saved at once (its other edits stay pending).
   *
   * @param index - Draft position.
   * @param enabled - New state.
   */
  protected async toggleEnabled(index: number, enabled: boolean): Promise<void> {
    const draft = this.drafts()[index];
    if (draft === undefined) {
      return;
    }
    this.drafts.update((drafts) =>
      drafts.map((other, position) => (position === index ? { ...other, enabled } : other)),
    );
    const saved = this.saved().find((rule) => rule.id === draft.id);
    if (saved === undefined) {
      return;
    }
    await this.mail.saveRule({ ...inputOf(draftOf(saved)), enabled }, saved.id);
    this.notify.info(enabled ? 'Rule switched on' : 'Rule switched off');
  }

  /**
   * Run a saved rule earlier or later.
   *
   * @param index - Rule position.
   * @param step - -1 earlier, 1 later.
   */
  protected async shift(index: number, step: -1 | 1): Promise<void> {
    const ids = this.saved().map((rule) => rule.id);
    const moving = ids[index];
    const swapped = ids[index + step];
    if (moving === undefined || swapped === undefined) {
      return;
    }
    ids[index] = swapped;
    ids[index + step] = moving;
    await this.mail.reorderRules(ids);
  }

  /** Run the enabled rules over the received mail already stored. */
  protected async applyNow(): Promise<void> {
    this.applying.set(true);
    try {
      const queued = await this.mail.applyRules([]);
      this.notify.info(
        `${String(queued)} inbox mails queued`,
        'Rules run in the background; matching mail is handled as it is checked.',
      );
    } finally {
      this.applying.set(false);
    }
  }

  /**
   * Tab shown for a saved rule.
   *
   * @param ruleId - Rule id.
   * @returns Info (default, stored as "history") or edit.
   */
  protected tabOf(ruleId: string): RuleTab {
    return this.tabs().get(ruleId) ?? 'history';
  }

  /**
   * Switch a rule between its editor and its history.
   *
   * @param ruleId - Rule id.
   * @param tab - Tab to show.
   */
  protected setTab(ruleId: string, tab: RuleTab): void {
    this.tabs.update((tabs) => new Map(tabs).set(ruleId, tab));
  }
}
