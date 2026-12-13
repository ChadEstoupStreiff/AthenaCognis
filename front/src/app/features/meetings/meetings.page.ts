import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  inject,
  signal,
} from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ButtonModule } from 'primeng/button';
import { MessageModule } from 'primeng/message';
import { SelectModule } from 'primeng/select';
import { TagModule } from 'primeng/tag';
import { TooltipModule } from 'primeng/tooltip';
import { type CaptureMode } from '../../core/meetings/audio-capture';
import { deviceAudioUnsupported, tabAudioUnsupported } from '../../core/meetings/browser-support';
import { ChunkSender } from '../../core/meetings/chunk-sender';
import { MeetingRecorder } from '../../core/meetings/meeting-recorder';
import {
  type MeetingSource,
  MeetingsApi,
  type MeetingSummary,
} from '../../core/meetings/meetings.api';
import { CatalogStore } from '../../core/catalog/catalog.store';
import { NotifyService } from '../../core/notify/notify.service';
import { SettingsStore } from '../../core/settings/settings.store';
import { recordingUnavailableReason } from '../capture/voice-recorder';
import { PageHeaderComponent } from '../../shared/ui/page-header.component';
import { AudioDeviceDialogComponent } from './audio-device-dialog.component';
import { RecorderBarComponent } from './recorder-bar.component';
import { formatClock, STATUS_LOOK } from './meeting-view';

const POLL_MS = 5000;
const TAG_SETTING = 'meeting_tag';
const KIND_ICONS: Readonly<Record<MeetingSource, string>> = {
  live: 'pi pi-microphone',
  upload: 'pi pi-file',
  library: 'pi pi-tag',
};

/** Meetings: record or upload, then the list of meetings. */
@Component({
  selector: 'ac-meetings-page',
  imports: [
    DatePipe,
    FormsModule,
    RouterLink,
    SelectModule,
    ButtonModule,
    MessageModule,
    TagModule,
    TooltipModule,
    AudioDeviceDialogComponent,
    PageHeaderComponent,
    RecorderBarComponent,
  ],
  templateUrl: './meetings.page.html',
  styleUrl: './meetings.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MeetingsPage {
  private readonly api = inject(MeetingsApi);
  private readonly router = inject(Router);
  private readonly notify = inject(NotifyService);
  protected readonly recorder = inject(MeetingRecorder);
  protected readonly sender = inject(ChunkSender);
  private readonly settings = inject(SettingsStore);
  private readonly catalog = inject(CatalogStore);

  protected readonly meetings = signal<readonly MeetingSummary[]>([]);
  protected readonly loaded = signal(false);
  protected readonly uploading = signal(false);
  protected readonly tabUnsupported = tabAudioUnsupported();
  protected readonly deviceUnsupported = deviceAudioUnsupported();
  protected readonly pickingDevice = signal(false);
  protected readonly unavailable = recordingUnavailableReason();
  protected readonly look = STATUS_LOOK;
  protected readonly kindIcon = KIND_ICONS;
  protected readonly clock = formatClock;
  protected readonly busy = computed(() => this.recorder.active() || this.uploading());
  protected readonly tags = computed(() => this.catalog.tagList().map((tag) => tag.name));
  /** Tag whose library audio and video are listed here. */
  protected readonly linkedTag = computed(() => {
    const value = this.settings.values()[TAG_SETTING];
    return typeof value === 'string' && value !== '' ? value : null;
  });
  /** Tagged files not transcribed yet. */
  protected readonly newCount = computed(
    () => this.meetings().filter((item) => item.status === 'new').length,
  );
  protected readonly queueing = signal(false);

  /** Load the list and refresh it while meetings record or process. */
  constructor() {
    void this.reload();
    const timer = setInterval(() => {
      if (
        this.meetings().some((item) => item.status === 'recording' || item.status === 'processing')
      ) {
        void this.reload();
      }
    }, POLL_MS);
    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
    });
  }

  /**
   * Start recording and open the new meeting.
   *
   * @param mode - Microphone only, or with a shared tab or an audio device.
   * @param deviceId - Input carrying the computer audio ('mic-device' only).
   */
  protected async record(mode: CaptureMode, deviceId: string | null = null): Promise<void> {
    try {
      const id = await this.recorder.start(mode, deviceId);
      await this.router.navigate(['/meetings', id]);
    } catch (error) {
      this.notify.error('Cannot start recording', error instanceof Error ? error.message : '');
    }
  }

  /**
   * Upload an audio or video file as a meeting.
   *
   * @param event - Change event of the file input.
   */
  protected async upload(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (file === undefined) {
      return;
    }
    this.uploading.set(true);
    try {
      const meeting = await this.api.upload(file);
      await this.router.navigate(['/meetings', meeting.id]);
    } finally {
      this.uploading.set(false);
    }
  }

  /**
   * Link a tag: its library audio and video files show up here.
   *
   * @param tag - Tag, `null` to unlink.
   */
  protected async linkTag(tag: string | null): Promise<void> {
    await this.settings.set(TAG_SETTING, tag ?? '');
    await this.reload();
  }

  /** Queue the transcription of every tagged file not transcribed yet. */
  protected async transcribeNew(): Promise<void> {
    this.queueing.set(true);
    try {
      const queued = await this.api.processNew();
      this.notify.info(`${queued} file${queued === 1 ? '' : 's'} queued for transcription`);
      await this.reload();
    } finally {
      this.queueing.set(false);
    }
  }

  /** Reload the list. */
  private async reload(): Promise<void> {
    this.meetings.set(await this.api.list());
    this.loaded.set(true);
  }
}
