import { filterSettings, HIDDEN_CLASS } from './settings-filter';

const PAGE = `
  <section class="group" id="general" data-keywords="appearance">
    <h2>General</h2>
    <div class="row" id="theme" data-keywords="dark light"><strong>Theme</strong></div>
    <div class="row" id="font"><strong>Font</strong></div>
    <h3 class="subhead" id="files-head">Files &amp; search</h3>
    <p class="intro" id="files-intro">About files.</p>
    <div class="row" id="limit"><strong>Inline display limit</strong></div>
  </section>
  <section class="group" id="mail" data-keywords="imap inbox">
    <h2>Mail</h2>
    <ac-ai-routing id="routing">
      <h3 class="subhead">AI routing</h3>
      <div class="matrix">
        <div class="matrix-row" id="mail-assistant"><strong>Mail assistant</strong></div>
        <div class="matrix-row" id="folder-routing"><strong>Folder routing</strong></div>
      </div>
    </ac-ai-routing>
    <div class="row" id="fetch"><strong>Auto fetch</strong></div>
    <p-dialog id="dialog"></p-dialog>
  </section>
`;

describe('filterSettings', () => {
  let root: HTMLElement;
  const hidden = (id: string): boolean =>
    root.querySelector(`#${id}`)!.classList.contains(HIDDEN_CLASS);

  beforeEach(() => {
    root = document.createElement('div');
    root.innerHTML = PAGE;
  });

  it('keeps only matching settings and their section', () => {
    const result = filterSettings(root, 'dark');
    expect([...result.sections]).toEqual(['general']);
    expect(hidden('theme')).toBe(false);
    expect(hidden('font')).toBe(true);
    expect(hidden('mail')).toBe(true);
    expect(result.matches).toBe(1);
  });

  it('shows a block when its heading matches, and hides empty blocks', () => {
    filterSettings(root, 'files');
    expect(hidden('limit')).toBe(false);
    expect(hidden('files-head')).toBe(false);
    expect(hidden('files-intro')).toBe(false);
    filterSettings(root, 'font');
    expect(hidden('files-head')).toBe(true);
    expect(hidden('files-intro')).toBe(true);
  });

  it('finds settings inside nested components', () => {
    const result = filterSettings(root, 'routing folder');
    expect([...result.sections]).toEqual(['mail']);
    expect(hidden('folder-routing')).toBe(false);
    expect(hidden('mail-assistant')).toBe(true);
    expect(hidden('routing')).toBe(false);
    expect(hidden('fetch')).toBe(true);
  });

  it('shows the whole section when only its hidden keywords match', () => {
    filterSettings(root, 'imap');
    expect(hidden('mail')).toBe(false);
    expect(hidden('fetch')).toBe(false);
    expect(hidden('mail-assistant')).toBe(false);
  });

  it('never hides dialogs and restores everything on an empty query', () => {
    filterSettings(root, 'dark');
    expect(hidden('dialog')).toBe(false);
    const result = filterSettings(root, '');
    expect(root.querySelectorAll(`.${HIDDEN_CLASS}`).length).toBe(0);
    expect(result.sections.size).toBe(2);
  });
});
