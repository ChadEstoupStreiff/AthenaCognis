import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import type { Paper } from '@domain/sota';
import { FileDetailsApi } from '../../core/files/file-details.api';
import { JobsStore } from '../../core/jobs/jobs.store';
import { SotaStorage } from '../../core/sota/sota-storage';
import { AI_LINKS_KIND, MapRelations } from './map-relations';

const PAPERS = [{ path: '/a.pdf' }, { path: '/b.pdf' }] as unknown as Paper[];

describe('AI relation search', () => {
  let finishLinks: (links: []) => void;
  let relations: MapRelations;
  let jobs: JobsStore;

  beforeEach(() => {
    const storage = {
      aiLinks: () =>
        new Promise<[]>((resolve) => {
          finishLinks = resolve;
        }),
    };
    const details = { suggestLinks: () => Promise.resolve([]), addLink: () => Promise.resolve() };
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SotaStorage, useValue: storage },
        { provide: FileDetailsApi, useValue: details },
      ],
    });
    relations = TestBed.inject(MapRelations);
    jobs = TestBed.inject(JobsStore);
  });

  it('reports running and ignores a second start until done', async () => {
    expect(relations.running()).toBe(false);

    relations.find(PAPERS, PAPERS, 1);
    relations.find(PAPERS, PAPERS, 1);

    expect(relations.running()).toBe(true);
    expect(jobs.operations().filter((op) => op.kind === AI_LINKS_KIND)).toHaveLength(1);

    finishLinks([]);
    await new Promise((resolve) => setTimeout(resolve));

    expect(relations.running()).toBe(false);
  });
});
