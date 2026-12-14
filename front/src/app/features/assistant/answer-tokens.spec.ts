import type { ChatAnswerTokens, ChatMessage } from '@domain/contracts';
import { chatTokensSummary, formatAnswerTokens, sumTokens, totalTokens } from './answer-tokens';

const USED: ChatAnswerTokens = {
  input: 10000,
  thinking: 1200,
  actions: 300,
  text: 900,
  output: 2400,
};

/**
 * Build a message carrying a token use.
 *
 * @param tokens - Token use, null for questions.
 * @returns Message.
 */
function message(tokens: ChatAnswerTokens | null): ChatMessage {
  return {
    id: 'm',
    date: 'd',
    role: tokens === null ? 'user' : 'assistant',
    sender: '',
    content: '',
    files: [],
    calendars: [],
    tools: [],
    attachments: [],
    stats: null,
    tokens,
    roundsExhausted: false,
    plan: [],
    thinking: '',
  };
}

describe('answer tokens', () => {
  it('counts prompt and output in the total', () => {
    expect(totalTokens(USED)).toBe(12400);
  });

  it('captions an answer with its parts', () => {
    expect(formatAnswerTokens(USED)).toBe(
      '12.4k tokens (10k in · 2.4k out: 1.2k thinking, 300 actions, 900 text)',
    );
  });

  it('leaves empty parts out of the caption', () => {
    expect(formatAnswerTokens({ input: 500, thinking: 0, actions: 0, text: 40, output: 40 })).toBe(
      '540 tokens (500 in · 40 out: 40 text)',
    );
  });

  it('sums the answers of a chat and skips questions', () => {
    const sum = sumTokens([message(null), message(USED), message(USED)]);
    expect(sum).toEqual({ input: 20000, thinking: 2400, actions: 600, text: 1800, output: 4800 });
  });

  it('summarizes the chat total, none before any measured answer', () => {
    expect(chatTokensSummary([message(null)])).toBeNull();
    const summary = chatTokensSummary([message(USED)]);
    expect(summary?.label).toBe('12.4k tokens used');
    expect(summary?.short).toBe('12.4k tokens');
    expect(summary?.detail).toContain('Thinking: 1.2k');
  });
});
