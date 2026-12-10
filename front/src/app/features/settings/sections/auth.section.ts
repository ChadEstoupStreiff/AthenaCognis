import { DatePipe, DOCUMENT } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { AuthPasskey, AuthSession } from '@domain/contracts';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { InputNumberModule } from 'primeng/inputnumber';
import { MessageModule } from 'primeng/message';
import { PasswordModule } from 'primeng/password';
import { TagModule } from 'primeng/tag';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { toApiProblem } from '../../../core/api/api-error';
import { AuthApi } from '../../../core/auth/auth.api';
import { AuthService } from '../../../core/auth/auth.service';
import { deviceLabel } from '../../../core/auth/device-label';
import { PasskeyService } from '../../../core/auth/passkey.service';
import { NotifyService } from '../../../core/notify/notify.service';
import { SettingsSection } from './settings-section';

const DEFAULT_SESSION_DAYS = 30;
const MIN_SESSION_DAYS = 1;
const MAX_SESSION_DAYS = 365;
/** Fallback before the backend status arrives (mirrors `controllers/auth.py`). */
const DEFAULT_MIN_LENGTH = 8;

/** Password dialogs of the section. */
export type FormKind = 'enable' | 'change' | 'disable' | 'passkey';

/** Values typed in a dialog. */
export interface PasswordFields {
  readonly current: string;
  readonly password: string;
  readonly confirmation: string;
  /** Passkey label. */
  readonly name: string;
}

/** Backdrop of the password dialogs (darker than the theme's default mask). */
const DARK_MASK = { background: 'rgb(0 0 0 / 0.6)' } as const;

const EMPTY_FIELDS: PasswordFields = { current: '', password: '', confirmation: '', name: '' };

/** Wording of a password dialog. */
interface FormText {
  readonly title: string;
  readonly hint: string;
  readonly submit: string;
  readonly icon: string;
}

const FORM_TEXTS: Readonly<Record<FormKind, FormText>> = {
  enable: {
    title: 'Enable authentication',
    hint: 'This device stays signed in.',
    submit: 'Enable',
    icon: 'pi pi-lock',
  },
  change: {
    title: 'Change password',
    hint: 'Other devices are signed out.',
    submit: 'Change password',
    icon: 'pi pi-key',
  },
  disable: {
    title: 'Disable authentication',
    hint: 'Removes the password and the passkeys, and signs every device out.',
    submit: 'Disable',
    icon: 'pi pi-lock-open',
  },
  passkey: {
    title: 'Register a passkey',
    hint: 'Your browser then asks to create it: fingerprint, face, device PIN or security key.',
    submit: 'Register',
    icon: 'pi pi-key',
  },
};

/** Signed-in device with its readable name. */
interface DeviceRow extends AuthSession {
  readonly label: string;
}

/**
 * Why a new password cannot be used yet, or null.
 *
 * @param fields - Typed values.
 * @param minLength - Minimum length.
 * @returns Message or null.
 */
export function newPasswordProblem(fields: PasswordFields, minLength: number): string | null {
  if (fields.password.length < minLength) {
    return `Use at least ${minLength} characters.`;
  }
  if (fields.password !== fields.confirmation) {
    return 'The two passwords differ.';
  }
  return null;
}

/**
 * Whether a password dialog has what it needs to be sent.
 *
 * @param kind - Dialog.
 * @param fields - Typed values.
 * @param newProblem - Why the new password is not usable, or null.
 * @returns True when the submit button can be used.
 */
export function canSubmitForm(
  kind: FormKind,
  fields: PasswordFields,
  newProblem: string | null,
): boolean {
  const hasCurrent = fields.current !== '';
  switch (kind) {
    case 'enable':
      return newProblem === null;
    case 'change':
      return hasCurrent && newProblem === null;
    case 'disable':
      return hasCurrent;
    case 'passkey':
      return fields.name.trim() !== '';
  }
}

