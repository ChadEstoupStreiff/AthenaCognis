import { isForward, splitQuotedHtml, splitQuotedText } from './quoted-text';

const SIGNATURE = 'Cordialement.\n\nChad Estoup--Streiff.\nPhD Student at IRCM - PINKCC Lab.';

describe('splitQuotedText', () => {
  it('cuts a Spark reply at its attribution line', () => {
    const body = [
      'Decidement mon logiciel de mail galere avec les PJ',
      '',
      SIGNATURE,
      'On Nov 28, 2026 at 17:45 +0100, Nougaret Stephanie <Stephanie.Nougaret@icm.unicancer.fr>, wrote:',
      '> Il n y a pas la piece jointe ',
      '>',
      '> From: Chad ESTOUP-STREIFF <chad.estoup-streiff@inserm.fr>',
      '> Subject: Papier a relire',
    ].join('\n');
    expect(splitQuotedText(body)).toEqual({
      main: `Decidement mon logiciel de mail galere avec les PJ\n\n${SIGNATURE}`,
      hasQuote: true,
    });
  });

  it('cuts a French attribution wrapped over two lines', () => {
    const body = 'Merci\n\nLe ven. 28 nov. 2026 à 17:45, Ann Doe <ann@x.org>\na écrit :\n> salut';
    expect(splitQuotedText(body).main).toBe('Merci');
  });

  it('cuts an Outlook header block', () => {
    const body =
      'Ok pour moi\n\nFrom: Ann <a@x.org>\nSent: Monday\nTo: Me\nSubject: Hi\n\nOld text';
    expect(splitQuotedText(body)).toEqual({ main: 'Ok pour moi', hasQuote: true });
  });

  it('keeps inline answers between quoted lines', () => {
    const body = 'Hello\n> question 1\nanswer 1\n> question 2\nanswer 2';
    expect(splitQuotedText(body).hasQuote).toBe(false);
  });

  it('keeps a body that is only a quote', () => {
    const body = 'On Monday, Ann <a@x.org> wrote:\n> hi';
    expect(splitQuotedText(body)).toEqual({ main: body, hasQuote: false });
  });
});

describe('splitQuotedHtml', () => {
  it('cuts a Gmail quote container', () => {
    const html =
      '<div>Thanks!</div><div class="gmail_quote"><div class="gmail_attr">On Mon, Ann wrote:</div>' +
      '<blockquote>old</blockquote></div>';
    expect(splitQuotedHtml(html)).toEqual({ main: '<div>Thanks!</div>', hasQuote: true });
  });

  it('cuts an Outlook header block and the rule before it', () => {
    const html =
      '<div class="WordSection1"><p>Je relis demain.</p><p>&nbsp;</p>' +
      '<div style="border-top:solid #E1E1E1 1pt"><p><b>From:</b> Ann<br><b>Sent:</b> Monday<br>' +
      '<b>Subject:</b> Papier</p></div><p>old text</p></div>';
    const split = splitQuotedHtml(html);
    expect(split.hasQuote).toBe(true);
    expect(split.main).toContain('Je relis demain.');
    expect(split.main).not.toContain('Papier');
    expect(split.main).not.toContain('old text');
  });

  it('cuts at an attribution block followed by a cited quote', () => {
    const html =
      '<div>Rolala</div><div>On Nov 28, 2026 at 17:45 +0100, Ann &lt;a@x.org&gt;, wrote:</div>' +
      '<blockquote type="cite">old</blockquote>';
    expect(splitQuotedHtml(html).main).toBe('<div>Rolala</div>');
  });

  it('cuts a Spark reply section, keeping the signature', () => {
    const html =
      '<html><head><title></title></head><body>' +
      '<div name="messageBodySection"><div>Decidement mon logiciel galere</div></div>' +
      '<div name="messageSignatureSection"><br><div>Cordialement.</div></div>' +
      '<div name="messageReplySection">On Nov 28, 2026 at 17:45 +0100, Ann &lt;a@x.org&gt;, wrote:<br>' +
      '<blockquote type="cite"><div>Il n y a pas la piece jointe</div>' +
      '<div id="mail-editor-reference-message-container"><hr><div><b>From:</b> Me<br>' +
      '<b>Subject:</b> Papier</div></div></blockquote></div></body></html>';
    const split = splitQuotedHtml(html);
    expect(split.hasQuote).toBe(true);
    expect(split.main).toContain('Decidement mon logiciel galere');
    expect(split.main).toContain('Cordialement.');
    expect(split.main).not.toContain('piece jointe');
    expect(split.main).not.toContain('wrote:');
  });

  it('keeps mail without history untouched', () => {
    const html = '<p>Hello</p><blockquote>A famous quote</blockquote>';
    expect(splitQuotedHtml(html)).toEqual({ main: html, hasQuote: false });
  });
});

describe('isForward', () => {
  it('detects forward prefixes', () => {
    expect(isForward('TR: Papier')).toBe(true);
    expect(isForward('Fwd: x')).toBe(true);
    expect(isForward('Re: x')).toBe(false);
  });
});
