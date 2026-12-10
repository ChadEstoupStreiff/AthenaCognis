const FIVE_SECONDS = 5;
const TEN_SECONDS = 10;
const FIFTEEN_SECONDS = 15;
const HALF_MINUTE = 30;
const MINUTE = 60;
const TWO_MINUTES = 120;
const FIVE_MINUTES = 300;
const TEN_MINUTES = 600;
const QUARTER_HOUR = 900;
const HALF_HOUR = 1800;
const HOUR = 3600;

/** Seconds shown across the full width, slider steps. */
export const ZOOM_STEPS: readonly number[] = [
  HALF_MINUTE,
  MINUTE,
  TWO_MINUTES,
  FIVE_MINUTES,
  TEN_MINUTES,
  QUARTER_HOUR,
  HALF_HOUR,
  HOUR,
];
/** Default: 5 minutes across the width. */
export const DEFAULT_ZOOM_SECONDS = FIVE_MINUTES;
/** Wanted pixels between two ruler ticks. */
const TICK_TARGET_PX = 90;
/** Tick spacings to choose from, in seconds. */
const TICK_STEPS: readonly number[] = [
  1,
  2,
  FIVE_SECONDS,
  TEN_SECONDS,
  FIFTEEN_SECONDS,
  ...ZOOM_STEPS,
];

/**
 * Slider position of a zoom level.
 *
 * @param seconds - Seconds across the width.
 * @returns Step index (closest step).
 */
export function zoomIndex(seconds: number): number {
  let best = 0;
  ZOOM_STEPS.forEach((step, index) => {
    if (Math.abs(step - seconds) < Math.abs((ZOOM_STEPS[best] ?? 0) - seconds)) {
      best = index;
    }
  });
  return best;
}

/**
 * Label of a zoom level.
 *
 * @param seconds - Seconds across the width.
 * @returns "30 s", "5 min", "1 h".
 */
export function zoomLabel(seconds: number): string {
  if (seconds >= HOUR) {
    return `${seconds / HOUR} h`;
  }
  return seconds >= MINUTE ? `${seconds / MINUTE} min` : `${seconds} s`;
}

/**
 * Seconds between ruler ticks for a scale.
 *
 * @param pxPerSecond - Pixels per second.
 * @returns Smallest step at least TICK_TARGET_PX apart.
 */
export function tickStep(pxPerSecond: number): number {
  const fallback = TICK_STEPS[TICK_STEPS.length - 1] ?? 1;
  return TICK_STEPS.find((step) => step * pxPerSecond >= TICK_TARGET_PX) ?? fallback;
}

/**
 * Loudest peak under each pixel column of a view.
 *
 * @param peaks - Peaks in [0, 1].
 * @param perSecond - Peaks per second.
 * @param range - First second and seconds per pixel.
 * @param range.start - Second at the left edge.
 * @param range.secondsPerPixel - Seconds covered by one pixel.
 * @param width - Pixels.
 * @returns One value per pixel (0 past the end).
 */
export function columnPeaks(
  peaks: readonly number[],
  perSecond: number,
  range: { start: number; secondsPerPixel: number },
  width: number,
): number[] {
  const columns: number[] = [];
  for (let x = 0; x < width; x++) {
    const from = Math.floor((range.start + x * range.secondsPerPixel) * perSecond);
    const to = Math.max(
      from + 1,
      Math.floor((range.start + (x + 1) * range.secondsPerPixel) * perSecond),
    );
    let peak = 0;
    for (let index = Math.max(0, from); index < Math.min(to, peaks.length); index++) {
      peak = Math.max(peak, peaks[index] ?? 0);
    }
    columns.push(peak);
  }
  return columns;
}
