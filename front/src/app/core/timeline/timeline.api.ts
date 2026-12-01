import { inject, Injectable } from '@angular/core';
import type { TimelineEvent } from '@domain/contracts';
import { ApiClient, backendUrl } from '../api/api-client';

/** Project and person timelines. */
@Injectable({ providedIn: 'root' })
export class TimelineApi {
  private readonly api = inject(ApiClient);

  /**
   * Files, tasks and time entries of a project, newest first.
   *
   * @param name - Project name.
   * @returns Events.
   */
  project(name: string): Promise<TimelineEvent[]> {
    return this.api.get<TimelineEvent[]>(
      backendUrl(`/timeline/project/${encodeURIComponent(name)}`),
    );
  }

  /**
   * Files, tasks, time entries and mail of a person, newest first.
   *
   * @param id - Contact id.
   * @returns Events.
   */
  contact(id: string): Promise<TimelineEvent[]> {
    return this.api.get<TimelineEvent[]>(backendUrl(`/timeline/contact/${encodeURIComponent(id)}`));
  }
}
