import { describe, expect, it } from 'vitest';
import {
  extractReferences,
  fileMarkdown,
  mentionMarkdown,
  projectMarkdown,
  smartLinkMarkdown,
  tagMarkdown,
} from './note-references';

describe('reference markdown', () => {
  it('builds app links', () => {
    expect(mentionMarkdown('42', 'Ada [L]')).toBe('[@Ada L](/people/42)');
    expect(tagMarkdown('to do')).toBe('[#to do](/library?tags=to%20do&range=all)');
    expect(projectMarkdown('Plan (v2)')).toBe('[+Plan (v2)](/projects/Plan%20%28v2%29)');
    expect(fileMarkdown('/shared/2026-11-24/notes/a b.md', 'a b', true)).toBe(
      '![a b](/f/2026-11-24/notes/a%20b.md)',
    );
  });
});

describe('extractReferences', () => {
  it('collects people, tags, projects and files outside code', () => {
    const doc = [
      mentionMarkdown('42', 'Ada'),
      tagMarkdown('to do'),
      projectMarkdown('Plan (v2)'),
      fileMarkdown('/shared/2026-11-24/notes/a b.md', 'a') ?? '',
      '[ext](https://example.com/people/1)',
      '```',
      '[@Bob](/people/7)',
      '```',
    ].join('\n');
    expect(extractReferences(doc)).toEqual({
      contacts: ['42'],
      tags: ['to do'],
      projects: ['Plan (v2)'],
      files: ['/shared/2026-11-24/notes/a b.md'],
    });
  });
});

describe('smartLinkMarkdown', () => {
  const item = { subtitle: null, date: null };

  it('writes a link preview as an embed', () => {
    expect(smartLinkMarkdown({ ...item, kind: 'contact', ref: '42', title: 'Ada' }, true)).toBe(
      '![@Ada](/people/42)',
    );
  });

  it('links people, projects and post-its like their completions', () => {
    expect(smartLinkMarkdown({ ...item, kind: 'contact', ref: '42', title: 'Ada' })).toBe(
      '[@Ada](/people/42)',
    );
    expect(smartLinkMarkdown({ ...item, kind: 'project', ref: 'Plan', title: 'Plan' })).toBe(
      '[+Plan](/projects/Plan)',
    );
    expect(
      smartLinkMarkdown({
        ...item,
        kind: 'note',
        ref: '/shared/2026-11-24/notes/a.md',
        title: 'a',
      }),
    ).toBe('[a](/f/2026-11-24/notes/a.md)');
  });

  it('links files and time entries', () => {
    expect(
      smartLinkMarkdown({
        ...item,
        kind: 'file',
        ref: '/shared/2026-11-24/docs/r.pdf',
        title: 'r.pdf',
      }),
    ).toBe('[r.pdf](/f/2026-11-24/docs/r.pdf)');
    expect(smartLinkMarkdown({ ...item, kind: 'calendar', ref: 'r1', title: 'Call' })).toBe(
      '[Call](/time?entry=r1)',
    );
  });

  it('links mail and meetings to their pages', () => {
    expect(smartLinkMarkdown({ ...item, kind: 'mail', ref: 'm 1', title: 'Hi [x]' })).toBe(
      '[Hi x](/mail?open=m%201)',
    );
    expect(smartLinkMarkdown({ ...item, kind: 'meeting', ref: '7', title: 'Sync' })).toBe(
      '[Sync](/meetings/7)',
    );
  });
});
