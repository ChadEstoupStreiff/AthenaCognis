import { mentionsAttachment } from './attachment-check';

describe('mentionsAttachment', () => {
  it('spots English and French attachment words', () => {
    for (const text of [
      'Please find attached the report',
      'See the attachment',
      'Vous trouverez ci-joint le devis',
      'Voir la pièce jointe',
      'Le fichier joint contient tout',
      'cf. PJ',
    ]) {
      expect(mentionsAttachment(text), text).toBe(true);
    }
  });

  it('ignores text without attachment words', () => {
    for (const text of ['See you tomorrow', 'Attaching ideas later?', 'jointly', 'Pjotr']) {
      expect(mentionsAttachment(text), text).toBe(false);
    }
  });
});
