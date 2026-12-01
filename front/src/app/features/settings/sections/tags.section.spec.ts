import { TestBed } from '@angular/core/testing';
import { ConfirmationService } from 'primeng/api';
import { beforeEach, describe, expect, it, type Mock, vi } from 'vitest';
import type { Tag } from '@domain/contracts';
import { CatalogStore } from '../../../core/catalog/catalog.store';
import { ProjectsApi } from '../../../core/projects/projects.api';
import { TagsSectionComponent } from './tags.section';

const TAG = { name: 'work', color: '#112233' } as Tag;

/** Protected picker handlers, reached from the test. */
interface TagPicker {
  shownColor: (tag: Tag) => string;
  previewColor: (tag: Tag, color: string) => void;
  commitColor: (tag: Tag) => Promise<void>;
}

describe('TagsSectionComponent color picker', () => {
  let updateTag: Mock;
  let picker: TagPicker;

  beforeEach(() => {
    updateTag = vi.fn().mockResolvedValue(undefined);
    TestBed.configureTestingModule({
      providers: [
        { provide: ProjectsApi, useValue: { updateTag } },
        { provide: CatalogStore, useValue: { tagList: () => [TAG] } },
        { provide: ConfirmationService, useValue: {} },
      ],
    });
    picker = TestBed.runInInjectionContext(
      () => new TagsSectionComponent(),
    ) as unknown as TagPicker;
  });

  it('previews picked colors without saving (saving reloads the tags and closes the picker)', () => {
    picker.previewColor(TAG, '#aabbcc');
    picker.previewColor(TAG, '#ddeeff');
    expect(picker.shownColor(TAG)).toBe('#ddeeff');
    expect(updateTag).not.toHaveBeenCalled();
  });

  it('saves the last picked color once the picker closes', async () => {
    picker.previewColor(TAG, '#aabbcc');
    await picker.commitColor(TAG);
    expect(updateTag).toHaveBeenCalledExactlyOnceWith('work', { name: 'work', color: '#aabbcc' });
    expect(picker.shownColor(TAG)).toBe('#112233');
  });

  it('skips saving when the color did not change', async () => {
    await picker.commitColor(TAG);
    expect(updateTag).not.toHaveBeenCalled();
  });
});