/** App password, sign-in cookie lifetime and signed-in devices. */
@Component({
  selector: 'ac-auth-section',
  imports: [
    DatePipe,
    FormsModule,
    ButtonModule,
    DialogModule,
    InputNumberModule,
    InputTextModule,
    MessageModule,
    PasswordModule,
    TagModule,
    ToggleSwitchModule,
  ],
  template: `
    <section
      class="group"
      id="auth"
      data-keywords="login sign in password passkey webauthn security lock cookie session devices https logout"
    >
      <div class="heading">
        <h2>Authentication</h2>
        @if (status(); as current) {
          <p-tag
            [severity]="current.enabled ? 'success' : 'secondary'"
            [value]="current.enabled ? 'Enabled' : 'Disabled'"
          />
        }
      </div>
      <p class="intro ac-muted">
        Ask for a password before the app opens. Off: anyone who can reach the app can use it.
      </p>
      <p-message class="hint" severity="warn" size="small" icon="pi pi-shield">
        Basic security only: one shared password and a sign-in cookie, enough to keep people on your
        network out. For real security (app reachable from the internet, several users, two-factor),
        put the app behind a dedicated authentication tool such as nginx auth, Authentik or
        Authelia.
      </p-message>

      @if (status(); as current) {
        @if (!current.enabled) {
          <div class="row">
            <div class="label">
              <strong>Password protection</strong>
              <small class="ac-muted">Off: the app opens without a password.</small>
            </div>
            <p-button
              label="Enable authentication"
              icon="pi pi-lock"
              size="small"
              (onClick)="openForm('enable')"
            />
          </div>
        } @else {
          <h3 class="subhead">Password</h3>
          <div class="columns">
            <div class="cell">
              <div class="label">
                <strong>Change password</strong>
                <small class="ac-muted">Other devices are signed out.</small>
              </div>
              <p-button
                label="Change password"
                icon="pi pi-key"
                size="small"
                severity="secondary"
                [outlined]="true"
                (onClick)="openForm('change')"
              />
            </div>
            <div class="cell">
              <div class="label">
                <strong>Remove password</strong>
                <small class="ac-muted"
                  >Turns authentication off, forgets passkeys and signs every device out.</small
                >
              </div>
              <p-button
                label="Disable authentication"
                icon="pi pi-lock-open"
                size="small"
                severity="danger"
                [outlined]="true"
                (onClick)="openForm('disable')"
              />
            </div>
            <div class="cell">
              <div class="label">
                <strong>Passkeys</strong>
                <small class="ac-muted">{{
                  passkey.supported
                    ? 'Sign in with a fingerprint, face, device PIN or security key.'
                    : 'Needs the app served over HTTPS (or opened on localhost).'
                }}</small>
              </div>
              <p-button
                label="Register a passkey"
                icon="pi pi-plus"
                size="small"
                severity="secondary"
                [outlined]="true"
                [disabled]="!passkey.supported"
                (onClick)="openForm('passkey')"
              />
              @if (passkeys().length > 0) {
                <ul class="passkeys">
                  @for (item of passkeys(); track item.id) {
                    <li>
                      <i class="pi pi-key" aria-hidden="true"></i>
                      <div class="label">
                        <strong>{{ item.name }}</strong>
                        <small class="ac-muted">
                          Added {{ item.created | date: 'mediumDate' }} ·
                          @if (item.last_used; as used) {
                            used {{ used | date: 'short' }}
                          } @else {
                            never used
                          }
                        </small>
                      </div>
                      <p-button
                        icon="pi pi-times"
                        size="small"
                        severity="secondary"
                        [text]="true"
                        [rounded]="true"
                        [ariaLabel]="'Remove passkey ' + item.name"
                        (onClick)="removePasskey(item)"
                      />
                    </li>
                  }
                </ul>
              }
            </div>
          </div>

          <h3 class="subhead">Sign-in cookie</h3>
          <div class="row">
            <div class="label">
              <strong>Stay signed in for</strong>
              <small class="ac-muted">Days before a device must enter the password again.</small>
            </div>
            <p-inputnumber
              [ngModel]="num('auth_session_days', defaultDays)"
              (ngModelChange)="save('auth_session_days', $event ?? defaultDays)"
              [min]="minDays"
              [max]="maxDays"
              [showButtons]="true"
              suffix=" days"
              ariaLabel="Days signed in"
            />
          </div>
          <div class="row">
            <div class="label">
              <strong>Extend on activity</strong>
              <small class="ac-muted"
                >Each visit restarts the countdown. Off: fixed from sign-in.</small
              >
            </div>
            <p-toggleswitch
              [ngModel]="writer.value('auth_session_sliding') !== false"
              (ngModelChange)="save('auth_session_sliding', $event, true)"
              ariaLabel="Extend on activity"
            />
          </div>
          <div class="row">
            <div class="label">
              <strong>HTTPS only</strong>
              <small class="ac-muted">{{
                isHttps
                  ? 'Browsers send the cookie over encrypted connections only.'
                  : 'Needs the app served over HTTPS: otherwise no device could sign in.'
              }}</small>
            </div>
            <p-toggleswitch
              [ngModel]="flag('auth_cookie_secure')"
              (ngModelChange)="save('auth_cookie_secure', $event, true)"
              [disabled]="!isHttps && !flag('auth_cookie_secure')"
              ariaLabel="HTTPS only cookie"
            />
          </div>

          <div class="heading subhead">
            <h3>Signed-in devices</h3>
            <div class="heading-actions">
              <p-button
                label="Sign out others"
                icon="pi pi-users"
                size="small"
                [text]="true"
                [disabled]="devices().length < 2"
                (onClick)="revokeOthers()"
              />
              <p-button
                label="Sign out"
                icon="pi pi-sign-out"
                size="small"
                severity="secondary"
                [outlined]="true"
                (onClick)="auth.logout()"
              />
            </div>
          </div>
          <ul class="devices">
            @for (device of devices(); track device.id) {
              <li>
                <i
                  class="pi"
                  [class.pi-mobile]="isMobile(device)"
                  [class.pi-desktop]="!isMobile(device)"
                  aria-hidden="true"
                ></i>
                <div class="label">
                  <strong
                    >{{ device.label }}
                    @if (device.current) {
                      <p-tag value="This device" severity="info" />
                    }
                  </strong>
                  <small class="ac-muted" [title]="device.user_agent">
                    {{ device.ip_address || 'Unknown address' }} · active
                    {{ device.last_seen | date: 'short' }} · signed in
                    {{ device.created | date: 'mediumDate' }} · expires
                    {{ device.expires | date: 'mediumDate' }}
                  </small>
                </div>
                <p-button
                  icon="pi pi-times"
                  size="small"
                  severity="secondary"
                  [text]="true"
                  [rounded]="true"
                  [ariaLabel]="'Sign out ' + device.label"
                  (onClick)="revoke(device)"
                />
              </li>
            } @empty {
              <li class="ac-muted">No device signed in.</li>
            }
          </ul>
        }
      }

      <!-- On body: the card's container query would trap a fixed dialog inside the card. -->
      @if (form(); as kind) {
        <p-dialog
          appendTo="body"
          [header]="texts[kind].title"
          [modal]="true"
          [draggable]="false"
          [dismissableMask]="true"
          [visible]="true"
          (visibleChange)="$event || closeForm()"
          [style]="{ width: 'min(420px, 96vw)' }"
          [maskStyle]="darkMask"
        >
          <form class="dialog-form" (ngSubmit)="submit(kind)">
            <p class="ac-muted">
              @if (kind === 'enable' || kind === 'change') {
                At least {{ minLength() }} characters.
              }
              {{ texts[kind].hint }}
            </p>
            @if (kind === 'passkey') {
              <input
                pInputText
                name="name"
                placeholder="Passkey name"
                maxlength="128"
                [ngModel]="fields().name"
                (ngModelChange)="patch({ name: $event ?? '' })"
                aria-label="Passkey name"
              />
            }
            @if (kind === 'change' || kind === 'disable') {
              <p-password
                name="current"
                placeholder="Current password"
                [feedback]="false"
                [toggleMask]="true"
                [fluid]="true"
                autocomplete="current-password"
                [ngModel]="fields().current"
                (ngModelChange)="patch({ current: $event ?? '' })"
                ariaLabel="Current password"
              />
            }
            @if (kind === 'enable' || kind === 'change') {
              <p-password
                name="password"
                placeholder="New password"
                [toggleMask]="true"
                [fluid]="true"
                autocomplete="new-password"
                [ngModel]="fields().password"
                (ngModelChange)="patch({ password: $event ?? '' })"
                ariaLabel="New password"
              />
              <p-password
                name="confirmation"
                placeholder="Repeat new password"
                [feedback]="false"
                [toggleMask]="true"
                [fluid]="true"
                autocomplete="new-password"
                [ngModel]="fields().confirmation"
                (ngModelChange)="patch({ confirmation: $event ?? '' })"
                ariaLabel="Repeat new password"
              />
              @if (fields().confirmation !== '' && newProblem(); as problem) {
                <p-message severity="warn" size="small" variant="simple" [text]="problem" />
              }
            }
            <div class="actions">
              <p-button
                label="Cancel"
                size="small"
                severity="secondary"
                [text]="true"
                (onClick)="closeForm()"
              />
              <p-button
                type="submit"
                [label]="texts[kind].submit"
                [icon]="texts[kind].icon"
                size="small"
                [severity]="kind === 'disable' ? 'danger' : 'primary'"
                [loading]="busy()"
                [disabled]="!canSubmit()"
              />
            </div>
          </form>
        </p-dialog>
      }
    </section>
  `,
  styleUrl: './section.scss',
  styles: `
    .columns {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
      gap: 16px 32px;
      padding: 10px 0;
      border-top: 1px solid var(--ac-panel-border);
    }

    .cell {
      display: flex;
      flex-direction: column;
      align-items: flex-start;
      gap: 8px;
      min-width: 0;
    }

    .passkeys {
      align-self: stretch;
      margin: 0;
      padding: 0;
      list-style: none;

      li {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 6px 0;
        border-top: 1px solid var(--ac-panel-border);
      }

      .label {
        flex: 1;
      }

      .pi-key {
        color: var(--ac-muted);
      }
    }

    .dialog-form {
      display: flex;
      flex-direction: column;
      gap: 12px;

      p {
        margin: 0;
        font-size: calc(13px * var(--ac-font-scale));
      }
    }

    .actions {
      display: flex;
      justify-content: flex-end;
      gap: 8px;
    }

    .hint {
      display: block;
      margin-bottom: 12px;
    }

    .devices {
      margin: 0;
      padding: 0;
      list-style: none;

      li {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 10px 0;
        border-top: 1px solid var(--ac-panel-border);
      }

      .label {
        flex: 1;

        strong {
          display: flex;
          align-items: center;
          gap: 8px;
        }
      }

      .pi-mobile,
      .pi-desktop {
        color: var(--ac-muted);
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AuthSectionComponent extends SettingsSection {
  private readonly api = inject(AuthApi);
  private readonly notify = inject(NotifyService);
  private readonly confirm = inject(ConfirmationService);
  protected readonly auth = inject(AuthService);
  protected readonly passkey = inject(PasskeyService);

  protected readonly defaultDays = DEFAULT_SESSION_DAYS;
  protected readonly minDays = MIN_SESSION_DAYS;
  protected readonly maxDays = MAX_SESSION_DAYS;
  private readonly window = inject(DOCUMENT).defaultView;
  protected readonly isHttps = this.window?.location.protocol === 'https:';
  protected readonly texts = FORM_TEXTS;
  protected readonly darkMask = DARK_MASK;

  protected readonly status = this.auth.status;
  protected readonly minLength = computed(
    () => this.status()?.min_password_length ?? DEFAULT_MIN_LENGTH,
  );
  /** Open password dialog, or null. */
  protected readonly form = signal<FormKind | null>(null);
  protected readonly fields = signal<PasswordFields>(EMPTY_FIELDS);
  protected readonly newProblem = computed(() =>
    newPasswordProblem(this.fields(), this.minLength()),
  );
  protected readonly canSubmit = computed(() => {
    const kind = this.form();
    return kind !== null && canSubmitForm(kind, this.fields(), this.newProblem());
  });
  protected readonly busy = signal(false);
  private readonly sessions = signal<readonly AuthSession[]>([]);
  protected readonly passkeys = signal<readonly AuthPasskey[]>([]);
  protected readonly devices = computed<readonly DeviceRow[]>(() =>
    this.sessions().map((session) => ({ ...session, label: deviceLabel(session.user_agent) })),
  );

  /** Load the status, then the devices when a password is set. */
  constructor() {
    super();
    this.reload().catch((error: unknown) => {
      this.notify.error(toApiProblem(error).message);
    });
  }

  /**
   * Update typed password values.
   *
   * @param change - Changed fields.
   */
  protected patch(change: Partial<PasswordFields>): void {
    this.fields.update((fields) => ({ ...fields, ...change }));
  }

  /**
   * Whether a device is a phone or tablet.
   *
   * @param device - Device.
   * @returns True for mobile user agents.
   */
  protected isMobile(device: DeviceRow): boolean {
    return /Mobile|Android|iPhone|iPad/.test(device.user_agent);
  }

  /**
   * Open a password dialog with empty fields.
   *
   * @param kind - Dialog.
   */
  protected openForm(kind: FormKind): void {
    this.fields.set(
      kind === 'passkey' ? { ...EMPTY_FIELDS, name: this.deviceName() } : EMPTY_FIELDS,
    );
    this.form.set(kind);
  }

  /** Close the dialog and forget what was typed. */
  protected closeForm(): void {
    this.form.set(null);
    this.fields.set(EMPTY_FIELDS);
  }

  /**
   * Send the open dialog, then close it and reload on success.
   *
   * @param kind - Dialog.
   */
  protected async submit(kind: FormKind): Promise<void> {
    if (!this.canSubmit() || this.busy()) {
      return;
    }
    const actions: Record<FormKind, () => Promise<void>> = {
      enable: () => this.enable(),
      change: () => this.changePassword(),
      disable: () => this.disable(),
      passkey: () => this.registerPasskey(),
    };
    this.busy.set(true);
    try {
      await actions[kind]();
      this.closeForm();
      await this.reload();
    } catch (error: unknown) {
      this.notify.error(toApiProblem(error).message);
    } finally {
      this.busy.set(false);
    }
  }

  /**
   * Forget a passkey, after confirmation.
   *
   * @param item - Passkey.
   */
  protected removePasskey(item: AuthPasskey): void {
    this.confirm.confirm({
      header: 'Remove passkey',
      message: `Remove “${item.name}”? It can no longer sign in.`,
      acceptButtonProps: { label: 'Remove', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.removePasskeyNow(item),
    });
  }

  /**
   * Sign one device out, after confirmation.
   *
   * @param device - Device.
   */
  protected revoke(device: DeviceRow): void {
    this.confirm.confirm({
      header: 'Sign out device',
      message: device.current
        ? 'Sign this device out? You will need the password to come back.'
        : `Sign “${device.label}” out?`,
      acceptButtonProps: { label: 'Sign out', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.revokeNow(device),
    });
  }

  /** Sign every other device out. */
  protected async revokeOthers(): Promise<void> {
    const { signed_out } = await this.api.revokeOthers();
    this.notify.success('Devices signed out', `${signed_out} device(s) signed out.`);
    await this.loadSessions();
  }

  /** Turn authentication on with the typed password. */
  private async enable(): Promise<void> {
    const { password, confirmation } = this.fields();
    await this.api.enable(password, confirmation);
    this.notify.success('Password enabled', 'This device stays signed in.');
  }

  /** Replace the password. */
  private async changePassword(): Promise<void> {
    const { current, password, confirmation } = this.fields();
    const { signed_out } = await this.api.changePassword(current, password, confirmation);
    this.notify.success('Password changed', `${signed_out} other device(s) signed out.`);
  }

  /** Create a passkey on this device. */
  private async registerPasskey(): Promise<void> {
    const created = await this.passkey.register(this.fields().name.trim());
    this.notify.success('Passkey registered', `“${created.name}” can now sign in.`);
  }

  /**
   * Delete a passkey and refresh the list.
   *
   * @param item - Passkey.
   */
  private async removePasskeyNow(item: AuthPasskey): Promise<void> {
    await this.api.deletePasskey(item.id);
    await this.reload();
  }

  /**
   * Default passkey name: this browser and system.
   *
   * @returns Label such as "Firefox on macOS".
   */
  private deviceName(): string {
    return deviceLabel(this.window?.navigator.userAgent ?? '');
  }

  /** Turn authentication off. */
  private async disable(): Promise<void> {
    await this.api.disable(this.fields().current);
    this.notify.success('Password removed', 'The app opens without a password.');
  }

  /**
   * Revoke a session and refresh the list (or leave when it was this device).
   *
   * @param device - Device.
   */
  private async revokeNow(device: DeviceRow): Promise<void> {
    await this.api.revoke(device.id);
    if (device.current) {
      this.auth.signedOut();
      return;
    }
    await this.loadSessions();
  }

  /** Refresh the status and the device list. */
  private async reload(): Promise<void> {
    const status = await this.auth.refresh();
    if (status.enabled) {
      await Promise.all([this.loadSessions(), this.loadPasskeys()]);
    } else {
      this.sessions.set([]);
      this.passkeys.set([]);
    }
  }

  /** Fetch registered passkeys. */
  private async loadPasskeys(): Promise<void> {
    this.passkeys.set(await this.api.passkeys());
  }

  /** Fetch signed-in devices. */
  private async loadSessions(): Promise<void> {
    this.sessions.set(await this.api.sessions());
  }
}
