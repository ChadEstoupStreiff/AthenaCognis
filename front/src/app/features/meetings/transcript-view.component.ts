import { NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, input, output } from '@angular/core';
import type { MeetingSegment } from '../../core/meetings/meetings.api';
import { NotifyService } from '../../core/notify/notify.service';
import { TimelineViewComponent } from './timeline-view.component';
import {
  colorSlot,
  formatClock,
  speakerIndex,
  speakerName,
  speakerRuns,
  type SpeakerRun,
  within,
} from './meeting-view';

/** How the transcript is laid out. */
export type TranscriptMode = 'lines' | 'turns' | 'chat' | 'timeline' | 'text';

/** View mode choices. */
export const TRANSCRIPT_MODES: readonly { value: TranscriptMode; label: string; icon: string }[] = [
  { value: 'lines', label: 'Lines', icon: 'pi pi-list' },
  { value: 'turns', label: 'Turns', icon: 'pi pi-align-left' },
  { value: 'chat', label: 'Chat', icon: 'pi pi-comments' },
  { value: 'timeline', label: 'Timeline', icon: 'pi pi-chart-bar' },
  { value: 'text', label: 'Text', icon: 'pi pi-file' },
];

/** Time span to play. */
export interface Clip {
  readonly start: number;
  readonly end: number;
}

/** Transcript in one of four layouts, with a play button per line or speaker turn. */
@Component({
  selector: 'ac-transcript-view',
  imports: [NgTemplateOutlet, TimelineViewComponent],
  templateUrl: './transcript-view.component.html',
  styleUrl: './transcript-view.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class TranscriptViewComponent {
  private readonly notify = inject(NotifyService);

  readonly meetingId = input.required<string>();
  readonly segments = input.required<readonly MeetingSegment[]>();
  /** Audio length in seconds. */
  readonly duration = input(0);
  readonly names = input.required<Readonly<Record<string, string>>>();
  readonly tentative = input('');
  readonly mode = input<TranscriptMode>('lines');
  /** Audio can be played. */
  readonly playable = input(false);
  /** Player position in seconds. */
  readonly position = input(0);
  /** Span being played by a play button, `null` when none. */
  readonly clip = input<Clip | null>(null);
  /** Play a span (or pause it when it is the one playing). */
  readonly playClip = output<Clip>();
  /** Jump the player to a position and keep playing. */
  readonly seekTo = output<number>();

  protected readonly clock = formatClock;
  protected readonly runs = computed(() => speakerRuns(this.segments()));
  private readonly labels = computed(() => [
    ...new Set(this.segments().flatMap((segment) => (segment.speaker ? [segment.speaker] : []))),
  ]);
  /** Plain text of the transcript (Text mode, copy). */
  protected readonly plain = computed(() =>
    this.runs()
      .map((run) => `${this.name(run.speaker)}: ${run.text}`)
      .join('\n\n'),
  );

  /**
   * Display name of a speaker.
   *
   * @param label - Speaker label.
   * @returns Name.
   */
  protected name(label: string | null): string {
    return speakerName(label, this.names());
  }

  /**
   * Color slot of a speaker.
   *
   * @param label - Speaker label.
   * @returns Slot 0–7, -1 when unknown.
   */
  protected colorOf(label: string | null): number {
    return colorSlot(label, this.labels());
  }

  /**
   * Whether the player is inside a span.
   *
   * @param span - Line or turn.
   * @returns True while it plays.
   */
  protected isCurrent(span: Clip): boolean {
    return within(this.position(), span);
  }

  /**
   * Whether a span is the one its play button started.
   *
   * @param span - Line or turn.
   * @returns True while that clip plays.
   */
  protected isPlaying(span: Clip): boolean {
    const clip = this.clip();
    return clip !== null && clip.start === span.start && clip.end === span.end;
  }

  /**
   * Chat side of a turn: first speaker left, the others right.
   *
   * @param run - Turn.
   * @returns True for the right side.
   */
  protected isRight(run: SpeakerRun): boolean {
    return speakerIndex(run.speaker, this.labels()) > 0;
  }

  /** Copy the plain transcript. */
  protected async copy(): Promise<void> {
    await navigator.clipboard.writeText(this.plain());
    this.notify.success('Transcript copied');
  }
}
