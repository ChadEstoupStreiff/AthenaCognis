import type { MailConditionGroup } from '@domain/contracts';
import {
  addableActions,
  describeConditions,
  describeRule,
  fitActions,
  isGroup,
  newAction,
  newCondition,
  newTree,
  senderOptions,
  withItem,
} from './rule-model';

describe('rule model', () => {
  it('replaces and removes group items without touching the original', () => {
    const tree: MailConditionGroup = {
      op: 'all',
      items: [newCondition('ai'), newCondition('sender')],
    };
    const replaced = withItem(tree, 1, { op: 'any', items: [newCondition('header')] });
    expect(isGroup(replaced.items[1] ?? newCondition('ai'))).toBe(true);
    expect(
      withItem(tree, 0, null).items.map((item) => ('type' in item ? item.type : 'group')),
    ).toEqual(['sender']);
    expect(tree.items).toHaveLength(2);
  });

  it('offers one destination per rule', () => {
    const types = (actions: Parameters<typeof addableActions>[0]): string[] =>
      addableActions(actions).map((entry) => entry.type);
    expect(types([])).toContain('move');
    expect(types([newAction('move', 'Archive')])).toEqual(['reply', 'forward', 'trash_after']);
    expect(types([newAction('ai_folder')])).not.toContain('move');
  });

  it('starts new rules with one regex condition and dated defaults', () => {
    expect(newTree().items).toEqual([{ type: 'regex', field: 'from', pattern: '' }]);
    const time = newCondition('time');
    expect(time.type === 'time' && time.tz.length > 0).toBe(true);
    expect(newAction('trash_after')).toEqual({ type: 'trash_after', days: 7 });
  });
});

describe('senderOptions', () => {
  it('offers known senders and keeps picked addresses that are not among them', () => {
    const options = senderOptions(
      [
        { email: 'ann@shop.org', name: 'Ann' },
        { email: 'bob@x.org', name: '' },
      ],
      ['ANN@shop.org', 'new@y.org'],
    );
    expect(options).toEqual([
      { email: 'new@y.org', label: 'new@y.org' },
      { email: 'ann@shop.org', label: 'Ann <ann@shop.org>' },
      { email: 'bob@x.org', label: 'bob@x.org' },
    ]);
  });
});

describe('fitActions', () => {
  it('keeps actions on folders every account has, fixes the others', () => {
    const actions = [
      newAction('move', 'Only/A'),
      { type: 'ai_folder' as const, folders: ['Archive', 'Only/A'] },
      newAction('trash_after'),
    ];
    expect(fitActions(actions, ['Archive'])).toEqual([
      { type: 'move', folder: 'Archive' },
      { type: 'ai_folder', folders: ['Archive'] },
      { type: 'trash_after', days: 7 },
    ]);
  });
});

describe('describeRule', () => {
  const context = {
    accountEmails: ['me@x.org', 'work@y.org'],
    folderLabel: (name: string) => name.replace('/', ' / '),
  };

  it('describes conditions, groups, negations and actions in plain English', () => {
    const text = describeRule(
      {
        account_ids: ['a', 'b'],
        name: 'Shop',
        enabled: true,
        conditions: {
          op: 'all',
          items: [
            { type: 'regex', field: 'from', pattern: 'shop' },
            {
              op: 'any',
              items: [
                { type: 'attachment', kind: 'pdf', min_kb: 100 },
                { type: 'sender', value: 'vip', not: true },
              ],
            },
          ],
        },
        actions: [
          { type: 'forward', to: 'acc@z.org' },
          { type: 'move', folder: 'Bills/2026' },
        ],
      },
      context,
    );
    expect(text).toBe(
      'When a new mail arriving in me@x.org and work@y.org matches: the sender matches /shop/ and ' +
        '(it has a PDF attachment of at least 100 KB in total or not (the sender is a VIP)), ' +
        'the rule will forward it to acc@z.org and move it to Bills / 2026. ' +
        'Only the first matching rule runs.',
    );
  });

  it('describes catch-all and action-less rules, and switched-off ones', () => {
    const text = describeRule(
      { account_ids: ['a'], name: '', enabled: false, conditions: newTree(), actions: [] },
      { accountEmails: [], folderLabel: (name) => name },
    );
    expect(text).toContain('it is left as it is and the rules below are skipped');
    expect(text).toContain('switched off');
    expect(describeConditions({ op: 'all', items: [] })).toBe('');
    const everyMail = describeRule(
      {
        account_ids: ['a'],
        name: '',
        enabled: true,
        conditions: { op: 'all', items: [] },
        actions: [{ type: 'trash_after', days: 3 }],
      },
      { accountEmails: [], folderLabel: (name) => name },
    );
    expect(
      everyMail.startsWith('Every new mail, the rule will move it to the Trash after 3 days.'),
    ).toBe(true);
  });
});
