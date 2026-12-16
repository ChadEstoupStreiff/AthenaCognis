import { inject, Injectable } from '@angular/core';
import type {
  BackendProject,
  CalendarRecord,
  ContactDetail,
  MailDetail,
  Project,
  TaskDetail,
} from '@domain/contracts';
import { toProject } from '@domain/mappers';
import { viewerPath } from '../../shared/text/markdown';
import { ApiClient, backendUrl } from '../api/api-client';
import { MeetingsApi, type MeetingDetail } from '../meetings/meetings.api';
import { CalendarApi } from '../time/calendar.api';

const URL_BASE = 'http://local';
const CACHE_MS = 60_000;
const SILENT = { silent: true } as const;

/** Item a link preview card shows, with its live data. */
export type LinkPreview =
  | { readonly kind: 'file'; readonly path: string }
  | { readonly kind: 'tag'; readonly name: string }
  | { readonly kind: 'person'; readonly contact: ContactDetail }
  | { readonly kind: 'project'; readonly project: Project }
  | { readonly kind: 'task'; readonly task: TaskDetail }
  | { readonly kind: 'mail'; readonly mail: MailDetail }
  | { readonly kind: 'meeting'; readonly meeting: MeetingDetail }
  | { readonly kind: 'time'; readonly entry: CalendarRecord };

/** Loads one kind of item from its link URL. */
type PreviewLoader = (url: URL) => Promise<LinkPreview | null>;

/** Cached request. */
interface CacheEntry {
  readonly at: number;
  readonly preview: Promise<LinkPreview | null>;
}

/**
 * Decoded id from the second path segment (`/people/<id>`).
 *
 * @param url - Link URL.
 * @returns Id, or `null`.
 */
function pathId(url: URL): string | null {
  const segment = url.pathname.split('/')[2];
  return segment === undefined || segment === '' ? null : decodeURIComponent(segment);
}

/** Live data of linked files, people, projects, tasks, mail, meetings and time entries. */
@Injectable({ providedIn: 'root' })
export class LinkPreviewService {
  private readonly api = inject(ApiClient);
  private readonly meetings = inject(MeetingsApi);
  private readonly calendar = inject(CalendarApi);
  private readonly cache = new Map<string, CacheEntry>();
  private readonly loaders: Readonly<Record<string, PreviewLoader>> = {
    '/people': (url) => this.person(url),
    '/projects': (url) => this.project(url),
    '/work': (url) => this.task(url),
    '/mail': (url) => this.mail(url),
    '/meetings': (url) => this.meeting(url),
    '/time': (url) => this.timeEntry(url),
    '/library': (url) => Promise.resolve(this.tag(url)),
  };

  /**
   * Item an in-app link points to (cached for a minute).
   *
   * @param href - In-app URL.
   * @returns Preview, or `null` for unknown kinds and failed requests.
   */
  preview(href: string): Promise<LinkPreview | null> {
    const cached = this.cache.get(href);
    if (cached !== undefined && Date.now() - cached.at < CACHE_MS) {
      return cached.preview;
    }
    const request = this.load(href);
    this.cache.set(href, { at: Date.now(), preview: request });
    return request;
  }

  /**
   * Fetch the item of a link.
   *
   * @param href - In-app URL.
   * @returns Preview, or `null`.
   */
  private async load(href: string): Promise<LinkPreview | null> {
    const path = viewerPath(href);
    if (path !== null) {
      return { kind: 'file', path };
    }
    let url: URL;
    try {
      url = new URL(href, URL_BASE);
    } catch {
      return null;
    }
    const loader = this.loaders[`/${url.pathname.split('/')[1] ?? ''}`];
    if (loader === undefined) {
      return null;
    }
    try {
      return await loader(url);
    } catch {
      return null;
    }
  }

  /**
   * Fetch a backend resource without error toasts.
   *
   * @param path - Backend path.
   * @returns Body.
   */
  private get<T>(path: string): Promise<T> {
    return this.api.get<T>(backendUrl(path), SILENT);
  }

  /**
   * Tag of a library link.
   *
   * @param url - `/library?tags=<name>`.
   * @returns Preview, or `null`.
   */
  private tag(url: URL): LinkPreview | null {
    const name = url.searchParams.get('tags');
    return name === null ? null : { kind: 'tag', name };
  }

  /**
   * Person.
   *
   * @param url - `/people/<id>`.
   * @returns Preview, or `null`.
   */
  private async person(url: URL): Promise<LinkPreview | null> {
    const id = pathId(url);
    if (id === null) {
      return null;
    }
    const contact = await this.get<ContactDetail>(`/contacts/${encodeURIComponent(id)}`);
    return { kind: 'person', contact };
  }

  /**
   * Project.
   *
   * @param url - `/projects/<name>`.
   * @returns Preview, or `null`.
   */
  private async project(url: URL): Promise<LinkPreview | null> {
    const name = pathId(url);
    if (name === null) {
      return null;
    }
    const project = await this.get<BackendProject>(`/project/${encodeURIComponent(name)}`);
    return { kind: 'project', project: toProject(project) };
  }

  /**
   * Task.
   *
   * @param url - `/work?task=<id>`.
   * @returns Preview, or `null`.
   */
  private async task(url: URL): Promise<LinkPreview | null> {
    const id = url.searchParams.get('task');
    if (id === null) {
      return null;
    }
    const task = await this.get<TaskDetail>(`/tasks/${encodeURIComponent(id)}`);
    return { kind: 'task', task };
  }

  /**
   * Mail.
   *
   * @param url - `/mail?open=<id>`.
   * @returns Preview, or `null`.
   */
  private async mail(url: URL): Promise<LinkPreview | null> {
    const id = url.searchParams.get('open');
    if (id === null) {
      return null;
    }
    const mail = await this.get<MailDetail>(`/mail/messages/${encodeURIComponent(id)}`);
    return { kind: 'mail', mail };
  }

  /**
   * Meeting.
   *
   * @param url - `/meetings/<id>`.
   * @returns Preview, or `null`.
   */
  private async meeting(url: URL): Promise<LinkPreview | null> {
    const id = pathId(url);
    return id === null ? null : { kind: 'meeting', meeting: await this.meetings.get(id, true) };
  }

  /**
   * Time entry.
   *
   * @param url - `/time?entry=<id>`.
   * @returns Preview, or `null`.
   */
  private async timeEntry(url: URL): Promise<LinkPreview | null> {
    const id = url.searchParams.get('entry');
    return id === null ? null : { kind: 'time', entry: await this.calendar.record(id, true) };
  }
}
