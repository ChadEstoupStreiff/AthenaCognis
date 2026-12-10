import type { MailDraft } from '@domain/contracts';
import {
  allRecipients,
  canSend,
  draftCount,
  inputOfDraft,
  missesAttachment,
  outgoingOfDraft,
  runOnDrafts,
  withAttachments,
  withoutAttachments,
  withoutRecipients,
  withRecipients,
  withSender,
  withSubjectPrefix,
} from './draft-bulk';

const FILE = { id: 'u1', filename: 'a.pdf', content_type: 'application/pdf', size: 3 };
const DRAFT: MailDraft = {
  id: 'd1',
  account_id: 'acc',
  kind: 'reply',
  to: ['Ann@x.org'],
  cc: ['bob@x.org'],
  bcc: [],
  subject: 'Plan',
  body: 'Hello',
  body_html: '<p>Hello</p>',
  attachments: [FILE],
  quote: '> hi',
  reply_to_id: 'm1',
  forward_of_id: null,
  updated: '2026-12-10T10:00:00',
  trashed_at: null,
};

describe('draft bulk edits', () => {
  it('keeps every field when saving a draft unchanged', () => {
    expect(inputOfDraft(DRAFT)).toEqual({
      account_id: 'acc',
      kind: 'reply',
      to: ['Ann@x.org'],
      cc: ['bob@x.org'],
      bcc: [],
      subject: 'Plan',
      body: 'Hello',
      body_html: '<p>Hello</p>',
      attachment_ids: ['u1'],
      quote: '> hi',
      reply_to_id: 'm1',
      forward_of_id: null,
    });
  });

  it('adds recipients once, case ignored', () => {
    const input = withRecipients(DRAFT, 'to', ['ann@x.org', ' carl@x.org ']);
    expect(input.to).toEqual(['Ann@x.org', 'carl@x.org']);
    expect(withRecipients(DRAFT, 'bcc', ['z@x.org']).bcc).toEqual(['z@x.org']);
  });

  it('removes recipients from every field', () => {
    const input = withoutRecipients(DRAFT, ['ANN@x.org', 'bob@x.org']);
    expect(input.to).toEqual([]);
    expect(input.cc).toEqual([]);
  });

  it('changes sender, files and subject', () => {
    expect(withSender(DRAFT, 'other').account_id).toBe('other');
    expect(withAttachments(DRAFT, ['u1', 'u2']).attachment_ids).toEqual(['u1', 'u2']);
    expect(withoutAttachments(DRAFT).attachment_ids).toEqual([]);
    expect(withSubjectPrefix(DRAFT, ' [Team] ').subject).toBe('[Team] Plan');
    expect(withSubjectPrefix({ ...DRAFT, subject: '[Team] Plan' }, '[Team]').subject).toBe(
      '[Team] Plan',
    );
    expect(withSubjectPrefix({ ...DRAFT, subject: '' }, '[Team]').subject).toBe('[Team]');
  });

  it('sends only drafts with a sender and a To address', () => {
    expect(canSend(DRAFT)).toBe(true);
    expect(canSend({ ...DRAFT, to: [] })).toBe(false);
    expect(canSend({ ...DRAFT, account_id: '' })).toBe(false);
  });

  it('flags a mentioned but missing attachment', () => {
    expect(missesAttachment(DRAFT)).toBe(false);
    expect(missesAttachment({ ...DRAFT, attachments: [], body: 'See attached file' })).toBe(true);
  });

  it('builds the queued message of a draft', () => {
    const at = new Date('2026-12-11T08:00:00Z');
    const outgoing = outgoingOfDraft(DRAFT, at);
    expect(outgoing.draft_id).toBe('d1');
    expect(outgoing.send_at).toBe(at.toISOString());
    expect(outgoing.quote).toBe('> hi');
    expect(outgoing.reply_to_id).toBe('m1');
    expect(outgoing.attachment_ids).toEqual(['u1']);
    expect(outgoingOfDraft(DRAFT, null).send_at).toBeNull();
  });

  it('lists distinct recipients of several drafts', () => {
    const other = { ...DRAFT, to: ['ann@X.org'], cc: [], bcc: ['dan@x.org'] };
    expect(allRecipients([DRAFT, other])).toEqual(['Ann@x.org', 'bob@x.org', 'dan@x.org']);
  });

  it('counts drafts done and failed', async () => {
    const outcome = await runOnDrafts([DRAFT, { ...DRAFT, id: 'd2' }], (draft) =>
      draft.id === 'd2' ? Promise.reject(new Error('boom')) : Promise.resolve(),
    );
    expect(outcome).toEqual({ done: 1, failed: 1 });
    expect(draftCount(1)).toBe('1 draft');
    expect(draftCount(3)).toBe('3 drafts');
  });
});
