import { Injectable, signal } from '@angular/core';

/**
 * Recording flags read by the shell (REC badge, close warning) without loading the recorder,
 * which stays in the lazy Meetings chunk.
 */
@Injectable({ providedIn: 'root' })
export class RecordingState {
  /** A recording is starting, running or finishing. */
  readonly active = signal(false);
  /** Audio chunks saved in the browser and not confirmed by the server. */
  readonly unsent = signal(0);

  /** Ask before closing the tab while audio could be lost. */
  constructor() {
    window.addEventListener('beforeunload', (event) => {
      if (this.active() || this.unsent() > 0) {
        event.preventDefault();
      }
    });
  }
}
