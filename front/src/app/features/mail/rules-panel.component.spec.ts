import type { MailRule } from '@domain/contracts';
import { newAction, newTree } from './rule-model';
import { adoptSaved, draftOf, mergeDrafts, type RuleDraft } from './rules-panel.component';

/**
 * Build a saved rule.
 *
 * @param id - Rule id.
 * @param name - Rule name.
 * @returns Rule.
 */
function rule(id: string, name: string): MailRule {
  return {
    id,
    position: 0,
    account_ids: ['a'],
    name,
    enabled: true,
    conditions: newTree(),
    actions: [newAction('move', 'Archive')],
  };
}

describe('mergeDrafts', () => {
  it('keeps unsaved edits and new rules when the rules reload unchanged', () => {
    const shop = rule('1', 'Shop');
    const news = rule('2', 'News');
    const edited: RuleDraft = { ...shop, name: 'Shop (editing)' };
    const fresh: RuleDraft = { ...news, id: null, name: 'New' };
    const drafts = mergeDrafts([shop, news], {
      rules: [shop, news],
      drafts: [edited, news, fresh],
    });
    expect(drafts.map((draft) => draft.name)).toEqual(['Shop (editing)', 'News', 'New']);
  });

  it('takes the server version of a rule changed on the server', () => {
    const before = rule('1', 'Shop');
    const after = rule('1', 'Shop renamed');
    const drafts = mergeDrafts([after], { rules: [before], drafts: [{ ...before, name: 'x' }] });
    expect(drafts.map((draft) => draft.name)).toEqual(['Shop renamed']);
  });

  it('starts from the saved rules on first load', () => {
    expect(mergeDrafts([rule('1', 'Shop')], null).map((draft) => draft.id)).toEqual(['1']);
  });
});

describe('adoptSaved', () => {
  it('turns the saved new draft into the rule, without duplicates', () => {
    const shop = draftOf(rule('1', 'Shop'));
    const fresh: RuleDraft = { ...shop, id: null, name: 'New' };
    const saved = rule('2', 'New');
    expect(adoptSaved([shop, fresh], fresh, saved).map((draft) => draft.id)).toEqual(['1', '2']);
    const reloadedFirst = [shop, draftOf(saved), fresh];
    expect(adoptSaved(reloadedFirst, fresh, saved).map((draft) => draft.id)).toEqual(['1', '2']);
    const later = mergeDrafts([rule('1', 'Shop'), saved], {
      rules: [rule('1', 'Shop')],
      drafts: adoptSaved([shop, fresh], fresh, saved),
    });
    expect(later.map((draft) => draft.id)).toEqual(['1', '2']);
  });
});

describe('mergeDrafts on/off switch', () => {
  it('keeps edits in progress when only the switch changed on the server', () => {
    const before = rule('1', 'Shop');
    const after = { ...before, enabled: false };
    const editing: RuleDraft = { ...before, name: 'Shop (editing)' };
    const [draft] = mergeDrafts([after], { rules: [before], drafts: [editing] });
    expect(draft?.name).toBe('Shop (editing)');
    expect(draft?.enabled).toBe(false);
  });
});
