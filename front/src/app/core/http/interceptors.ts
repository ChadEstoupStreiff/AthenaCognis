import { type HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, throwError } from 'rxjs';
import { SILENT_ERRORS, toApiProblem } from '../api/api-error';
import { AuthService, isAuthRequired } from '../auth/auth.service';
import { NotifyService } from '../notify/notify.service';

/**
 * Turn failures into toasts (unless the request is marked silent); a refused session opens the
 * sign-in screen instead.
 *
 * @param request - Outgoing request.
 * @param next - Next handler.
 * @returns The response stream (errors are re-thrown).
 */
export const problemInterceptor: HttpInterceptorFn = (request, next) => {
  const notify = inject(NotifyService);
  const auth = inject(AuthService);
  return next(request).pipe(
    catchError((error: unknown) => {
      if (isAuthRequired(error)) {
        auth.signedOut();
      } else if (!request.context.get(SILENT_ERRORS)) {
        notify.error(toApiProblem(error).message);
      }
      return throwError(() => error);
    }),
  );
};
