/** In-app link targets a note can point to, shown as chips like task attachments. */
interface AppLinkRoute {
  /** Whether a link URL leads to this kind. */
  readonly matches: (url: URL) => boolean;
  /** PrimeIcons class of the kind. */
  readonly icon: string;
  /** Kind name shown on preview cards. */
  readonly label: string;
}

/** Kind of an in-app link. */
export interface AppLinkKind {
  readonly icon: string;
  readonly label: string;
}

const URL_BASE = 'http://local';
const VIEWER_PREFIX = '/f/';
const NOTES_FOLDER = 'notes';
const FOLDER_SEGMENT = 3;

/**
 * Whether a path is a route or one of its sub-pages.
 *
 * @param pathname - Link path.
 * @param route - Route (`/mail`).
 * @returns `true` for `/mail`, `/mail/…`.
 */
function isUnder(pathname: string, route: string): boolean {
  return pathname === route || pathname.startsWith(`${route}/`);
}

/**
 * Whether a viewer URL opens a post-it (a file of the `notes` folder).
 *
 * @param pathname - `/f/<date>/<folder>/<name>`.
 * @returns `true` for post-its.
 */
function isNoteViewer(pathname: string): boolean {
  return pathname.split('/')[FOLDER_SEGMENT] === NOTES_FOLDER;
}

/** Kinds in match order (post-its before other files); icons match the link picker. */
const APP_LINK_ROUTES: readonly AppLinkRoute[] = [
  { matches: (url) => isUnder(url.pathname, '/people'), icon: 'pi pi-users', label: 'Person' },
  {
    matches: (url) => isUnder(url.pathname, '/projects'),
    icon: 'pi pi-briefcase',
    label: 'Project',
  },
  {
    matches: (url) => url.pathname === '/library' && url.searchParams.has('tags'),
    icon: 'pi pi-hashtag',
    label: 'Tag',
  },
  {
    matches: (url) => url.pathname.startsWith(VIEWER_PREFIX) && isNoteViewer(url.pathname),
    icon: 'pi pi-pen-to-square',
    label: 'Post-it',
  },
  { matches: (url) => url.pathname.startsWith(VIEWER_PREFIX), icon: 'pi pi-file', label: 'File' },
  { matches: (url) => isUnder(url.pathname, '/mail'), icon: 'pi pi-envelope', label: 'Mail' },
  { matches: (url) => isUnder(url.pathname, '/work'), icon: 'pi pi-check-square', label: 'Task' },
  {
    matches: (url) => isUnder(url.pathname, '/meetings'),
    icon: 'pi pi-microphone',
    label: 'Meeting',
  },
  { matches: (url) => isUnder(url.pathname, '/time'), icon: 'pi pi-clock', label: 'Time entry' },
];

/**
 * Icon of an in-app link (person, tag, project, post-it, file, mail, task, meeting, time entry).
 *
 * @param href - Link target.
 * @returns PrimeIcons class, or `null` for other links.
 */
export function appLinkIcon(href: string): string | null {
  return appLinkKind(href)?.icon ?? null;
}

/**
 * Kind of an in-app link (person, tag, project, post-it, file, mail, task, meeting, time entry).
 *
 * @param href - Link target.
 * @returns Icon and name of the kind, or `null` for other links.
 */
export function appLinkKind(href: string): AppLinkKind | null {
  if (!href.startsWith('/') || href.startsWith('//')) {
    return null;
  }
  let url: URL;
  try {
    url = new URL(href, URL_BASE);
  } catch {
    return null;
  }
  return APP_LINK_ROUTES.find((route) => route.matches(url)) ?? null;
}
