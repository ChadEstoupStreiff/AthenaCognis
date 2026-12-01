import type { MailMailingList } from '@domain/contracts';
import { sendConfirmation } from './send-checks';

const TEAM: MailMailingList = { email: 'team@x.org', name: 'Team', reason: 'list-id' };
const ALL: MailMailingList = { email: 'all@x.org', name: '', reason: 'name' };

describe('sendConfirmation', () => {
  it('asks nothing when no list and no missing attachment', () => {
    expect(sendConfirmation([], false)).toBeNull();
  });

  it('names the mailing lists a message goes to', () => {
    expect(sendConfirmation([TEAM], false)).toEqual({
      header: 'Mailing list',
      message:
        'Team (team@x.org) is a mailing list: everyone subscribed will receive this message. Send anyway?',
    });
    expect(sendConfirmation([TEAM, ALL], false)?.message).toContain(
      'Team (team@x.org), all@x.org are mailing lists',
    );
  });

  it('warns about a missing attachment, alone or with lists', () => {
    expect(sendConfirmation([], true)?.header).toBe('No attachment');
    const both = sendConfirmation([ALL], true);
    expect(both?.header).toBe('Check before sending');
    expect(both?.message).toContain('nothing is attached');
    expect(both?.message).toContain('all@x.org is a mailing list');
  });
});
