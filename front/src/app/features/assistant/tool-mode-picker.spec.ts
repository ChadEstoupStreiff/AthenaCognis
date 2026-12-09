import type { AssistantTool } from '@domain/contracts';
import { matchesTool } from './tool-mode-picker.component';

const TOOL: AssistantTool = {
  name: 'search_mail',
  description: 'Find stored mails by sender or subject.',
  writes: false,
  group: 'people',
  enabled: true,
};
const GROUP = {
  key: 'people',
  title: 'Mail & people',
  hint: 'Stored mail and contacts.',
  icon: 'pi pi-envelope',
} as const;

describe('matchesTool', () => {
  it('matches every tool on an empty search', () => {
    expect(matchesTool(TOOL, GROUP, '  ')).toBe(true);
  });

  it('matches name, description and section, ignoring case and underscores', () => {
    expect(matchesTool(TOOL, GROUP, 'search_mail')).toBe(true);
    expect(matchesTool(TOOL, GROUP, 'MAIL sender')).toBe(true);
    expect(matchesTool(TOOL, GROUP, 'people')).toBe(true);
  });

  it('requires every word', () => {
    expect(matchesTool(TOOL, GROUP, 'mail calendar')).toBe(false);
  });
});
