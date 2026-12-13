import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ButtonModule } from 'primeng/button';
import { ChunkSender } from '../../core/meetings/chunk-sender';
import { MeetingRecorder } from '../../core/meetings/meeting-recorder';
import { NotifyService } from '../../core/notify/notify.service';
import { formatClock } from './meeting-view';

/** Banner of the running recording: time, unsent audio, stop. */
@Component({
  selector: 'ac-recorder-bar',
  imports: [RouterLink, ButtonModule],
  template: `
    @if (recorder.meetingId(); as id) {
      <div class="bar" role="status">
        <span class="rec" aria-hidden="true"></span>
        <strong>{{ stateLabel() }}</strong>
        <span class="clock">{{ clock(recorder.elapsed()) }}</span>
        @if (recorder.mode() === 'mic-tab') {
          <span class="ac-muted">Mic + tab</span>
        } @else if (recorder.mode() === 'mic-device') {
          <span class="ac-muted">Mic + computer audio</span>
        }
        @if (sender.unsent() > 1) {
          <span class="ac-muted" [class.warn]="sender.failures() > 0">
            {{ sender.unsent() }} chunks waiting to upload{{
              sender.failures() > 0 ? ' (server unreachable, retrying)' : ''
            }}
          </span>
        }
        @if (recorder.notice(); as notice) {
          <span class="warn">{{ notice }}</span>
        }
        <span class="spacer"></span>
        @if (showLink()) {
          <a [routerLink]="['/meetings', id]" class="open">Open meeting</a>
        }
        <p-button
          label="Stop"
          icon="pi pi-stop-circle"
          severity="danger"
          size="small"
          [loading]="recorder.state() === 'stopping'"
          [disabled]="recorder.state() !== 'recording'"
          (onClick)="stop()"
        />
      </div>
    }
  `,
  styles: `
    .bar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
      margin-bottom: 16px;
      padding: 10px 14px;
      border: 1px solid var(--p-red-300);
      border-radius: var(--ac-radius);
      background: color-mix(in srgb, var(--p-red-500) 8%, var(--ac-panel-background));
    }
    .rec {
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: var(--p-red-500);
      animation: blink 1.2s ease-in-out infinite;
    }
    .clock {
      font-variant-numeric: tabular-nums;
    }
    .warn {
      color: var(--p-orange-500);
    }
    .spacer {
      flex: 1;
    }
    @keyframes blink {
      50% {
        opacity: 0.25;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RecorderBarComponent {
  protected readonly recorder = inject(MeetingRecorder);
  protected readonly sender = inject(ChunkSender);
  private readonly notify = inject(NotifyService);
  protected readonly clock = formatClock;

  /**
   * Whether to link to the recorded meeting (hidden on its own page).
   *
   * @returns True to show the link.
   */
  protected showLink(): boolean {
    const id = this.recorder.meetingId();
    return id !== null && !location.pathname.endsWith(`/meetings/${id}`);
  }

  /**
   * Label of the recorder state.
   *
   * @returns Label.
   */
  protected stateLabel(): string {
    switch (this.recorder.state()) {
      case 'starting':
        return 'Starting…';
      case 'stopping':
        return 'Sending the last audio…';
      case 'recording':
      case 'idle':
        return 'Recording';
    }
  }

  /** Stop the recording; the final pass starts once all audio is uploaded. */
  protected async stop(): Promise<void> {
    try {
      await this.recorder.stop();
    } catch (error) {
      this.notify.error(
        'Could not stop the recording',
        error instanceof Error ? error.message : '',
      );
    }
  }
}
