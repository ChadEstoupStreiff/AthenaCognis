import { ChangeDetectionStrategy, Component, effect, model, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { SelectModule } from 'primeng/select';
import {
  type AudioInput,
  guessComputerAudio,
  listAudioInputs,
} from '../../core/meetings/audio-capture';
import { readPref, writePref } from '../../core/device/device-prefs';

/** Preference holding the device chosen last time. */
const DEVICE_PREF = 'meetings.computer-audio-device';

/** Pick the audio input carrying the computer audio (a loopback device such as BlackHole). */
@Component({
  selector: 'ac-audio-device-dialog',
  imports: [FormsModule, ButtonModule, DialogModule, SelectModule],
  template: `
    <p-dialog
      header="Record mic + computer audio"
      [modal]="true"
      [(visible)]="visible"
      [style]="{ width: 'min(520px, 96vw)' }"
    >
      <p class="ac-muted help">
        Browsers cannot capture the computer audio directly. Route it through a loopback device
        (macOS: BlackHole or Loopback, in a Multi-Output Device with your speakers; Windows:
        VB-Cable or Stereo Mix), then pick that device here.
      </p>
      @if (error(); as message) {
        <p class="error">{{ message }}</p>
      }
      <p-select
        [options]="inputs()"
        optionLabel="label"
        optionValue="deviceId"
        placeholder="Audio device"
        [loading]="loading()"
        [ngModel]="chosen()"
        (ngModelChange)="chosen.set($event)"
        styleClass="picker"
        ariaLabel="Audio device carrying the computer audio"
      />
      <ng-template #footer>
        <p-button
          label="Cancel"
          severity="secondary"
          [text]="true"
          (onClick)="visible.set(false)"
        />
        <p-button
          label="Record"
          icon="pi pi-microphone"
          [disabled]="chosen() === null"
          (onClick)="confirm()"
        />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .help {
      margin-top: 0;
    }
    .error {
      color: var(--p-red-500);
    }
    :host ::ng-deep .picker {
      width: 100%;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AudioDeviceDialogComponent {
  /** Whether the dialog shows. */
  readonly visible = model(false);
  /** Device id picked (the dialog closes). */
  readonly picked = output<string>();

  protected readonly inputs = signal<AudioInput[]>([]);
  protected readonly loading = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly chosen = signal<string | null>(null);

  /** List the inputs each time the dialog opens. */
  constructor() {
    effect(() => {
      if (this.visible()) {
        void this.load();
      }
    });
  }

  /** Emit the chosen device and remember it. */
  protected confirm(): void {
    const deviceId = this.chosen();
    if (deviceId === null) {
      return;
    }
    writePref(DEVICE_PREF, deviceId);
    this.visible.set(false);
    this.picked.emit(deviceId);
  }

  /** Load the inputs and preselect the likely loopback device. */
  private async load(): Promise<void> {
    this.loading.set(true);
    this.error.set(null);
    try {
      const inputs = await listAudioInputs();
      this.inputs.set(inputs);
      this.chosen.set(guessComputerAudio(inputs, readPref(DEVICE_PREF)));
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Cannot list the audio devices.');
    } finally {
      this.loading.set(false);
    }
  }
}
