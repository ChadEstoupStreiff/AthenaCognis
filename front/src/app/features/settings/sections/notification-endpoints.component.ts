import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { MailAccount, NotificationEndpoint } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { PasswordModule } from 'primeng/password';
import { SelectModule } from 'primeng/select';
import { TagModule } from 'primeng/tag';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { MailApi } from '../../../core/mail/mail.api';
import { NotificationsApi } from '../../../core/notifications/notifications.api';
import { NotifyService } from '../../../core/notify/notify.service';
import { SettingsStore } from '../../../core/settings/settings.store';
import { NotificationCatalogStore } from '../notification-catalog.store';
import {
  APP_ENDPOINT_KIND,
  endpointError,
  newId,
  NOTIFICATION_ENDPOINTS_KEY,
  NOTIFICATION_ROUTES_KEY,
  parseEndpoints,
  parseRoutes,
  upsertById,
  withoutEndpoint,
} from '../notifications';

/** Option set of the email kind rendered as an account picker. */
const ACCOUNT_FIELD = 'account_id';

/** Outcome of the last test, per endpoint id. */
interface TestState {
  readonly running: boolean;
  readonly error: string | null;
}

/** Notification destinations: list, add, edit, test and delete. */
@Component({
  selector: 'ac-notification-endpoints',
  imports: [
    FormsModule,
    ButtonModule,
    DialogModule,
    InputTextModule,
    PasswordModule,
    SelectModule,
    TagModule,
    ToggleSwitchModule,
  ],
  template: `
    @for (endpoint of endpoints(); track endpoint.id) {
      <div class="row">
        <div class="label">
          <strong>{{ endpoint.name }}</strong
          ><small class="ac-muted">{{ catalog.kind(endpoint.kind)?.label ?? endpoint.kind }}</small>
        </div>
        <div class="inline">
          @if (tests()[endpoint.id]; as test) {
            @if (!test.running) {
              @if (test.error === null) {
                <p-tag severity="success" value="Delivered" icon="pi pi-check" />
              } @else {
                <p-tag severity="danger" [value]="test.error" />
              }
            }
          }
          <p-toggleswitch
            [ngModel]="endpoint.enabled"
            (ngModelChange)="toggle(endpoint, $event)"
            [ariaLabel]="'Enable ' + endpoint.name"
          />
          <p-button
            label="Test"
            size="small"
            severity="secondary"
            [outlined]="true"
            [loading]="tests()[endpoint.id]?.running ?? false"
            (onClick)="test(endpoint)"
          />
          @if (endpoint.kind !== appKind) {
            <p-button
              label="Edit"
              size="small"
              severity="secondary"
              [outlined]="true"
              (onClick)="edit(endpoint)"
            />
            <p-button
              [label]="removingId() === endpoint.id ? 'Confirm delete' : 'Delete'"
              size="small"
              severity="danger"
              [outlined]="true"
              (onClick)="remove(endpoint.id)"
            />
          }
        </div>
      </div>
    }
    <div class="row">
      <p-button
        label="Add endpoint"
        icon="pi pi-plus"
        size="small"
        severity="secondary"
        [outlined]="true"
        [disabled]="!settings.snapshot.hasValue()"
        (onClick)="add()"
      />
    </div>
    <p-dialog
      [header]="isNew() ? 'New endpoint' : 'Edit endpoint'"
      [modal]="true"
      [visible]="draft() !== null"
      (visibleChange)="$event || close()"
      [style]="{ width: 'min(560px, 96vw)' }"
    >
      @if (draft(); as form) {
        <form class="dialog-form" (ngSubmit)="submit()">
          <div class="field">
            <label for="endpoint-name">Name</label>
            <input
              pInputText
              id="endpoint-name"
              name="name"
              placeholder="e.g. My phone"
              [ngModel]="form.name"
              (ngModelChange)="change({ name: $event })"
            />
          </div>
          <div class="field">
            <label for="endpoint-kind">Kind</label>
            <p-select
              inputId="endpoint-kind"
              name="kind"
              [options]="addableKinds()"
              optionLabel="label"
              optionValue="key"
              placeholder="Kind"
              [ngModel]="form.kind"
              (ngModelChange)="change({ kind: $event, options: {} })"
              appendTo="body"
            />
          </div>
          @for (field of catalog.kind(form.kind)?.fields ?? []; track field.key) {
            <div class="field">
              <label [for]="'endpoint-' + field.key"
                >{{ field.label }}
                @if (!field.required) {
                  <small class="ac-muted">(optional)</small>
                }
              </label>
              @if (field.key === accountField) {
                <p-select
                  [inputId]="'endpoint-' + field.key"
                  [name]="field.key"
                  [options]="accounts()"
                  optionLabel="label"
                  optionValue="id"
                  placeholder="Mail account"
                  [ngModel]="form.options[field.key] ?? ''"
                  (ngModelChange)="option(field.key, $event)"
                  appendTo="body"
                />
              } @else if (field.secret) {
                <p-password
                  [inputId]="'endpoint-' + field.key"
                  [name]="field.key"
                  [placeholder]="field.placeholder"
                  [ngModel]="form.options[field.key] ?? ''"
                  (ngModelChange)="option(field.key, $event)"
                  [feedback]="false"
                  [toggleMask]="true"
                  [fluid]="true"
                  autocomplete="off"
                />
              } @else {
                <input
                  pInputText
                  [id]="'endpoint-' + field.key"
                  [name]="field.key"
                  [placeholder]="field.placeholder"
                  [ngModel]="form.options[field.key] ?? ''"
                  (ngModelChange)="option(field.key, $event)"
                />
              }
            </div>
          }
          @if (problem(); as message) {
            <small class="ac-muted">{{ message }}</small>
          }
          @if (tests()[form.id]; as result) {
            @if (!result.running) {
              <small class="ac-muted">{{ result.error ?? 'Test delivered.' }}</small>
            }
          }
        </form>
      }
      <ng-template #footer>
        @if (draft(); as form) {
          <p-button
            label="Send test"
            size="small"
            severity="secondary"
            [outlined]="true"
            [disabled]="problem() !== null"
            [loading]="tests()[form.id]?.running ?? false"
            (onClick)="test(form)"
          />
        }
        <p-button label="Cancel" size="small" severity="secondary" (onClick)="close()" />
        <p-button label="Save" size="small" [disabled]="problem() !== null" (onClick)="submit()" />
      </ng-template>
    </p-dialog>
  `,
  styleUrl: './section.scss',
  host: { style: 'display: block' },
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotificationEndpointsComponent {
  protected readonly settings = inject(SettingsStore);
  protected readonly catalog = inject(NotificationCatalogStore);
  private readonly api = inject(NotificationsApi);
  private readonly mail = inject(MailApi);
  private readonly notify = inject(NotifyService);
  protected readonly accountField = ACCOUNT_FIELD;
  protected readonly appKind = APP_ENDPOINT_KIND;
  /** Kinds offered when adding: the in-app bell exists once, built in. */
  protected readonly addableKinds = computed(() =>
    this.catalog.kinds().filter((kind) => kind.key !== APP_ENDPOINT_KIND),
  );

  protected readonly endpoints = computed(() =>
    parseEndpoints(this.settings.values()[NOTIFICATION_ENDPOINTS_KEY]),
  );
  protected readonly draft = signal<NotificationEndpoint | null>(null);
  protected readonly problem = computed(() => {
    const draft = this.draft();
    return draft === null ? null : endpointError(draft, this.catalog.kind(draft.kind));
  });
  /** True while the form holds an endpoint not saved yet. */
  protected readonly isNew = computed(() => {
    const draft = this.draft();
    return draft !== null && !this.endpoints().some((endpoint) => endpoint.id === draft.id);
  });
  protected readonly removingId = signal<string | null>(null);
  protected readonly tests = signal<Readonly<Record<string, TestState>>>({});
  protected readonly accounts = signal<MailAccount[]>([]);

  /** Load the mail accounts the email kind sends from. */
  constructor() {
    void this.loadAccounts();
  }

  /** Fetch the mail accounts (none when the mail backend fails). */
  private async loadAccounts(): Promise<void> {
    try {
      this.accounts.set(await this.mail.accounts());
    } catch {
      this.accounts.set([]);
    }
  }

  /** Open an empty form. */
  protected add(): void {
    const kind = this.addableKinds()[0]?.key ?? '';
    this.draft.set({
      id: newId('endpoint', Date.now()),
      name: '',
      kind,
      enabled: true,
      options: {},
    });
  }

  /**
   * Open the form on an endpoint.
   *
   * @param endpoint - Endpoint.
   */
  protected edit(endpoint: NotificationEndpoint): void {
    this.draft.set(endpoint);
  }

  /**
   * Update typed fields.
   *
   * @param fields - Changed fields.
   */
  protected change(fields: Partial<NotificationEndpoint>): void {
    this.draft.update((draft) => (draft === null ? null : { ...draft, ...fields }));
  }

  /**
   * Update one option.
   *
   * @param key - Option key.
   * @param value - Typed value.
   */
  protected option(key: string, value: string | null): void {
    this.draft.update((draft) =>
      draft === null ? null : { ...draft, options: { ...draft.options, [key]: value ?? '' } },
    );
  }

  /** Close the form. */
  protected close(): void {
    this.draft.set(null);
  }

  /** Save the form. */
  protected async submit(): Promise<void> {
    const draft = this.draft();
    if (draft === null || this.problem() !== null) {
      return;
    }
    if (await this.store(upsertById(this.endpoints(), draft))) {
      this.close();
    }
  }

  /**
   * Switch an endpoint on or off.
   *
   * @param endpoint - Endpoint.
   * @param enabled - New state.
   */
  protected async toggle(endpoint: NotificationEndpoint, enabled: boolean): Promise<void> {
    await this.store(upsertById(this.endpoints(), { ...endpoint, enabled }));
  }

  /**
   * Send a test message and show the outcome.
   *
   * @param endpoint - Endpoint, saved or typed.
   */
  protected async test(endpoint: NotificationEndpoint): Promise<void> {
    this.setTest(endpoint.id, { running: true, error: null });
    try {
      const result = await this.api.testEndpoint(endpoint);
      this.setTest(endpoint.id, { running: false, error: result.delivered ? null : result.error });
    } catch {
      this.setTest(endpoint.id, { running: false, error: 'Test request failed.' });
    }
  }

  /**
   * Delete an endpoint on the second click, and drop it from the routes.
   *
   * @param id - Endpoint id.
   */
  protected async remove(id: string): Promise<void> {
    if (this.removingId() !== id) {
      this.removingId.set(id);
      return;
    }
    this.removingId.set(null);
    const routes = parseRoutes(this.settings.values()[NOTIFICATION_ROUTES_KEY]);
    if (await this.store(this.endpoints().filter((endpoint) => endpoint.id !== id))) {
      await this.settings.set(NOTIFICATION_ROUTES_KEY, withoutEndpoint(routes, id));
    }
  }

  /**
   * Record a test state.
   *
   * @param id - Endpoint id.
   * @param state - State.
   */
  private setTest(id: string, state: TestState): void {
    this.tests.update((tests) => ({ ...tests, [id]: state }));
  }

  /**
   * Write the endpoint list.
   *
   * @param endpoints - Endpoints.
   * @returns True when saved.
   */
  private async store(endpoints: readonly NotificationEndpoint[]): Promise<boolean> {
    try {
      await this.settings.set(NOTIFICATION_ENDPOINTS_KEY, endpoints);
    } catch {
      this.notify.error('Could not save the notification endpoints.');
      return false;
    }
    return true;
  }
}
