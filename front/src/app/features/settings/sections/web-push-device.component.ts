import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  OnInit,
  signal,
} from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { NotifyService } from '../../../core/notify/notify.service';
import { WebPushService, WebPushState } from '../../../core/notifications/web-push.service';

/** Hint shown under "This device" for each push state. */
const HINTS: Record<WebPushState, string> = {
  unsupported: 'This browser has no Web Push (HTTPS needed, or an older browser).',
  'needs-install':
    'On iPhone / iPad: Share → Add to Home Screen, open the app from there, then enable push here.',
  denied: 'Notifications are blocked for this site: allow them in the browser or system settings.',
  off: 'Receive “Web push” endpoint messages on this device, even with the app closed.',
  on: 'This device receives “Web push” endpoint messages.',
};

/** Subscribe or unsubscribe this browser / installed app to Web Push. */
@Component({
  selector: 'ac-web-push-device',
  imports: [ButtonModule],
  template: `
    <div class="row" data-keywords="push phone iphone android home screen pwa device browser">
      <div class="label">
        <strong>This device</strong><small class="ac-muted">{{ hint() }}</small>
      </div>
      @if (push.state() === 'on') {
        <p-button
          label="Disable push"
          icon="pi pi-bell-slash"
          size="small"
          severity="secondary"
          [outlined]="true"
          [loading]="busy()"
          (onClick)="toggle(false)"
        />
      } @else if (push.state() === 'off') {
        <p-button
          label="Enable push"
          icon="pi pi-bell"
          size="small"
          [loading]="busy()"
          (onClick)="toggle(true)"
        />
      }
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class WebPushDeviceComponent implements OnInit {
  protected readonly push = inject(WebPushService);
  private readonly notify = inject(NotifyService);
  protected readonly busy = signal(false);
  protected readonly hint = computed(() => HINTS[this.push.state()]);

  /**
   * Read the push state of this device.
   */
  ngOnInit(): void {
    void this.push.refresh().catch(() => {
      this.push.state.set('unsupported');
    });
  }

  /**
   * Enable or disable push on this device.
   *
   * @param enable - True to subscribe.
   * @returns Nothing.
   */
  protected async toggle(enable: boolean): Promise<void> {
    this.busy.set(true);
    try {
      await (enable ? this.push.enable() : this.push.disable());
    } catch (error) {
      this.notify.error('Web push failed', error instanceof Error ? error.message : String(error));
    } finally {
      this.busy.set(false);
    }
  }
}
