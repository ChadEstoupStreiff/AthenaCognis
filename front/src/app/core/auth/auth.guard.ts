import { inject } from '@angular/core';
import { type CanActivateFn, Router } from '@angular/router';
import { LOGIN_PATH, AuthService } from './auth.service';

/**
 * Send to the sign-in screen when a password is set and this device is signed out.
 *
 * An unreachable backend lets the app load: pages show their own errors.
 *
 * @param _route - Route.
 * @param state - Router state (target URL).
 * @returns True or the sign-in URL.
 */
export const authGuard: CanActivateFn = async (_route, state) => {
  const auth = inject(AuthService);
  const router = inject(Router);
  try {
    const status = await auth.refresh();
    if (status.authenticated) {
      return true;
    }
  } catch {
    return true;
  }
  return router.createUrlTree([LOGIN_PATH], { queryParams: { next: state.url } });
};

/**
 * Skip the sign-in screen when no password is needed.
 *
 * @returns True or the home URL.
 */
export const loginGuard: CanActivateFn = async () => {
  const auth = inject(AuthService);
  const router = inject(Router);
  try {
    const status = await auth.refresh();
    return status.authenticated ? router.createUrlTree(['/']) : true;
  } catch {
    return true;
  }
};
