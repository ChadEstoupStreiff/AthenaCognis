import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  inject,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { RemoteAccessStatus } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { MessageModule } from 'primeng/message';
import { PasswordModule } from 'primeng/password';
import { TagModule } from 'primeng/tag';
import { toApiProblem } from '../../../core/api/api-error';
import { NotifyService } from '../../../core/notify/notify.service';
import { RemoteAccessApi } from '../../../core/remote/remote-access.api';
import { isSettling, isSignedIn, stateTag } from '../remote-access-view';

/** Refresh period while signing in or connecting. */
const POLL_INTERVAL_MS = 3000;
const DEFAULT_HOSTNAME = 'athenacognis';
const ADMIN_KEYS_URL = 'https://login.tailscale.com/admin/settings/keys';
const ADMIN_DNS_URL = 'https://login.tailscale.com/admin/dns';
const DOWNLOAD_URL = 'https://tailscale.com/download';

/** Tailscale remote access: reach the app from a phone or laptop anywhere. */
@Component({
  selector: 'ac-remote-access-section',
  imports: [FormsModule, ButtonModule, InputTextModule, MessageModule, PasswordModule, TagModule],
  template: `
    <section
      class="group"
      id="remote"
      data-keywords="tailscale vpn network phone mobile tablet access internet url address outside home"
    >
      <div class="heading">
        <h2>Remote access</h2>
        <p-tag [severity]="tag().severity" [value]="tag().label" />
      </div>
      <p class="intro ac-muted">
        Open the app from your phone or laptop wherever this computer is, through your private
        <a [href]="downloadUrl" target="_blank" rel="noopener noreferrer">Tailscale</a> network.
        Nothing is exposed to the internet: only devices signed in to your Tailscale account can
        connect. Off by default.
      </p>

      @if (status(); as current) {
        @if (current.reason) {
          <p-message class="hint" severity="warn" size="small" icon="pi pi-info-circle">
            {{ current.reason }}
            @if (current.state === 'Running' && !current.https) {
              <a [href]="dnsUrl" target="_blank" rel="noopener noreferrer">DNS settings</a>
            }
          </p-message>
        }

        @if (current.available) {
          @if (current.enabled && current.url) {
            <div class="row stacked">
              <div class="label">
                <strong>Address</strong>
                <small class="ac-muted"
                  >Open it on any device signed in to Tailscale ({{ current.tailnet }}).</small
                >
              </div>
              <div class="inline">
                <a [href]="current.url" target="_blank" rel="noopener noreferrer"
                  ><code>{{ current.url }}</code></a
                >
                <p-button
                  icon="pi pi-copy"
                  size="small"
                  [text]="true"
                  ariaLabel="Copy address"
                  (onClick)="copy(current.url)"
                />
              </div>
            </div>
          }

          @if (current.login_url) {
            <div class="row stacked">
              <div class="label">
                <strong>Sign in to Tailscale</strong>
                <small class="ac-muted">Approve this computer; the page updates by itself.</small>
              </div>
              <a [href]="current.login_url" target="_blank" rel="noopener noreferrer">
                <p-button label="Open sign-in page" icon="pi pi-external-link" size="small" />
              </a>
            </div>
          }

          @if (!current.enabled) {
            <div class="row">
              <div class="label">
                <strong>Device name</strong>
                <small class="ac-muted">Part of the address: name.your-tailnet.ts.net.</small>
              </div>
              <input pInputText type="text" [(ngModel)]="hostname" [placeholder]="defaultName" />
            </div>
            @if (!signedIn()) {
              <div class="row">
                <div class="label">
                  <strong>Auth key (optional)</strong>
                  <small class="ac-muted"
                    >From the
                    <a [href]="keysUrl" target="_blank" rel="noopener noreferrer">admin console</a>.
                    Empty: sign in with your browser.</small
                  >
                </div>
                <p-password
                  [(ngModel)]="authKey"
                  [feedback]="false"
                  [toggleMask]="true"
                  placeholder="tskey-auth-…"
                />
              </div>
            }
          }

          <div class="row stacked">
            <div class="inline">
              @if (current.enabled) {
                <p-button
                  label="Disable"
                  icon="pi pi-power-off"
                  size="small"
                  severity="secondary"
                  [outlined]="true"
                  [loading]="busy()"
                  (onClick)="disable()"
                />
              } @else {
                <p-button
                  label="Enable remote access"
                  icon="pi pi-globe"
                  size="small"
                  [loading]="busy()"
                  (onClick)="enable()"
                />
              }
              @if (signedIn()) {
                <p-button
                  label="Sign out of Tailscale"
                  icon="pi pi-sign-out"
                  size="small"
                  severity="danger"
                  [text]="true"
                  [disabled]="busy()"
                  (onClick)="logout()"
                />
              }
            </div>
          </div>

          <h3 class="subhead">On your phone</h3>
          <ol class="ac-muted steps">
            <li>
              Install the
              <a [href]="downloadUrl" target="_blank" rel="noopener noreferrer">Tailscale app</a>
              and sign in with the same account.
            </li>
            <li>Turn Tailscale on, then open the address above.</li>
            <li>
              Passkeys are tied to the address: register one again from the new address if you use
              them.
            </li>
          </ol>
        }
      }
    </section>
  `,
  styles: `
    .steps {
      margin: 0;
      padding-left: 20px;
      line-height: 1.6;
    }
  `,
  styleUrl: './section.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RemoteAccessSectionComponent {
  private readonly api = inject(RemoteAccessApi);
  private readonly notify = inject(NotifyService);

  protected readonly status = signal<RemoteAccessStatus | null>(null);
  protected readonly busy = signal(false);
  protected readonly tag = computed(() => stateTag(this.status()));
  protected readonly signedIn = computed(() => isSignedIn(this.status()));
  protected hostname = '';
  protected authKey = '';

  protected readonly defaultName = DEFAULT_HOSTNAME;
  protected readonly keysUrl = ADMIN_KEYS_URL;
  protected readonly dnsUrl = ADMIN_DNS_URL;
  protected readonly downloadUrl = DOWNLOAD_URL;

  /** Load the state, then refresh it while a sign-in or connection is in progress. */
  constructor() {
    void this.refresh();
    const timer = setInterval(() => {
      if (isSettling(this.status())) {
        void this.refresh();
      }
    }, POLL_INTERVAL_MS);
    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
    });
  }

  /** Join the tailnet with the typed name and optional key. */
  protected async enable(): Promise<void> {
    await this.change(() =>
      this.api.enable({ hostname: this.hostname || DEFAULT_HOSTNAME, auth_key: this.authKey }),
    );
    this.authKey = '';
  }

  /** Leave the tailnet, keeping the sign-in. */
  protected async disable(): Promise<void> {
    await this.change(() => this.api.disable());
  }

  /** Remove this computer from the tailnet. */
  protected async logout(): Promise<void> {
    await this.change(() => this.api.logout());
  }

  /**
   * Copy the address to the clipboard.
   *
   * @param url - Address.
   */
  protected async copy(url: string): Promise<void> {
    await navigator.clipboard.writeText(url);
    this.notify.success('Address copied');
  }

  /** Fetch the state; a failure keeps the previous one. */
  private async refresh(): Promise<void> {
    try {
      const current = await this.api.status();
      this.status.set(current);
      this.hostname ||= current.hostname;
    } catch {
      // Backend unreachable: keep the last known state.
    }
  }

  /**
   * Run a change and show its result or error.
   *
   * @param action - Backend call returning the new state.
   */
  private async change(action: () => Promise<RemoteAccessStatus>): Promise<void> {
    this.busy.set(true);
    try {
      this.status.set(await action());
    } catch (error) {
      this.notify.error('Remote access', toApiProblem(error).message);
    } finally {
      this.busy.set(false);
    }
  }
}
