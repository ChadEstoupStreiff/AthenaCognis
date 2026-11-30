/** Hold time that turns a press into a long press. */
export const LONG_PRESS_MS = 500;
/** Pointer travel that cancels a long press (the user is scrolling or dragging). */
export const LONG_PRESS_TOLERANCE_PX = 8;

/** Detect a long press, and swallow the click that follows it. */
export class LongPressTracker {
  private timer: ReturnType<typeof setTimeout> | undefined;
  private startX = 0;
  private startY = 0;
  private fired = false;

  /**
   * Create a tracker.
   *
   * @param holdMs - Hold time before firing.
   * @param tolerancePx - Travel that cancels the press.
   */
  constructor(
    private readonly holdMs = LONG_PRESS_MS,
    private readonly tolerancePx = LONG_PRESS_TOLERANCE_PX,
  ) {}

  /**
   * Start watching a press (clears what a previous press left).
   *
   * @param x - Pointer x.
   * @param y - Pointer y.
   * @param onLongPress - Called once the hold time is reached.
   */
  start(x: number, y: number, onLongPress: () => void): void {
    this.cancel();
    this.fired = false;
    this.startX = x;
    this.startY = y;
    this.timer = setTimeout(() => {
      this.timer = undefined;
      this.fired = true;
      onLongPress();
    }, this.holdMs);
  }

  /**
   * Cancel the press when the pointer travelled too far.
   *
   * @param x - Pointer x.
   * @param y - Pointer y.
   */
  move(x: number, y: number): void {
    if (Math.hypot(x - this.startX, y - this.startY) > this.tolerancePx) {
      this.cancel();
    }
  }

  /** Stop waiting (pointer released, left or cancelled). */
  cancel(): void {
    clearTimeout(this.timer);
    this.timer = undefined;
  }

  /**
   * Whether the current press fired (its context menu should be suppressed).
   *
   * @returns True after a long press, until the next press starts.
   */
  hasFired(): boolean {
    return this.fired;
  }

  /**
   * Tell whether the click being handled ends a long press, then forget it.
   *
   * @returns True once after a long press.
   */
  consumeFired(): boolean {
    const fired = this.fired;
    this.fired = false;
    return fired;
  }
}
