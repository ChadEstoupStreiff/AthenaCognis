import type { ChatContextSize } from '@domain/contracts';
import { contextGauge, draftTokens, formatTokens } from './context-gauge';

const SIZE: ChatContextSize = {
  used_tokens: 6000,
  budget_tokens: 10000,
  window_tokens: 14000,
  total_messages: 30,
  summarized_messages: 12,
  pending_messages: 2,
  tools_tokens: 1000,
};

describe('context gauge', () => {
  it('writes token counts briefly', () => {
    expect(formatTokens(950)).toBe('950');
    expect(formatTokens(12400)).toBe('12.4k');
    expect(formatTokens(4000)).toBe('4k');
    expect(formatTokens(128000)).toBe('128k');
  });

  it('adds the draft and explains the summary', () => {
    const gauge = contextGauge(SIZE, 'x'.repeat(8000));
    expect(draftTokens('x'.repeat(8000))).toBe(2000);
    expect(gauge.label).toBe('8k / 10k');
    expect(gauge.percent).toBe(80);
    expect(gauge.warn).toBe(true);
    expect(gauge.detail).toContain('Conversation: 5k tokens');
    expect(gauge.detail).toContain('12 older messages replaced by a summary');
    expect(gauge.detail).toContain('2 older messages will be summarized');
  });

  it('stays calm with room left', () => {
    expect(contextGauge({ ...SIZE, summarized_messages: 0, pending_messages: 0 }, '').warn).toBe(
      false,
    );
  });
});
