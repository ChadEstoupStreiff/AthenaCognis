import { duplicateQuestion, libraryPath } from './upload-item';

describe('upload duplicates', () => {
  it('shows paths without the storage root', () => {
    expect(libraryPath('/shared/2026-01-02/uploads/a.pdf')).toBe('2026-01-02/uploads/a.pdf');
    expect(libraryPath('other/a.pdf')).toBe('other/a.pdf');
  });

  it('names where a single duplicate lives', () => {
    expect(duplicateQuestion([{ name: 'a.pdf', paths: ['/shared/2026-01-02/uploads/a.pdf'] }])).toBe(
      '“a.pdf” is already in the library (2026-01-02/uploads/a.pdf). Upload it anyway?',
    );
  });

  it('lists several duplicates by name', () => {
    expect(
      duplicateQuestion([
        { name: 'a.pdf', paths: ['/shared/x/a.pdf'] },
        { name: 'b.png', paths: ['/shared/y/b.png'] },
      ]),
    ).toBe('2 files are already in the library: “a.pdf”, “b.png”. Upload them anyway?');
  });
});
