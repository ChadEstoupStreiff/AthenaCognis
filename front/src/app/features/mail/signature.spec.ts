import { collapseHtml, collapseText } from './mail-body';

/** Signature hidden, quote left alone. */
const HIDE_SIGNATURE = { signature: true, showSignature: false, showQuote: true };

/**
 * Cut the signature of a plain text body.
 *
 * @param text - Body.
 * @returns Shown text and whether a signature was found.
 */
function splitSignatureText(text: string): { main: string; hasSignature: boolean } {
  const { main, hasSignature } = collapseText(text, HIDE_SIGNATURE);
  return { main, hasSignature };
}

/**
 * Cut the signature of an HTML body.
 *
 * @param html - Body.
 * @returns Shown HTML and whether a signature was found.
 */
function splitSignatureHtml(html: string): { main: string; hasSignature: boolean } {
  const { main, hasSignature } = collapseHtml(html, HIDE_SIGNATURE);
  return { main, hasSignature };
}

describe('splitSignatureText', () => {
  it('hides the sign-off line and what follows', () => {
    const body = 'Je suis dispo jeudi.\n\nCordialement,\nVincent DEGOIX\nResponsable informatique';
    expect(splitSignatureText(body)).toEqual({
      main: 'Je suis dispo jeudi.',
      hasSignature: true,
    });
  });

  it('hides a "-- " separator with the signature', () => {
    const split = splitSignatureText('See you.\n-- \nAnn\nACME');
    expect(split).toEqual({ main: 'See you.', hasSignature: true });
  });

  it('cuts at the last sign-off', () => {
    const body = 'Merci\nfor the files.\nThanks!\nAnn';
    expect(splitSignatureText(body).main).toBe('Merci\nfor the files.');
  });

  it('keeps a body without signature or with a long tail', () => {
    expect(splitSignatureText('Hi\nCordialement,')).toEqual({
      main: 'Hi\nCordialement,',
      hasSignature: false,
    });
    const long = `Hi\nRegards\n${'x'.repeat(2000)}`;
    expect(splitSignatureText(long).hasSignature).toBe(false);
  });

  it('ignores sign-off words inside a sentence', () => {
    const body = 'Merci pour le devis\nAnn';
    expect(splitSignatureText(body).hasSignature).toBe(false);
  });
});

describe('splitSignatureHtml', () => {
  it('cuts after a sign-off followed by a line break', () => {
    const html =
      '<div>Je passerais !</div><div>Cordialement.<br><br><strong>Chad</strong></div>' +
      '<div><i>INSERM U1194</i></div>';
    const split = splitSignatureHtml(html);
    expect(split.hasSignature).toBe(true);
    expect(split.main).not.toContain('Cordialement');
    expect(split.main).toContain('Je passerais');
    expect(split.main).not.toContain('Chad');
    expect(split.main).not.toContain('INSERM');
  });

  it('cuts after an Outlook paragraph sign-off', () => {
    const html =
      '<p class="MsoNormal"><span>Salut</span></p>' +
      '<p class="MsoNormal"><span style="color:#525252">Cordialement,</span></p>' +
      '<p class="MsoNormal"><b>Vincent DEGOIX</b><br>Responsable informatique</p>';
    const split = splitSignatureHtml(html);
    expect(split.hasSignature).toBe(true);
    expect(split.main).not.toContain('Cordialement');
    expect(split.main).not.toContain('Vincent');
  });

  it('skips empty Outlook <o:p> elements around the sign-off', () => {
    const html =
      '<p class="MsoNormal"><span>Je suis dispo<o:p></o:p></span></p>' +
      '<p class="MsoNormal"><span>Cordialement,<o:p></o:p></span></p>' +
      '<p class="MsoNormal"><span>------</span><span><br><b>Vincent DEGOIX</b></span></p>';
    const split = splitSignatureHtml(html);
    expect(split.hasSignature).toBe(true);
    expect(split.main).not.toContain('Cordialement');
    expect(split.main).not.toContain('Vincent');
  });

  it('hides an HTML dashed rule followed by a line break', () => {
    const html =
      '<p><span>Merci de prendre rdv.</span></p><p><span>Vincent</span></p>' +
      '<p><span>------</span><span><br><b>Vincent DEGOIX</b><br>Responsable</span></p>';
    const split = splitSignatureHtml(html);
    expect(split.hasSignature).toBe(true);
    expect(split.main).not.toContain('------');
    expect(split.main).not.toContain('DEGOIX');
    expect(split.main).toContain('Vincent');
  });

  it('hides a sign-off followed by a dashed rule', () => {
    const split = splitSignatureText('Salut\n\nCordialement,\n-------\nVincent DEGOIX');
    expect(split).toEqual({ main: 'Salut', hasSignature: true });
  });

  it('hides a dashed rule and what follows', () => {
    const split = splitSignatureText(
      'Merci de prendre rdv.\n\nVincent\n----------\nVincent DEGOIX',
    );
    expect(split).toEqual({ main: 'Merci de prendre rdv.\n\nVincent', hasSignature: true });
  });

  it('ignores a sign-off word sharing its line with other text', () => {
    const html = '<p>Merci <b>beaucoup</b> pour ça</p><p>Ann</p>';
    expect(splitSignatureHtml(html)).toEqual({ main: html, hasSignature: false });
  });
});
