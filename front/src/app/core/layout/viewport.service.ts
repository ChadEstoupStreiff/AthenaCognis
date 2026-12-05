import { DestroyRef, Injectable, computed, inject, signal, type Signal } from '@angular/core';
import { DOCUMENT } from '@angular/common';

/** Phone: narrow viewport, any pointer. Keep in sync with `src/styles/_responsive.scss`. */
export const PHONE_QUERY = '(max-width: 767.98px)';
/** Tablet: touch-first device wider than a phone. Keep in sync with `src/styles/_responsive.scss`. */
export const TABLET_QUERY =
  '(min-width: 768px) and (max-width: 1366px) and (hover: none) and (pointer: coarse)';

/** Single-column layouts: phone, or tablet held upright. Keep in sync with `src/styles/_responsive.scss`. */
export const STACKED_QUERY = `${PHONE_QUERY}, ${TABLET_QUERY} and (orientation: portrait)`;

/** Device class of the current viewport, live: drives layouts that CSS alone cannot switch. */
@Injectable({ providedIn: 'root' })
export class ViewportService {
  private readonly document = inject(DOCUMENT);
  private readonly destroyRef = inject(DestroyRef);

  /** Phone-sized viewport. */
  readonly phone: Signal<boolean> = this.watch(PHONE_QUERY);
  /** Touch tablet. */
  readonly tablet: Signal<boolean> = this.watch(TABLET_QUERY);
  /** Single-column layout: sidebars fold into the page bubble. */
  readonly stacked: Signal<boolean> = this.watch(STACKED_QUERY);
  /** Phone or tablet: anything that is not the desktop layout. */
  readonly handheld = computed(() => this.phone() || this.tablet());

  /**
   * Track a media query as a signal (false where matchMedia is missing, e.g. test DOMs).
   *
   * @param query - Media query.
   * @returns Whether the query matches, updated on change.
   */
  private watch(query: string): Signal<boolean> {
    const view = this.document.defaultView;
    if (view === null || typeof view.matchMedia !== 'function') {
      return signal(false).asReadonly();
    }
    const list = view.matchMedia(query);
    const matches = signal(list.matches);
    const update = (event: MediaQueryListEvent): void => {
      matches.set(event.matches);
    };
    list.addEventListener('change', update);
    this.destroyRef.onDestroy(() => {
      list.removeEventListener('change', update);
    });
    return matches.asReadonly();
  }
}
