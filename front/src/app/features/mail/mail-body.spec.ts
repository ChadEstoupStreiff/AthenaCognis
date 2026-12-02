import { collapseHtml, collapseText, isEmptyBody } from './mail-body';

const TEXT = [
  'Je suis dispo jeudi.',
  '',
  'Cordialement,',
  'Vincent DEGOIX',
  'Responsable informatique',
  '',
  'On Dec 1, 2026, 1:38 PM, Chad wrote:',
  '> Tu pourrais nous dire ce qui est dispo ?',
].join('\n');

const HTML =
  '<p>Je suis dispo jeudi.</p><p>Cordialement,</p><p><b>Vincent DEGOIX</b><br>Responsable</p>' +
  '<hr><div id="divRplyFwdMsg"><b>From:</b> Chad<br><b>Subject:</b> RE: x</div>' +
  '<p>Tu pourrais nous dire ce qui est dispo ?</p>';

describe('collapseText', () => {
  it('hides signature and quote separately', () => {
    const view = (showSignature: boolean, showQuote: boolean): string =>
      collapseText(TEXT, { signature: true, showSignature, showQuote }).main;
    expect(view(false, false)).toBe('Je suis dispo jeudi.');
    expect(view(true, false)).toBe(
      'Je suis dispo jeudi.\n\nCordialement,\nVincent DEGOIX\nResponsable informatique',
    );
    expect(view(false, true)).toBe(
      'Je suis dispo jeudi.\n\nOn Dec 1, 2026, 1:38 PM, Chad wrote:\n' +
        '> Tu pourrais nous dire ce qui est dispo ?',
    );
    expect(view(true, true)).toBe(TEXT);
  });

  it('reports both parts found', () => {
    const found = collapseText(TEXT, { signature: true, showSignature: false, showQuote: false });
    expect([found.hasSignature, found.hasQuote]).toEqual([true, true]);
  });

  it('ignores the signature when detection is off', () => {
    const found = collapseText(TEXT, { signature: false, showSignature: false, showQuote: false });
    expect(found.hasSignature).toBe(false);
    expect(found.main).toContain('Vincent DEGOIX');
  });

  it('never takes a sign-off inside the quote as the signature', () => {
    const text = 'Hi\n\nOn Mon, Ann wrote:\n> Thanks,\n> Ann';
    const found = collapseText(text, { signature: true, showSignature: false, showQuote: true });
    expect(found).toEqual({ main: text, hasSignature: false, hasQuote: true });
  });
});

describe('collapseHtml', () => {
  it('hides the signature while the quote is shown', () => {
    const shown = collapseHtml(HTML, { signature: true, showSignature: false, showQuote: true });
    expect([shown.hasSignature, shown.hasQuote]).toEqual([true, true]);
    expect(shown.main).not.toContain('Cordialement');
    expect(shown.main).not.toContain('DEGOIX');
    expect(shown.main).toContain('dispo ?');
  });

  it('hides the quote while the signature is shown', () => {
    const shown = collapseHtml(HTML, { signature: true, showSignature: true, showQuote: false });
    expect(shown.main).toContain('DEGOIX');
    expect(shown.main).not.toContain('dispo ?');
  });

  it('hides both, sign-off included', () => {
    const shown = collapseHtml(HTML, { signature: true, showSignature: false, showQuote: false });
    expect(shown.main).not.toContain('Cordialement');
    expect(shown.main).not.toContain('DEGOIX');
    expect(shown.main).not.toContain('From:');
  });

  it('returns the body untouched when both are shown', () => {
    const shown = collapseHtml(HTML, { signature: true, showSignature: true, showQuote: true });
    expect(shown.main).toBe(HTML);
  });
});

describe('isEmptyBody', () => {
  it('is empty without text, in either body', () => {
    expect(isEmptyBody({ body_text: ' \n ', body_html: null })).toBe(true);
    expect(
      isEmptyBody({
        body_text: '',
        body_html:
          '<html><head><style>p{}</style></head><body><p>&nbsp;</p><!-- x --></body></html>',
      }),
    ).toBe(true);
  });

  it('is not empty with text or an image', () => {
    expect(isEmptyBody({ body_text: 'Hi', body_html: null })).toBe(false);
    expect(isEmptyBody({ body_text: '', body_html: '<div>Hi</div>' })).toBe(false);
    expect(isEmptyBody({ body_text: '', body_html: '<img src="data:x">' })).toBe(false);
  });
});
