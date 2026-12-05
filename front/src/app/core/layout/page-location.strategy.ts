import { APP_BASE_HREF, DOCUMENT, PathLocationStrategy, PlatformLocation } from '@angular/common';
import { Injectable, inject } from '@angular/core';
import { PHONE_QUERY, TABLET_QUERY } from './viewport.service';

/** Query parameter carrying the page path on phones and tablets. */
export const PAGE_PARAM = 'p';
/** Devices whose address stays on the root, the page held in `?p=`. */
const HANDHELD_QUERY = `${PHONE_QUERY}, ${TABLET_QUERY}`;
const PAGE_PREFIX = `${PAGE_PARAM}=`;

/** Pieces of an app URL. */
interface UrlParts {
  /** Path without leading slash. */
  readonly page: string;
  /** Query string without `?`. */
  readonly query: string;
  /** Fragment with its `#`, or empty. */
  readonly hash: string;
}

/**
 * Split an app URL (`/mail/1?x=1#top`) into page, query and fragment.
 *
 * @param url - App URL, leading slash optional.
 * @returns Its parts.
 */
function splitUrl(url: string): UrlParts {
  const hashAt = url.indexOf('#');
  const hash = hashAt < 0 ? '' : url.slice(hashAt);
  const beforeHash = hashAt < 0 ? url : url.slice(0, hashAt);
  const queryAt = beforeHash.indexOf('?');
  const path = queryAt < 0 ? beforeHash : beforeHash.slice(0, queryAt);
  const query = queryAt < 0 ? '' : beforeHash.slice(queryAt + 1);
  return { page: path.replace(/^\/+/, ''), query, hash };
}

/**
 * Encode an app URL so the page rides in `?p=` (`/mail/1?x=1` → `?p=mail/1&x=1`).
 *
 * @param internal - App URL.
 * @returns Query-form URL, relative to the base href (empty for the home page).
 */
export function toPageQuery(internal: string): string {
  const { page, query, hash } = splitUrl(internal);
  const params =
    page === '' ? [] : [`${PAGE_PREFIX}${encodeURIComponent(page).replace(/%2F/g, '/')}`];
  if (query !== '') {
    params.push(query);
  }
  return `${params.length === 0 ? '' : `?${params.join('&')}`}${hash}`;
}

/**
 * Decode a query-form address back into an app URL (`?p=mail/1&x=1` → `/mail/1?x=1`).
 *
 * @param search - Address query string, `?` optional.
 * @returns App URL without fragment, or null when the address holds no `p`.
 */
export function fromPageQuery(search: string): string | null {
  const parts = search
    .replace(/^\?/, '')
    .split('&')
    .filter((part) => part !== '');
  const pagePart = parts.find((part) => part === PAGE_PARAM || part.startsWith(PAGE_PREFIX));
  if (pagePart === undefined) {
    return null;
  }
  const page = decodeURIComponent(pagePart.slice(PAGE_PREFIX.length).replace(/\+/g, ' '));
  const rest = parts.filter((part) => part !== pagePart).join('&');
  return `/${page.replace(/^\/+/, '')}${rest === '' ? '' : `?${rest}`}`;
}

/**
 * Path routing on desktop (`/mail`); on phones and tablets the address stays on the root with the page
 * in `?p=` (`/?p=mail`), so home-screen web apps keep one URL. Either form is read on load and
 * rewritten to the device's form.
 */
@Injectable()
export class PageLocationStrategy extends PathLocationStrategy {
  private readonly platform: PlatformLocation;
  private readonly baseHref: string;
  private readonly queryMode: boolean;

  constructor() {
    const platform = inject(PlatformLocation);
    super(platform, inject(APP_BASE_HREF, { optional: true }) ?? undefined);
    this.platform = platform;
    this.baseHref = this.getBaseHref().replace(/\/?$/, '/');
    this.queryMode = isHandheld(inject(DOCUMENT));
    this.canonicalize();
  }

  /**
   * Read the app URL from either address form.
   *
   * @param includeHash - Whether to keep the fragment.
   * @returns App URL, base href included.
   */
  override path(includeHash = false): string {
    const internal = fromPageQuery(this.platform.search);
    if (internal === null) {
      return super.path(includeHash);
    }
    const hash = includeHash ? this.platform.hash : '';
    return `${this.baseHref.slice(0, -1)}${internal}${hash}`;
  }

  /**
   * Turn an app URL into the address for this device.
   *
   * @param internal - App URL.
   * @returns Browser address.
   */
  override prepareExternalUrl(internal: string): string {
    return this.queryMode
      ? `${this.baseHref}${toPageQuery(internal)}`
      : super.prepareExternalUrl(internal);
  }

  /** Rewrite the address on load when it uses the other device's form. */
  private canonicalize(): void {
    const current = `${this.platform.pathname}${this.platform.search}${this.platform.hash}`;
    const internal = this.path(true).slice(this.baseHref.length - 1);
    const canonical = this.prepareExternalUrl(internal);
    if (canonical !== current) {
      this.platform.replaceState(this.platform.getState(), '', canonical);
    }
  }
}

/**
 * Tell whether the device is a phone or touch tablet (false where matchMedia is missing).
 *
 * @param document - Page document.
 * @returns Whether the page address should stay on the root.
 */
function isHandheld(document: Document): boolean {
  const view = document.defaultView;
  return (
    view !== null &&
    typeof view.matchMedia === 'function' &&
    view.matchMedia(HANDHELD_QUERY).matches
  );
}
