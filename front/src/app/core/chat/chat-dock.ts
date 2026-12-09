import { inject, Injectable, signal } from '@angular/core';
import { Router } from '@angular/router';
import type { ChatAttachment } from '@domain/contracts';

const ASSISTANT_ROUTE = '/assistant';
const ASSISTANT_SEGMENT = 'assistant';
const HOME_ROUTE = '/home';

/** What a fresh docked conversation starts with ("Chat about it"). */
export interface ChatAboutRequest {
  /** Shared file paths (post-its, files). */
  readonly files: readonly string[];
  /** Mails, tasks, people or projects. */
  readonly attachments: readonly ChatAttachment[];
}

/**
 * Normalize the assistant page's `request` input: the router sets inputs missing from the URL to `undefined`.
 *
 * @param value - Bound value.
 * @returns The request, `null` when none.
 */
export function optionalRequest(
  value: ChatAboutRequest | null | undefined,
): ChatAboutRequest | null {
  return value ?? null;
}

/**
 * Whether a URL shows the full assistant page (where the dock steps aside).
 *
 * @param router - Router (parses the URL).
 * @param url - Current URL.
 * @returns True on `/assistant`.
 */
export function isAssistantUrl(router: Router, url: string): boolean {
  return router.parseUrl(url).root.children['primary']?.segments[0]?.path === ASSISTANT_SEGMENT;
}

/** Floating assistant pinned bottom right: open, minimized, detached to the full page or closed. */
@Injectable({ providedIn: 'root' })
export class ChatDock {
  private readonly router = inject(Router);

  /** A docked conversation exists (kept alive while minimized). */
  readonly started = signal(false);
  /** The panel is shown (else only the launcher). */
  readonly expanded = signal(false);
  /** Docked session id, `undefined` until the first message. */
  readonly session = signal<string | undefined>(undefined);
  /** Last start request; a new object starts a new conversation. */
  readonly request = signal<ChatAboutRequest | null>(null);
  /** Docked conversation list shown (retracted by default). */
  readonly listOpen = signal(false);
  /** Last page visited outside the assistant (where docking from the full page returns). */
  readonly returnUrl = signal(HOME_ROUTE);

  /**
   * Open the dock on a new conversation with these items attached.
   *
   * @param request - Files and attachments.
   */
  chatAbout(request: ChatAboutRequest): void {
    this.session.set(undefined);
    this.request.set({ files: [...request.files], attachments: [...request.attachments] });
    this.started.set(true);
    this.expanded.set(true);
  }

  /**
   * Move an existing conversation into the dock, expanded.
   *
   * @param session - Session id.
   */
  dock(session: string): void {
    this.request.set(null);
    this.session.set(session);
    this.started.set(true);
    this.expanded.set(true);
  }

  /**
   * Leave the full assistant page with its conversation docked bottom right.
   *
   * @param session - Session id.
   */
  dockFromPage(session: string): void {
    this.dock(session);
    void this.router.navigateByUrl(this.returnUrl());
  }

  /** Show or minimize the panel. */
  toggle(): void {
    this.started.set(true);
    this.expanded.update((expanded) => !expanded);
  }

  /** Hide the panel, keeping the conversation. */
  minimize(): void {
    this.expanded.set(false);
  }

  /** Drop the docked conversation and hide the panel. */
  close(): void {
    this.started.set(false);
    this.expanded.set(false);
    this.session.set(undefined);
    this.request.set(null);
  }

  /** Open the docked conversation on the full assistant page and close the dock (no-op before its first message). */
  detach(): void {
    const session = this.session();
    if (session === undefined) {
      return;
    }
    this.close();
    void this.router.navigate([ASSISTANT_ROUTE], { queryParams: { session } });
  }
}
