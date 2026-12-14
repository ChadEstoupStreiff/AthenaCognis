import { inject, Injectable } from '@angular/core';
import { asJson, asText, type LiveSearchBody, type LiveState, parseLiveState } from '@domain/sota';
import { toApiProblem } from '../api/api-error';
import { ApiClient, backendUrl } from '../api/api-client';

const LIVE_URL = backendUrl('/research/live');
/** Pause between two polls when the event stream cannot be used. */
const POLL_MS = 700;

/** Receives each state of a followed search. */
export type LiveListener = (state: LiveState) => void;

/** Stops following a search. */
export type LiveUnsubscribe = () => void;

/**
 * URL of a run.
 *
 * @param runId - Run id.
 * @param suffix - Path after the run id.
 * @returns URL.
 */
function runUrl(runId: string, suffix = ''): string {
  return `${LIVE_URL}/${encodeURIComponent(runId)}${suffix}`;
}

/** Live AI paper search on the backend: start, follow (server-sent events, polled as fallback), stop. */
@Injectable({ providedIn: 'root' })
export class SotaLiveSearch {
  private readonly api = inject(ApiClient);

  /**
   * Start a search.
   *
   * @param body - What to look for.
   * @returns Run id.
   * @throws Error with the backend message.
   */
  async start(body: LiveSearchBody): Promise<string> {
    try {
      const answer = await this.api.post<unknown>(LIVE_URL, body, { silent: true });
      return asText(asJson(answer)['run_id']);
    } catch (error) {
      throw new Error(`AI search: ${toApiProblem(error).message}`, { cause: error });
    }
  }

  /**
   * Ask a search to stop after its current step.
   *
   * @param runId - Run id.
   */
  async stop(runId: string): Promise<void> {
    await this.api.post<unknown>(runUrl(runId, '/stop'), undefined, { silent: true });
  }

  /**
   * Stop a search while the page unloads (a beacon outlives the page; plain requests are cut).
   *
   * @param runId - Run id.
   */
  stopOnUnload(runId: string): void {
    if (
      typeof navigator.sendBeacon === 'function' &&
      navigator.sendBeacon(runUrl(runId, '/stop'))
    ) {
      return;
    }
    void fetch(runUrl(runId, '/stop'), { method: 'POST', keepalive: true });
  }

  /**
   * Follow a search until it ends.
   *
   * @param runId - Run id.
   * @param listener - Receives each state (the last one is not running).
   * @returns Unsubscribe.
   */
  follow(runId: string, listener: LiveListener): LiveUnsubscribe {
    let closed = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const deliver = (state: LiveState): void => {
      if (!closed) {
        listener(state);
      }
    };
    const poll = async (): Promise<void> => {
      const state = await this.read(runId);
      deliver(state);
      if (!closed && state.phase === 'running') {
        timer = setTimeout(() => void poll(), POLL_MS);
      }
    };
    const source =
      typeof EventSource === 'undefined' ? null : new EventSource(runUrl(runId, '/events'));
    if (source === null) {
      void poll();
    } else {
      source.onmessage = (message: MessageEvent<string>): void => {
        const state = parseLiveState(JSON.parse(message.data));
        deliver(state);
        if (state.phase !== 'running') {
          source.close();
        }
      };
      source.onerror = (): void => {
        source.close();
        void poll();
      };
    }
    return () => {
      closed = true;
      source?.close();
      if (timer !== null) {
        clearTimeout(timer);
      }
    };
  }

  /**
   * Read the state once (failed when the backend lost the run).
   *
   * @param runId - Run id.
   * @returns State.
   */
  private async read(runId: string): Promise<LiveState> {
    try {
      return parseLiveState(await this.api.get<unknown>(runUrl(runId), { silent: true }));
    } catch (error) {
      return { ...parseLiveState({}), error: toApiProblem(error).message };
    }
  }
}
