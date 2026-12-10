import {
  ChangeDetectionStrategy,
  Component,
  computed,
  type ElementRef,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { MailAccount, MailDraft, MailDraftInput, MailMailingList } from '@domain/contracts';
import { ConfirmationService, type MenuItem } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { DatePickerModule } from 'primeng/datepicker';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { MenuModule } from 'primeng/menu';
import { SelectModule } from 'primeng/select';
import { SplitButtonModule } from 'primeng/splitbutton';
import { TooltipModule } from 'primeng/tooltip';
import { MailApi } from '../../core/mail/mail.api';
import { NotifyService } from '../../core/notify/notify.service';
import { MailAddressInputComponent } from './address-input.component';
import {
  allRecipients,
  type BulkOutcome,
  canSend,
  draftCount,
  missesAttachment,
  outgoingOfDraft,
  RECIPIENT_FIELDS,
  type RecipientField,
  runOnDrafts,
  withAttachments,
  withoutAttachments,
  withoutRecipients,
  withRecipients,
  withSender,
  withSubjectPrefix,
} from './draft-bulk';
import { splitAddresses } from './mail-model';
import { scheduleLabel, sendLaterPresets } from './send-later';

/** Bulk action that needs a value typed or picked first. */
type FormAction = 'add-recipient' | 'remove-recipient' | 'sender' | 'subject' | 'schedule';

/** Title of the value dialog for each form action. */
const FORM_TITLE: Readonly<Record<FormAction, string>> = {
  'add-recipient': 'Add recipients',
  'remove-recipient': 'Remove recipients',
  sender: 'Change sender',
  subject: 'Prefix subject',
  schedule: 'Schedule send',
};

/** Label of each recipient field. */
const FIELD_LABEL: Readonly<Record<RecipientField, string>> = { to: 'To', cc: 'Cc', bcc: 'Bcc' };

/** Confirmation popup of one bulk action. */
interface BulkConfirm {
  readonly header: string;
  readonly message: string;
  readonly acceptLabel: string;
  readonly danger?: boolean;
  readonly run: () => Promise<void>;
}

/** Bulk actions on the drafts picked in the Drafts box; each one asks before running. */
@Component({
  selector: 'ac-mail-drafts-bulk',
  imports: [
    ButtonModule,
    DatePickerModule,
    DialogModule,
    FormsModule,
    InputTextModule,
    MailAddressInputComponent,
    MenuModule,
    SelectModule,
    SplitButtonModule,
    TooltipModule,
  ],
  template: `
    <p-splitbutton
      label="Send"
      icon="pi pi-send"
      size="small"
      [model]="sendMenu()"
      [disabled]="busy()"
      appendTo="body"
      expandAriaLabel="Send selected later"
      (onDropdownClick)="menuOpenedAt.set(now())"
      (onClick)="confirmSend(null)"
    />
    <p-button
      label="Edit"
      icon="pi pi-pencil"
      size="small"
      severity="secondary"
      [outlined]="true"
      [disabled]="busy()"
      (onClick)="editMenu.toggle($event)"
    />
    <p-menu #editMenu [model]="editItems" [popup]="true" appendTo="body" />
    <p-button
      icon="pi pi-trash"
      size="small"
      severity="danger"
      [text]="true"
      pTooltip="Move selected to Trash"
      ariaLabel="Delete selected drafts"
      [disabled]="busy()"
      (onClick)="confirmDelete()"
    />
    <input #filePicker type="file" multiple hidden (change)="onPicked($event)" />

    <p-dialog
      [header]="formTitle()"
      [visible]="form() !== null"
      (visibleChange)="$event || closeForm()"
      [modal]="true"
      [style]="{ width: 'min(460px, 95vw)' }"
      appendTo="body"
    >
      <div class="form">
        @switch (form()) {
          @case ('add-recipient') {
            <label class="field">
              <span>Field</span>
              <p-select
                [options]="fieldOptions"
                optionLabel="label"
                optionValue="value"
                [(ngModel)]="field"
                [fluid]="true"
                appendTo="body"
              />
            </label>
            <div class="field">
              <span>Addresses</span>
              <ac-mail-address-input
                label="Addresses to add"
                [value]="addresses()"
                (valueChange)="addresses.set($event)"
              />
            </div>
          }
          @case ('remove-recipient') {
            <div class="field">
              <span>Addresses (removed from To, Cc and Bcc)</span>
              <ac-mail-address-input
                label="Addresses to remove"
                [value]="addresses()"
                (valueChange)="addresses.set($event)"
              />
            </div>
          }
          @case ('sender') {
            <label class="field">
              <span>From</span>
              <p-select
                [options]="accounts()"
                optionLabel="email"
                optionValue="id"
                [(ngModel)]="accountId"
                [fluid]="true"
                appendTo="body"
              />
            </label>
          }
          @case ('subject') {
            <label class="field">
              <span>Prefix</span>
              <input pInputText [(ngModel)]="prefix" placeholder="[Team]" />
            </label>
          }
          @case ('schedule') {
            <label class="field">
              <span>Send at</span>
              <p-datepicker
                [(ngModel)]="sendAt"
                [showTime]="true"
                hourFormat="24"
                [minDate]="menuOpenedAt()"
                [showIcon]="true"
                appendTo="body"
                ariaLabel="Send date and time"
              />
            </label>
          }
        }
      </div>
      <ng-template #footer>
        <p-button label="Cancel" severity="secondary" [text]="true" (onClick)="closeForm()" />
        <p-button label="Continue" icon="pi pi-arrow-right" (onClick)="submitForm()" />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    :host {
      display: contents;
    }
    .form {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .field {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MailDraftsBulkComponent {
  private readonly mail = inject(MailApi);
  private readonly notify = inject(NotifyService);
  private readonly confirm = inject(ConfirmationService);

  /** Drafts picked. */
  readonly drafts = input.required<readonly MailDraft[]>();
  /** Accounts to send from. */
  readonly accounts = input.required<MailAccount[]>();
  /** An action ran: the selection should be cleared. */
  readonly finished = output();

  /** An action is running. */
  protected readonly busy = signal(false);
  /** Value dialog shown, null when closed. */
  protected readonly form = signal<FormAction | null>(null);
  protected readonly formTitle = computed(() => {
    const action = this.form();
    return action === null ? '' : FORM_TITLE[action];
  });
  /** When the send menu was opened: its presets are computed from that time. */
  protected readonly menuOpenedAt = signal(new Date());
  protected readonly addresses = signal('');
  protected field: RecipientField = 'to';
  protected accountId = '';
  protected prefix = '';
  protected sendAt: Date | null = null;
  private readonly filePicker = viewChild.required<ElementRef<HTMLInputElement>>('filePicker');
  protected readonly fieldOptions = RECIPIENT_FIELDS.map((value) => ({
    value,
    label: FIELD_LABEL[value],
  }));

  /** Send menu: send-later presets, then a custom date and time. */
  protected readonly sendMenu = computed<MenuItem[]>(() => [
    ...sendLaterPresets(this.menuOpenedAt()).map((preset) => ({
      label: preset.label,
      icon: 'pi pi-clock',
      command: (): void => {
        void this.confirmSend(preset.at);
      },
    })),
    { separator: true },
    {
      label: 'Pick date & time…',
      icon: 'pi pi-calendar',
      command: (): void => {
        this.openForm('schedule');
      },
    },
  ]);

  /** Edit menu: changes saved into every picked draft. */
  protected readonly editItems: MenuItem[] = [
    {
      label: 'Add recipients…',
      icon: 'pi pi-user-plus',
      command: (): void => {
        this.openForm('add-recipient');
      },
    },
    {
      label: 'Remove recipients…',
      icon: 'pi pi-user-minus',
      command: (): void => {
        this.openForm('remove-recipient');
      },
    },
    {
      label: 'Change sender…',
      icon: 'pi pi-at',
      command: (): void => {
        this.openForm('sender');
      },
    },
    {
      label: 'Prefix subject…',
      icon: 'pi pi-tag',
      command: (): void => {
        this.openForm('subject');
      },
    },
    { separator: true },
    {
      label: 'Attach files…',
      icon: 'pi pi-paperclip',
      command: (): void => {
        this.pickFiles();
      },
    },
    {
      label: 'Remove attachments',
      icon: 'pi pi-ban',
      command: (): void => {
        this.confirmDetach();
      },
    },
  ];

  /**
   * Current time (send menu presets).
   *
   * @returns Now.
   */
  protected now(): Date {
    return new Date();
  }

  /**
   * Open the value dialog of an action, fields cleared.
   *
   * @param action - Action needing a value.
   */
  protected openForm(action: FormAction): void {
    this.addresses.set('');
    this.field = 'to';
    this.accountId = this.accounts()[0]?.id ?? '';
    this.prefix = '';
    this.sendAt = null;
    this.menuOpenedAt.set(new Date());
    this.form.set(action);
  }

  /** Close the value dialog. */
  protected closeForm(): void {
    this.form.set(null);
  }

  /** Check the value typed, close the dialog, then ask to confirm. */
  protected submitForm(): void {
    const action = this.form();
    if (action === null) {
      return;
    }
    if (action === 'schedule') {
      this.submitSchedule();
      return;
    }
    const request = this.formConfirm(action);
    if (request === null) {
      return;
    }
    this.closeForm();
    this.ask(request);
  }

  /** Check the custom send time, close the dialog, then ask to confirm. */
  private submitSchedule(): void {
    const sendAt = this.sendAt;
    if (sendAt === null || sendAt <= new Date()) {
      this.notify.warn('Pick a time in the future.');
      return;
    }
    this.closeForm();
    void this.confirmSend(sendAt);
  }

  /**
   * Confirmation of a form action, null (with a warning) when its value is missing.
   *
   * @param action - Action of the open dialog.
   * @returns Confirmation, or null.
   */
  private formConfirm(action: Exclude<FormAction, 'schedule'>): BulkConfirm | null {
    switch (action) {
      case 'add-recipient':
      case 'remove-recipient':
        return this.recipientConfirm(action);
      case 'sender':
        return this.senderConfirm();
      case 'subject':
        return this.subjectConfirm();
    }
  }

  /**
   * Confirmation of adding or removing recipients.
   *
   * @param action - Add or remove.
   * @returns Confirmation, null when no address was typed.
   */
  private recipientConfirm(action: 'add-recipient' | 'remove-recipient'): BulkConfirm | null {
    const addresses = splitAddresses(this.addresses());
    if (addresses.length === 0) {
      this.notify.warn('Type at least one address.');
      return null;
    }
    const list = addresses.join(', ');
    const count = draftCount(this.drafts().length);
    if (action === 'remove-recipient') {
      return this.editConfirm({
        header: 'Remove recipients',
        message: `Remove ${list} from ${count}?`,
        acceptLabel: 'Remove',
        edit: (draft) => withoutRecipients(draft, addresses),
      });
    }
    const field = this.field;
    return this.editConfirm({
      header: 'Add recipients',
      message: `Add ${list} to the ${FIELD_LABEL[field]} field of ${count}?`,
      acceptLabel: 'Add',
      edit: (draft) => withRecipients(draft, field, addresses),
    });
  }

  /**
   * Confirmation of changing the sending account.
   *
   * @returns Confirmation, null when no account was picked.
   */
  private senderConfirm(): BulkConfirm | null {
    const accountId = this.accountId;
    const account = this.accounts().find((item) => item.id === accountId);
    if (account === undefined) {
      this.notify.warn('Pick an account.');
      return null;
    }
    return this.editConfirm({
      header: 'Change sender',
      message: `Send ${draftCount(this.drafts().length)} from ${account.email}?`,
      acceptLabel: 'Change',
      edit: (draft) => withSender(draft, accountId),
    });
  }

  /**
   * Confirmation of prefixing subjects.
   *
   * @returns Confirmation, null when no prefix was typed.
   */
  private subjectConfirm(): BulkConfirm | null {
    const prefix = this.prefix.trim();
    if (prefix === '') {
      this.notify.warn('Type a prefix.');
      return null;
    }
    return this.editConfirm({
      header: 'Prefix subject',
      message: `Put "${prefix}" in front of the subject of ${draftCount(this.drafts().length)}?`,
      acceptLabel: 'Apply',
      edit: (draft) => withSubjectPrefix(draft, prefix),
    });
  }

  /**
   * Confirmation of an edit saved into every picked draft.
   *
   * @param spec - Header, question, accept label and the edit of one draft.
   * @param spec.header - Popup title.
   * @param spec.message - Question.
   * @param spec.acceptLabel - Accept button label.
   * @param spec.edit - New fields of one draft.
   * @returns Confirmation.
   */
  private editConfirm(spec: {
    header: string;
    message: string;
    acceptLabel: string;
    edit: (draft: MailDraft) => MailDraftInput;
  }): BulkConfirm {
    const drafts = this.drafts();
    return {
      header: spec.header,
      message: spec.message,
      acceptLabel: spec.acceptLabel,
      run: () => this.saveEach(drafts, spec.edit, 'updated'),
    };
  }

  /**
   * Save an edit into each draft and report.
   *
   * @param drafts - Drafts to change.
   * @param edit - New fields of one draft.
   * @param verb - Past tense shown in the report.
   */
  private async saveEach(
    drafts: readonly MailDraft[],
    edit: (draft: MailDraft) => MailDraftInput,
    verb: string,
  ): Promise<void> {
    const outcome = await runOnDrafts(drafts, (draft) =>
      this.mail.saveDraft(edit(draft), draft.id),
    );
    this.report(outcome, verb);
  }

  /**
   * Ask before sending the picked drafts (now or at a time).
   *
   * @param sendAt - Scheduled time, null = now.
   */
  protected async confirmSend(sendAt: Date | null): Promise<void> {
    const ready = this.drafts().filter(canSend);
    if (ready.length === 0) {
      this.notify.warn('Nothing to send', 'The selected drafts need a sender and a To address.');
      return;
    }
    this.ask(this.sendConfirm(sendAt, await this.mailingLists(ready)));
  }

  /**
   * Recipients of the drafts that are mailing lists; none when the check fails.
   *
   * @param drafts - Drafts about to be sent.
   * @returns Detected lists.
   */
  private async mailingLists(drafts: readonly MailDraft[]): Promise<MailMailingList[]> {
    this.busy.set(true);
    try {
      return await this.mail.mailingLists(allRecipients(drafts));
    } catch {
      return [];
    } finally {
      this.busy.set(false);
    }
  }

  /**
   * Confirmation of sending: warns about drafts skipped, missing files and mailing lists.
   *
   * @param sendAt - Scheduled time, null = now.
   * @param lists - Recipients detected as mailing lists.
   * @returns Confirmation.
   */
  private sendConfirm(sendAt: Date | null, lists: readonly MailMailingList[]): BulkConfirm {
    const drafts = this.drafts();
    const ready = drafts.filter(canSend);
    const when = sendAt === null ? 'now' : `on ${scheduleLabel(sendAt)}`;
    const notes = [
      ...(ready.length < drafts.length
        ? [
            `${draftCount(drafts.length - ready.length)} without sender or To address will be skipped.`,
          ]
        : []),
      ...(ready.some(missesAttachment)
        ? [
            `${draftCount(ready.filter(missesAttachment).length)} mention an attachment but have none.`,
          ]
        : []),
      ...(lists.length > 0
        ? [`Mailing lists among recipients: ${lists.map((list) => list.email).join(', ')}.`]
        : []),
    ];
    return {
      header: sendAt === null ? 'Send drafts' : 'Schedule drafts',
      danger: notes.length > 0,
      message: [`Send ${draftCount(ready.length)} ${when}?`, ...notes].join(' '),
      acceptLabel: sendAt === null ? 'Send all' : 'Schedule all',
      run: () => this.sendEach(ready, sendAt),
    };
  }

  /**
   * Queue each draft in the Outbox and report.
   *
   * @param drafts - Drafts ready to send.
   * @param sendAt - Scheduled time, null = now.
   */
  private async sendEach(drafts: readonly MailDraft[], sendAt: Date | null): Promise<void> {
    const outcome = await runOnDrafts(drafts, (draft) =>
      this.mail.send(outgoingOfDraft(draft, sendAt)),
    );
    this.report(
      outcome,
      sendAt === null ? 'queued in Outbox' : `scheduled for ${scheduleLabel(sendAt)}`,
    );
  }

  /** Ask before moving the picked drafts to the Trash. */
  protected confirmDelete(): void {
    const drafts = this.drafts();
    this.ask({
      header: 'Delete drafts',
      message: `Move ${draftCount(drafts.length)} to the Trash? They can be restored from there.`,
      acceptLabel: 'Delete all',
      danger: true,
      run: async () => {
        const outcome = await runOnDrafts(drafts, (draft) => this.mail.deleteDraft(draft.id));
        this.report(outcome, 'moved to Trash');
      },
    });
  }

  /** Ask before removing every attachment of the picked drafts. */
  private confirmDetach(): void {
    const drafts = this.drafts().filter((draft) => (draft.attachments ?? []).length > 0);
    if (drafts.length === 0) {
      this.notify.info('No attachments', 'None of the selected drafts has a file attached.');
      return;
    }
    this.ask({
      header: 'Remove attachments',
      message: `Remove every attached file from ${draftCount(drafts.length)}?`,
      acceptLabel: 'Remove',
      danger: true,
      run: () => this.saveEach(drafts, withoutAttachments, 'updated'),
    });
  }

  /** Open the file picker of "Attach files". */
  private pickFiles(): void {
    this.filePicker().nativeElement.click();
  }

  /**
   * Files picked: ask before uploading them and attaching them to every picked draft.
   *
   * @param event - Change event of the file input.
   */
  protected onPicked(event: Event): void {
    const target = event.target as HTMLInputElement;
    const files = [...(target.files ?? [])];
    target.value = '';
    if (files.length === 0) {
      return;
    }
    const drafts = this.drafts();
    const names = files.map((file) => file.name).join(', ');
    this.ask({
      header: 'Attach files',
      message: `Attach ${names} to ${draftCount(drafts.length)}?`,
      acceptLabel: 'Attach',
      run: () => this.attachEach(drafts, files),
    });
  }

  /**
   * Upload files once, then attach them to each draft and report.
   *
   * @param drafts - Drafts to change.
   * @param files - Files picked.
   */
  private async attachEach(drafts: readonly MailDraft[], files: readonly File[]): Promise<void> {
    const uploaded = await Promise.all(files.map((file) => this.mail.uploadAttachment(file)));
    const ids = uploaded.map((file) => file.id);
    await this.saveEach(drafts, (draft) => withAttachments(draft, ids), 'updated');
  }

  /**
   * Show a bulk action's confirmation popup; run it when accepted.
   *
   * @param request - Popup and action.
   */
  private ask(request: BulkConfirm): void {
    this.confirm.confirm({
      header: request.header,
      message: request.message,
      icon: request.danger === true ? 'pi pi-exclamation-triangle' : 'pi pi-question-circle',
      acceptButtonProps: {
        label: request.acceptLabel,
        severity: request.danger === true ? 'danger' : 'primary',
      },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.execute(request),
    });
  }

  /**
   * Run an accepted action, then clear the selection.
   *
   * @param request - Accepted action.
   */
  private async execute(request: BulkConfirm): Promise<void> {
    this.busy.set(true);
    try {
      await request.run();
      this.finished.emit();
    } finally {
      this.busy.set(false);
    }
  }

  /**
   * Toast the result of a bulk action.
   *
   * @param outcome - Drafts done and failed.
   * @param verb - What happened to them, e.g. "updated".
   */
  private report(outcome: BulkOutcome, verb: string): void {
    if (outcome.failed === 0) {
      this.notify.success(`${draftCount(outcome.done)} ${verb}`);
      return;
    }
    this.notify.warn(`${draftCount(outcome.done)} ${verb}, ${draftCount(outcome.failed)} failed.`);
  }
}
