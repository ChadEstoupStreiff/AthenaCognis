import { DOCUMENT, Location } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { ButtonModule } from 'primeng/button';
import { MessageModule } from 'primeng/message';
import { PasswordModule } from 'primeng/password';
import { toApiProblem } from '../../core/api/api-error';
import { AuthApi } from '../../core/auth/auth.api';
import { AuthService, safeNextUrl } from '../../core/auth/auth.service';
import { PasskeyService } from '../../core/auth/passkey.service';

/** Ways to sign in. */
type SignInMethod = 'password' | 'passkey';

/** Sign-in screen shown while a password is set and this device is signed out. */
@Component({
  selector: 'ac-login-page',
  imports: [FormsModule, ButtonModule, MessageModule, PasswordModule],
  template: `
    <main class="login">
      <form class="card" (ngSubmit)="submit()" aria-labelledby="login-title">
        <img src="logo.png" alt="" class="logo" />
        <h1 id="login-title">AthenaCognis</h1>
        <p class="ac-muted">Enter the app password to continue.</p>
        <p-password
          name="password"
          inputId="login-password"
          placeholder="Password"
          [feedback]="false"
          [toggleMask]="true"
          [fluid]="true"
          autocomplete="current-password"
          [autofocus]="true"
          [ngModel]="password()"
          (ngModelChange)="password.set($event ?? '')"
          ariaLabel="Password"
        />
        @if (error(); as message) {
          <p-message severity="error" size="small" [text]="message" />
        }
        <p-button
          type="submit"
          label="Sign in"
          icon="pi pi-sign-in"
          [fluid]="true"
          [loading]="busy() === 'password'"
          [disabled]="password() === '' || busy() !== null"
        />
        @if (canUsePasskey()) {
          <div class="or ac-muted"><span>or</span></div>
          <p-button
            label="Sign in with a passkey"
            icon="pi pi-key"
            severity="secondary"
            [outlined]="true"
            [fluid]="true"
            [loading]="busy() === 'passkey'"
            [disabled]="busy() !== null"
            (onClick)="loginWithPasskey()"
          />
        }
        <button
          type="button"
          class="recover"
          [attr.aria-expanded]="showRecovery()"
          aria-controls="recovery-hint"
          (click)="showRecovery.set(!showRecovery())"
        >
          Recover password
        </button>
        @if (showRecovery()) {
          <p-message id="recovery-hint" severity="info" size="small" icon="pi pi-info-circle">
            <div class="recovery">
              On the computer running AthenaCognis, run this script from the AthenaCognis folder:
              <code>reset_password.sh</code> (macOS, Linux) or
              <code>reset_password.bat</code> (Windows). It sets a random password and shows it in
              the terminal. Sign in with it, then change it to your own in Settings.
            </div>
          </p-message>
        }
      </form>
    </main>
  `,
  styles: `
    :host {
      display: block;
      height: 100%;
      background: var(--ac-app-background);
    }

    .login {
      display: grid;
      place-items: center;
      min-height: 100%;
      padding: 16px;
    }

    .card {
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 14px;
      width: min(100%, 360px);
      padding: 32px 28px;
      border: 1px solid var(--ac-panel-border);
      border-radius: var(--ac-radius);
      background: var(--ac-panel-background);
      box-shadow: var(--ac-shadow);
      text-align: center;

      > p-password,
      > p-message,
      > p-button {
        align-self: stretch;
      }
    }

    .logo {
      width: 56px;
      height: 56px;
    }

    h1 {
      margin: 0;
      font-size: calc(20px * var(--ac-font-scale));
    }

    p {
      margin: 0;
      font-size: calc(13px * var(--ac-font-scale));
    }

    .recover {
      padding: 0;
      border: 0;
      background: none;
      color: var(--p-primary-color);
      font: inherit;
      font-size: calc(13px * var(--ac-font-scale));
      cursor: pointer;

      &:hover {
        text-decoration: underline;
      }
    }

    .recovery {
      text-align: left;
      font-size: calc(12px * var(--ac-font-scale));
      line-height: 1.5;
    }

    .or {
      display: flex;
      align-items: center;
      align-self: stretch;
      gap: 10px;
      font-size: calc(12px * var(--ac-font-scale));

      &::before,
      &::after {
        content: '';
        flex: 1;
        border-top: 1px solid var(--ac-panel-border);
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LoginPage {
  private readonly api = inject(AuthApi);
  private readonly document = inject(DOCUMENT);
  private readonly location = inject(Location);
  private readonly next = safeNextUrl(inject(ActivatedRoute).snapshot.queryParamMap.get('next'));

  private readonly passkey = inject(PasskeyService);
  private readonly status = inject(AuthService).status;

  protected readonly password = signal('');
  protected readonly busy = signal<SignInMethod | null>(null);
  /** The password recovery hint is shown. */
  protected readonly showRecovery = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly canUsePasskey = computed(
    () => this.passkey.supported && (this.status()?.passkeys ?? 0) > 0,
  );

  /** Check the password, then load the page that asked for it. */
  protected async submit(): Promise<void> {
    if (this.password() === '') {
      return;
    }
    await this.signIn('password', () => this.api.login(this.password()));
  }

  /** Sign in with a passkey of this device. */
  protected async loginWithPasskey(): Promise<void> {
    await this.signIn('passkey', () => this.passkey.login());
  }

  /**
   * Run a sign-in method, then load the page that asked for it.
   *
   * A full page load (not a router navigation) restarts every store refused while signed out;
   * the address goes through the location strategy (`?p=` pages on phones and tablets).
   *
   * @param method - Method (drives the busy button).
   * @param action - Backend sign-in.
   */
  private async signIn(method: SignInMethod, action: () => Promise<void>): Promise<void> {
    if (this.busy() !== null) {
      return;
    }
    this.busy.set(method);
    this.error.set(null);
    try {
      await action();
      this.document.location.assign(this.location.prepareExternalUrl(this.next));
    } catch (error: unknown) {
      this.error.set(toApiProblem(error).message);
      this.password.set('');
    } finally {
      this.busy.set(null);
    }
  }
}
