import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { DeviceInfo } from '@domain/contracts';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { TagModule } from 'primeng/tag';
import { deviceLabel } from '../../../core/auth/device-label';
import { flushPrefs } from '../../../core/device/device-prefs';
import { DevicesApi } from '../../../core/device/devices.api';
import { NotifyService } from '../../../core/notify/notify.service';

/** Device with its display name. */
interface DeviceRow extends DeviceInfo {
  /** Given name, else browser and system. */
  readonly name: string;
}

/** Devices: each keeps its own theme, appearance and panel sizes; defaults of new devices. */
@Component({
  selector: 'ac-devices-section',
  imports: [DatePipe, FormsModule, ButtonModule, InputTextModule, TagModule],
  template: `
    <section
      class="group"
      id="devices"
      data-keywords="device browser theme appearance look default preferences computer phone"
    >
      <h2>Devices</h2>
      <p class="ac-muted intro">
        Each browser keeps its own theme, appearance and panel sizes, saved on the server. Search
        history is shared by every device.
      </p>
      <div class="row">
        <div class="label">
          <strong>Defaults for new devices</strong>
          <small class="ac-muted">{{
            hasDefault()
              ? 'New devices start with the saved look.'
              : 'New devices start with the built-in look (theme follows the system).'
          }}</small>
        </div>
        <div class="inline">
          <p-button
            label="Use this device's look"
            size="small"
            [outlined]="true"
            [disabled]="currentId() === null"
            (onClick)="saveDefault()"
          />
          @if (hasDefault()) {
            <p-button label="Clear" size="small" [text]="true" (onClick)="clearDefault()" />
          }
        </div>
      </div>
      <ul class="devices">
        @for (device of rows(); track device.id) {
          <li>
            <i
              class="pi"
              [class.pi-mobile]="isMobile(device)"
              [class.pi-desktop]="!isMobile(device)"
              aria-hidden="true"
            ></i>
            <div class="label">
              @if (editingId() === device.id) {
                <input
                  pInputText
                  pSize="small"
                  aria-label="Device name"
                  [placeholder]="defaultName(device)"
                  [(ngModel)]="draftLabel"
                  (keydown.enter)="saveLabel(device)"
                  (keydown.escape)="editingId.set(null)"
                />
              } @else {
                <strong
                  >{{ device.name }}
                  @if (device.current) {
                    <p-tag value="This device" severity="info" />
                  }
                </strong>
              }
              <small class="ac-muted" [title]="device.user_agent">
                active {{ device.last_seen | date: 'short' }} · first seen
                {{ device.created | date: 'mediumDate' }}
              </small>
            </div>
            @if (editingId() === device.id) {
              <p-button
                icon="pi pi-check"
                size="small"
                [text]="true"
                [rounded]="true"
                ariaLabel="Save name"
                (onClick)="saveLabel(device)"
              />
            } @else {
              <p-button
                icon="pi pi-pencil"
                size="small"
                severity="secondary"
                [text]="true"
                [rounded]="true"
                [ariaLabel]="'Rename ' + device.name"
                (onClick)="startRename(device)"
              />
            }
            <p-button
              icon="pi pi-trash"
              size="small"
              severity="secondary"
              [text]="true"
              [rounded]="true"
              [ariaLabel]="'Forget ' + device.name"
              (onClick)="forget(device)"
            />
          </li>
        } @empty {
          <li class="ac-muted">No device yet.</li>
        }
      </ul>
    </section>
  `,
  styleUrl: './section.scss',
  styles: `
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
        display: flex;
        flex: 1;
        flex-direction: column;
        gap: 2px;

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
export class DevicesSectionComponent {
  private readonly api = inject(DevicesApi);
  private readonly notify = inject(NotifyService);
  private readonly confirm = inject(ConfirmationService);

  private readonly devices = signal<readonly DeviceInfo[]>([]);
  protected readonly hasDefault = signal(false);
  /** Device whose name is being edited, or null. */
  protected readonly editingId = signal<string | null>(null);
  protected draftLabel = '';

  protected readonly rows = computed<readonly DeviceRow[]>(() =>
    this.devices().map((device) => ({
      ...device,
      name: device.label || this.defaultName(device),
    })),
  );
  protected readonly currentId = computed(
    () => this.devices().find((device) => device.current)?.id ?? null,
  );

  /** Load the devices. */
  constructor() {
    void this.reload();
  }

  /**
   * Name shown when none was given: browser and system.
   *
   * @param device - Device.
   * @returns Label, e.g. "Chrome on Linux".
   */
  protected defaultName(device: DeviceInfo): string {
    return deviceLabel(device.user_agent);
  }

  /**
   * Whether a device is a phone or tablet.
   *
   * @param device - Device.
   * @returns True for mobile user agents.
   */
  protected isMobile(device: DeviceInfo): boolean {
    return /Mobile|Android|iPhone|iPad/.test(device.user_agent);
  }

  /**
   * Start editing a device name.
   *
   * @param device - Device.
   */
  protected startRename(device: DeviceInfo): void {
    this.draftLabel = device.label;
    this.editingId.set(device.id);
  }

  /**
   * Save the edited device name.
   *
   * @param device - Device.
   * @returns Nothing.
   */
  protected async saveLabel(device: DeviceInfo): Promise<void> {
    await this.api.rename(device.id, this.draftLabel);
    this.editingId.set(null);
    await this.reload();
  }

  /**
   * Ask, then forget a device and its preferences.
   *
   * @param device - Device.
   */
  protected forget(device: DeviceRow): void {
    this.confirm.confirm({
      header: 'Forget device',
      message: `Forget ${device.name}? Its theme, appearance and panel sizes are deleted; it starts from the defaults on its next visit.`,
      acceptLabel: 'Forget',
      rejectLabel: 'Cancel',
      acceptButtonStyleClass: 'p-button-danger',
      accept: () => void this.forgetNow(device),
    });
  }

  /**
   * Save this device's look as the defaults of new devices (pending changes sent first).
   *
   * @returns Nothing.
   */
  protected async saveDefault(): Promise<void> {
    const id = this.currentId();
    if (id === null) {
      return;
    }
    await flushPrefs();
    await this.api.setDefault(id);
    this.hasDefault.set(true);
    this.notify.info('New devices will start with this look');
  }

  /**
   * Let new devices start from the built-in look.
   *
   * @returns Nothing.
   */
  protected async clearDefault(): Promise<void> {
    await this.api.clearDefault();
    this.hasDefault.set(false);
  }

  /**
   * Forget a device, then refresh the list.
   *
   * @param device - Device.
   * @returns Nothing.
   */
  private async forgetNow(device: DeviceRow): Promise<void> {
    await this.api.remove(device.id);
    this.notify.info(`${device.name} forgotten`);
    await this.reload();
  }

  /**
   * Load the devices and the defaults state.
   *
   * @returns Nothing.
   */
  private async reload(): Promise<void> {
    const list = await this.api.list();
    this.devices.set(list.devices);
    this.hasDefault.set(list.has_default);
  }
}
