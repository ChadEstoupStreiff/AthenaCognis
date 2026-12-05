import { HttpErrorResponse } from '@angular/common/http';
import { inject, Injectable, signal } from '@angular/core';
import { Router } from '@angular/router';
import type { AuthStatus } from '@domain/contracts';
import { AuthApi } from './auth.api';

/** Route of the sign-in screen. */
export const LOGIN_PATH = '/login';

/** 401 body detail of an API call refused for lack of a session (`views/auth.py`). */
export const AUTH_REQUIRED_DETAIL = 'auth_required';

const UNAUTHORIZED = 401;

/**
 * Whether a failure means "sign in first".
 *
 * @param error - Thrown value.
 * @returns True for the backend's 401 `auth_required`.
 */
export function isAuthRequired(error: unknown): boolean {
  if (!(error instanceof HttpErrorResponse) || error.status !== UNAUTHORIZED) {
    return false;
  }
  const body: unknown = error.error;
  return (
    typeof body === 'object' &&
    body !== null &&
    (body as { detail?: unknown }).detail === AUTH_REQUIRED_DETAIL
  );
}

/**
 * Keep a post-login target inside the app (no protocol-relative or external URL).
 *
 * @param target - Requested URL, usually the `next` query parameter.
 * @returns The target, or `/` when unsafe or missing.
 */
export function safeNextUrl(target: string | null | undefined): string {
  if (!target?.startsWith('/') || target.startsWith('//') || target.startsWith(LOGIN_PATH)) {
    return '/';
  }
  return target;
}

/** Sign-in state of this browser and the jump to the sign-in screen. */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly api = inject(AuthApi);
  private readonly router = inject(Router);

  /** Last known status (null before the first check). */
  readonly status = signal<AuthStatus | null>(null);

  /**
   * Ask the backend for the current status.
   *
   * @returns Status.
   */
  async refresh(): Promise<AuthStatus> {
    const status = await this.api.status();
    this.status.set(status);
    return status;
  }

  /**
   * Sign this device out and show the sign-in screen.
   *
   * @returns Nothing.
   */
  async logout(): Promise<void> {
    await this.api.logout();
    this.signedOut();
  }

  /** The backend refused the session (expired or revoked): show the sign-in screen. */
  signedOut(): void {
    const current = this.status();
    this.status.set({
      enabled: true,
      authenticated: false,
      min_password_length: current?.min_password_length ?? 0,
      passkeys: current?.passkeys ?? 0,
    });
    const url = this.router.url;
    if (url.startsWith(LOGIN_PATH)) {
      return;
    }
    void this.router.navigate([LOGIN_PATH], { queryParams: { next: safeNextUrl(url) } });
  }
}
