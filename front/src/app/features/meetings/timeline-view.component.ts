import {
  afterNextRender,
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  input,
  output,
  resource,
  signal,
  viewChild,
} from '@angular/core';
import { MeetingsApi, type MeetingSegment } from '../../core/meetings/meetings.api';
import { colorSlot, formatClock, speakerLabels, speakerName } from './meeting-view';
import {
  columnPeaks,
  DEFAULT_ZOOM_SECONDS,
  tickStep,
  ZOOM_STEPS,
  zoomIndex,
  zoomLabel,
} from './timeline-model';
import type { Clip } from './transcript-view.component';
import { readPref, writePref } from '../../core/device/device-prefs';

const ROW_HEIGHT = 52;
const RULER_HEIGHT = 24;
const BLOCK_MARGIN = 6;
const MIN_BLOCK_PX = 2;
const ZOOM_STORAGE_KEY = 'meetings.timeline-zoom';
/** Keep this share of the view before the playhead when following it. */
const FOLLOW_LEAD = 0.1;
const WAVE_ALPHA = 0.45;
const LABEL_OFFSET_PX = 4;
const TICK_HEIGHT_PX = 8;
const LABEL_BASELINE_PX = 12;

/** One speaker row. */
interface TimelineRow {
  readonly label: string | null;
  readonly name: string;
  readonly color: number;
}

/** One speech block. */
interface TimelineBlock {
  readonly segment: MeetingSegment;
  readonly row: number;
  readonly color: number;
  readonly title: string;
}

/**
 * Zoom saved last time.
 *
 * @returns Seconds across the width.
 */
function storedZoom(): number {
  const value = Number(readPref(ZOOM_STORAGE_KEY));
  return ZOOM_STEPS.includes(value) ? value : DEFAULT_ZOOM_SECONDS;
}

