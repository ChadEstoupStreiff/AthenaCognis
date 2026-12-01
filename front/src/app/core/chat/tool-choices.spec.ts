import type { AssistantTool } from '@domain/contracts';
import { approvalOf, pickedTools, toolOffered } from './tool-choices';

const READ: AssistantTool = {
  name: 'search_files',
  description: '',
  writes: false,
  group: 'search',
  enabled: true,
};
const WRITE: AssistantTool = {
  name: 'create_task',
  description: '',
  writes: true,
  group: 'edit',
  enabled: true,
};

describe('tool choices', () => {
  it('offers write tools only when changes are allowed', () => {
    expect(toolOffered(WRITE, true, false)).toBe(false);
    expect(toolOffered(READ, true, false)).toBe(true);
    expect(toolOffered(READ, false, true)).toBe(false);
  });

  it('keeps the offered tools that are not unticked', () => {
    expect(pickedTools([READ, WRITE], new Set(['create_task']))).toEqual(['search_files']);
  });

  it('reads approval per tool, ask first by default', () => {
    const modes = { edit_chat_context: 'auto', log_time: 'ask' };
    expect(approvalOf(modes, 'edit_chat_context')).toBe('auto');
    expect(approvalOf(modes, 'log_time')).toBe('ask');
    expect(approvalOf(modes, 'search_files')).toBe('ask');
    expect(approvalOf('auto', 'search_files')).toBe('ask');
  });
});
