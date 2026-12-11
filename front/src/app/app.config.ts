import { LocationStrategy } from '@angular/common';
import { provideHttpClient, withFetch, withInterceptors } from '@angular/common/http';
import {
  type ApplicationConfig,
  provideAppInitializer,
  provideBrowserGlobalErrorListeners,
  provideZonelessChangeDetection,
} from '@angular/core';
import {
  provideRouter,
  withComponentInputBinding,
  withNavigationErrorHandler,
} from '@angular/router';
import { ConfirmationService, MessageService } from 'primeng/api';
import { providePrimeNG } from 'primeng/config';
import { routes } from './app.routes';
import { startDevicePrefs } from './core/device/device-prefs';
import { problemInterceptor } from './core/http/interceptors';
import { reloadOnChunkError } from './core/layout/chunk-reload';
import { PageLocationStrategy } from './core/layout/page-location.strategy';
import { ATHENA_PRESET } from './core/theme/athena-preset';

/** Root providers of the SPA. */
export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideZonelessChangeDetection(),
    // Theme, appearance and widths come from the server before the first render.
    provideAppInitializer(startDevicePrefs),
    provideHttpClient(withFetch(), withInterceptors([problemInterceptor])),
    // A page chunk gone after a front rebuild: load the page again instead of a dead link.
    provideRouter(
      routes,
      withComponentInputBinding(),
      withNavigationErrorHandler(reloadOnChunkError),
    ),
    { provide: LocationStrategy, useClass: PageLocationStrategy },
    providePrimeNG({
      ripple: false,
      theme: {
        preset: ATHENA_PRESET,
        options: {
          darkModeSelector: '.app-dark',
          cssLayer: { name: 'primeng', order: 'theme, base, primeng, app' },
        },
      },
    }),
    MessageService,
    ConfirmationService,
  ],
};