/** Speaker timeline: one row per speaker, speech blocks over the waveform, zoom and scroll. */
@Component({
  selector: 'ac-timeline-view',
  templateUrl: './timeline-view.component.html',
  styleUrl: './timeline-view.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class TimelineViewComponent {
  private readonly api = inject(MeetingsApi);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly destroyRef = inject(DestroyRef);

  readonly meetingId = input.required<string>();
  readonly segments = input.required<readonly MeetingSegment[]>();
  readonly names = input.required<Readonly<Record<string, string>>>();
  /** Audio length in seconds. */
  readonly duration = input(0);
  readonly playable = input(false);
  readonly position = input(0);
  readonly clip = input<Clip | null>(null);
  readonly playClip = output<Clip>();
  readonly seekTo = output<number>();

  private readonly scroller = viewChild<ElementRef<HTMLElement>>('scroller');
  private readonly canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas');

  protected readonly zoomSteps = ZOOM_STEPS;
  protected readonly zoom = signal(storedZoom());
  protected readonly zoomStep = computed(() => zoomIndex(this.zoom()));
  protected readonly zoomText = computed(() => zoomLabel(this.zoom()));
  protected readonly rowHeight = ROW_HEIGHT;
  protected readonly rulerHeight = RULER_HEIGHT;
  protected readonly clock = formatClock;
  /** Visible width in pixels. */
  private readonly viewWidth = signal(0);
  private readonly scrollLeft = signal(0);

  private readonly peaks = resource({
    params: () => (this.playable() ? this.meetingId() : undefined),
    loader: ({ params }) => this.api.peaks(params),
  });

  private readonly labels = computed(() => speakerLabels(this.segments()));
  protected readonly rows = computed<TimelineRow[]>(() => {
    const rows: TimelineRow[] = this.labels().map((label) => ({
      label,
      name: speakerName(label, this.names()),
      color: colorSlot(label, this.labels()),
    }));
    if (this.segments().some((segment) => segment.speaker === null)) {
      rows.push({ label: null, name: rows.length ? 'Unknown' : 'Speech', color: -1 });
    }
    return rows;
  });
  protected readonly blocks = computed<TimelineBlock[]>(() => {
    const rowOf = new Map(this.rows().map((row, index) => [row.label, index]));
    return this.segments().map((segment) => ({
      segment,
      row: rowOf.get(segment.speaker) ?? 0,
      color: colorSlot(segment.speaker, this.labels()),
      title: `${speakerName(segment.speaker, this.names())} · ${formatClock(segment.start)}–${formatClock(segment.end)}\n${segment.text}`,
    }));
  });
  /** Audio length, at least the end of the last line. */
  private readonly length = computed(() =>
    Math.max(this.duration(), ...this.segments().map((segment) => segment.end), 1),
  );
  protected readonly pxPerSecond = computed(() => Math.max(this.viewWidth(), 1) / this.zoom());
  protected readonly totalWidth = computed(() =>
    Math.max(this.viewWidth(), Math.ceil(this.length() * this.pxPerSecond())),
  );
  protected readonly height = computed(() => RULER_HEIGHT + this.rows().length * ROW_HEIGHT);

  /** Track the view size, redraw on any change, follow the playhead. */
  constructor() {
    afterNextRender(() => {
      const element = this.scroller()?.nativeElement;
      if (element === undefined) {
        return;
      }
      const observer = new ResizeObserver(() => {
        this.viewWidth.set(element.clientWidth);
      });
      observer.observe(element);
      this.destroyRef.onDestroy(() => {
        observer.disconnect();
      });
    });
    effect(() => {
      this.draw();
    });
    effect(() => {
      this.follow(this.position());
    });
  }

  /**
   * Left offset of a time.
   *
   * @param seconds - Time.
   * @returns Pixels.
   */
  protected x(seconds: number): number {
    return seconds * this.pxPerSecond();
  }

  /**
   * Width of a block.
   *
   * @param segment - Line.
   * @returns Pixels.
   */
  protected widthOf(segment: MeetingSegment): number {
    return Math.max(MIN_BLOCK_PX, (segment.end - segment.start) * this.pxPerSecond());
  }

  /**
   * Top offset of a block.
   *
   * @param row - Row index.
   * @returns Pixels.
   */
  protected topOf(row: number): number {
    return RULER_HEIGHT + row * ROW_HEIGHT + BLOCK_MARGIN;
  }

  /**
   * Whether a block plays from its own click.
   *
   * @param segment - Line.
   * @returns True while it plays.
   */
  protected isPlaying(segment: MeetingSegment): boolean {
    const clip = this.clip();
    return clip !== null && clip.start === segment.start && clip.end === segment.end;
  }

  /**
   * Change the zoom from the slider (right = closer, fewer seconds across).
   *
   * @param event - Input event of the range.
   */
  protected setZoomReversed(event: Event): void {
    const position = Number((event.target as HTMLInputElement).value);
    const step = ZOOM_STEPS[ZOOM_STEPS.length - 1 - position];
    if (step === undefined) {
      return;
    }
    const element = this.scroller()?.nativeElement;
    if (element === undefined) {
      return;
    }
    const centre = (element.scrollLeft + element.clientWidth / 2) / this.pxPerSecond();
    this.zoom.set(step);
    writePref(ZOOM_STORAGE_KEY, String(step));
    requestAnimationFrame(() => {
      element.scrollLeft = centre * this.pxPerSecond() - element.clientWidth / 2;
    });
  }

  /** Redraw after a scroll. */
  protected onScroll(): void {
    this.scrollLeft.set(this.scroller()?.nativeElement.scrollLeft ?? 0);
  }

  /**
   * Jump to the clicked time.
   *
   * @param event - Click on the track.
   */
  protected seekAt(event: MouseEvent): void {
    const element = this.scroller()?.nativeElement;
    if (element === undefined || !this.playable()) {
      return;
    }
    const left = event.clientX - element.getBoundingClientRect().left + element.scrollLeft;
    this.seekTo.emit(Math.max(0, left / this.pxPerSecond()));
  }

  /**
   * Play one block.
   *
   * @param event - Click.
   * @param segment - Line.
   */
  protected play(event: MouseEvent, segment: MeetingSegment): void {
    event.stopPropagation();
    this.playClip.emit({ start: segment.start, end: segment.end });
  }

  /**
   * Scroll so the playhead stays in view.
   *
   * @param seconds - Player position.
   */
  private follow(seconds: number): void {
    const element = this.scroller()?.nativeElement;
    const left = seconds * this.pxPerSecond();
    const width = element?.clientWidth ?? 0;
    if (
      element !== undefined &&
      width > 0 &&
      (left < element.scrollLeft || left > element.scrollLeft + width)
    ) {
      element.scrollLeft = left - width * FOLLOW_LEAD;
    }
  }

  /** Draw the ruler and the waveform of the visible part. */
  private draw(): void {
    const canvas = this.canvas()?.nativeElement;
    if (canvas === undefined) {
      return;
    }
    const width = this.viewWidth();
    const height = this.height();
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    const context = canvas.getContext('2d');
    if (context === null || width === 0) {
      return;
    }
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    const style = getComputedStyle(this.host.nativeElement);
    this.drawRuler(context, width, style);
    this.drawWave(context, width, style);
  }

  /**
   * Draw time ticks and labels.
   *
   * @param context - Canvas context.
   * @param width - Visible pixels.
   * @param style - Host style (colors).
   */
  private drawRuler(
    context: CanvasRenderingContext2D,
    width: number,
    style: CSSStyleDeclaration,
  ): void {
    const scale = this.pxPerSecond();
    const start = this.scrollLeft() / scale;
    const step = tickStep(scale);
    context.fillStyle = style.getPropertyValue('--p-text-muted-color');
    context.font = `11px ${style.fontFamily}`;
    for (let tick = Math.floor(start / step) * step; tick <= start + width / scale; tick += step) {
      const x = (tick - start) * scale;
      context.fillRect(x, RULER_HEIGHT - TICK_HEIGHT_PX, 1, TICK_HEIGHT_PX);
      context.fillText(formatClock(tick), x + LABEL_OFFSET_PX, RULER_HEIGHT - LABEL_BASELINE_PX);
    }
  }

  /**
   * Draw the waveform in every row.
   *
   * @param context - Canvas context.
   * @param width - Visible pixels.
   * @param style - Host style (colors).
   */
  private drawWave(
    context: CanvasRenderingContext2D,
    width: number,
    style: CSSStyleDeclaration,
  ): void {
    const peaks = this.peaks.value();
    if (peaks === undefined) {
      return;
    }
    const secondsPerPixel = 1 / this.pxPerSecond();
    const columns = columnPeaks(
      peaks.peaks,
      peaks.per_second,
      { start: this.scrollLeft() * secondsPerPixel, secondsPerPixel },
      Math.ceil(width),
    );
    context.globalAlpha = WAVE_ALPHA;
    context.fillStyle = style.getPropertyValue('--p-text-muted-color');
    const half = ROW_HEIGHT / 2 - BLOCK_MARGIN;
    this.rows().forEach((_, row) => {
      const middle = RULER_HEIGHT + row * ROW_HEIGHT + ROW_HEIGHT / 2;
      columns.forEach((peak, x) => {
        const size = Math.max(1, peak * half);
        context.fillRect(x, middle - size, 1, size * 2);
      });
    });
    context.globalAlpha = 1;
  }
}
