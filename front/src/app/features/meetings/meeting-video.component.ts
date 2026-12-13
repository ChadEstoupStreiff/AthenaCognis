import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  type ElementRef,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { TooltipModule } from 'primeng/tooltip';
import { readPref, writePref } from '../../core/device/device-prefs';
import { saveBlob } from '../../core/files/files.api';
import type { MeetingSegment } from '../../core/meetings/meetings.api';
import { colorSlot, speakerName } from './meeting-view';
import { activeCues, speakerKey, toSrt, toWebVtt } from './subtitles';

/** Preference: subtitles shown on the video ("0" hides them). */
const SUBTITLES_PREF = 'meetings.subtitles';
const VTT_TYPE = 'text/vtt;charset=utf-8';
const SRT_TYPE = 'application/x-subrip;charset=utf-8';

/** Speaker toggle under the video. */
interface SpeakerToggle {
  readonly key: string;
  readonly name: string;
  readonly color: number;
  readonly shown: boolean;
}

/** Meeting video with subtitles per speaker (colored names, per-speaker toggles, downloads). */
@Component({
  selector: 'ac-meeting-video',
  imports: [ButtonModule, TooltipModule],
  templateUrl: './meeting-video.component.html',
  styleUrl: './meeting-video.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MeetingVideoComponent {
  /** Video URL. */
  readonly src = input.required<string>();
  /** Base of the downloaded subtitle files. */
  readonly title = input.required<string>();
  readonly segments = input.required<readonly MeetingSegment[]>();
  /** Names given by the user. */
  readonly names = input.required<Readonly<Record<string, string>>>();
  /** Every speaker label, in order of appearance (colors). */
  readonly labels = input.required<readonly string[]>();
  /** Native timeupdate events of the video. */
  readonly timeChange = output<Event>();
  /** Whether the video plays. */
  readonly playingChange = output<boolean>();

  protected readonly position = signal(0);
  protected readonly subtitlesOn = signal(readPref(SUBTITLES_PREF) !== '0');
  protected readonly hidden = signal<ReadonlySet<string>>(new Set());
  protected readonly fullscreen = signal(false);
  protected readonly failed = signal(false);
  protected readonly cues = computed(() =>
    activeCues(this.segments(), this.position(), this.hidden(), this.names(), this.labels()),
  );
  protected readonly speakers = computed<SpeakerToggle[]>(() => {
    const keys = [...this.labels()];
    if (this.segments().some((line) => line.speaker === null)) {
      keys.push(speakerKey(null));
    }
    return keys.map((key) => {
      const label = key === speakerKey(null) ? null : key;
      return {
        key,
        name: speakerName(label, this.names()),
        color: colorSlot(label, this.labels()),
        shown: !this.hidden().has(key),
      };
    });
  });
  /** WebVTT of the native track (native fullscreen and picture-in-picture). */
  protected readonly trackUrl = signal<string | null>(null);

  private readonly frame = viewChild.required<ElementRef<HTMLElement>>('frame');
  private readonly video = viewChild.required<ElementRef<HTMLVideoElement>>('video');

  /** Follow fullscreen changes and keep the native track in step with the transcript. */
  constructor() {
    const onFullscreen = (): void => {
      this.syncFullscreen();
    };
    document.addEventListener('fullscreenchange', onFullscreen);
    inject(DestroyRef).onDestroy(() => {
      document.removeEventListener('fullscreenchange', onFullscreen);
    });
    effect((onCleanup) => {
      const url = URL.createObjectURL(
        new Blob([toWebVtt(this.segments(), this.names())], { type: VTT_TYPE }),
      );
      this.trackUrl.set(url);
      onCleanup(() => {
        URL.revokeObjectURL(url);
      });
    });
  }

  /**
   * Video element, for seeking and clips.
   *
   * @returns Element.
   */
  element(): HTMLVideoElement {
    return this.video().nativeElement;
  }

  /**
   * Track the position and pass the event on.
   *
   * @param event - timeupdate event.
   */
  protected onTime(event: Event): void {
    this.position.set((event.target as HTMLVideoElement).currentTime);
    this.timeChange.emit(event);
  }

  /** Show or hide every subtitle. */
  protected toggleSubtitles(): void {
    const shown = !this.subtitlesOn();
    this.subtitlesOn.set(shown);
    writePref(SUBTITLES_PREF, shown ? '1' : '0');
    this.syncNativeTrack();
  }

  /**
   * Show or hide one speaker's subtitles.
   *
   * @param key - Speaker key.
   */
  protected toggleSpeaker(key: string): void {
    const next = new Set(this.hidden());
    if (!next.delete(key)) {
      next.add(key);
    }
    this.hidden.set(next);
  }

  /** Fullscreen the video with its subtitles, or leave fullscreen. */
  protected async toggleFullscreen(): Promise<void> {
    if (document.fullscreenElement !== null) {
      await document.exitFullscreen();
      return;
    }
    await this.frame().nativeElement.requestFullscreen();
  }

  /**
   * Download the subtitles.
   *
   * @param format - WebVTT or SRT.
   */
  protected download(format: 'vtt' | 'srt'): void {
    const text =
      format === 'vtt'
        ? toWebVtt(this.segments(), this.names())
        : toSrt(this.segments(), this.names());
    saveBlob(
      new Blob([text], { type: format === 'vtt' ? VTT_TYPE : SRT_TYPE }),
      `${this.title()}.${format}`,
    );
  }

  /** Native track: shown only where the overlay cannot be (native fullscreen, picture-in-picture). */
  protected syncNativeTrack(): void {
    const track = Array.from(this.element().textTracks).at(0);
    if (track === undefined) {
      return;
    }
    const native =
      document.fullscreenElement === this.element() ||
      document.pictureInPictureElement === this.element();
    track.mode = native && this.subtitlesOn() ? 'showing' : 'hidden';
  }

  /** Update the fullscreen flag and the native track. */
  private syncFullscreen(): void {
    this.fullscreen.set(document.fullscreenElement === this.frame().nativeElement);
    this.syncNativeTrack();
  }
}
