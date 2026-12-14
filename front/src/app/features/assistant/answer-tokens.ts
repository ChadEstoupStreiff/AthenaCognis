import type { ChatAnswerTokens, ChatMessage } from '@domain/contracts';
import { formatTokens } from './context-gauge';

const NO_TOKENS: ChatAnswerTokens = { input: 0, thinking: 0, actions: 0, text: 0, output: 0 };

/** Total tokens of a conversation, shown under the context gauge. */
export interface ChatTokensSummary {
  /** Label, e.g. `152k tokens used`. */
  readonly label: string;
  /** Compact label for phones and tablets, e.g. `152k tokens`. */
  readonly short: string;
  /** Breakdown shown on hover. */
  readonly detail: string;
}

/**
 * Tokens an answer used in all (prompt and output).
 *
 * @param tokens - Token use.
 * @returns Tokens.
 */
export function totalTokens(tokens: ChatAnswerTokens): number {
  return tokens.input + tokens.output;
}

/**
 * Describe the output parts that are not empty.
 *
 * @param tokens - Token use.
 * @returns Parts, e.g. `['1.2k thinking', '300 actions']`.
 */
function outputParts(tokens: ChatAnswerTokens): string[] {
  const parts: [number, string][] = [
    [tokens.thinking, 'thinking'],
    [tokens.actions, 'actions'],
    [tokens.text, 'text'],
  ];
  return parts
    .filter(([count]) => count > 0)
    .map(([count, name]) => `${formatTokens(count)} ${name}`);
}

/**
 * Caption of an answer's token use.
 *
 * @param tokens - Token use.
 * @returns Label, e.g. `12.4k tokens (10k in · 2.4k out: 1.2k thinking, 300 actions, 900 text)`.
 */
export function formatAnswerTokens(tokens: ChatAnswerTokens): string {
  const parts = outputParts(tokens);
  const output = `${formatTokens(tokens.output)} out${parts.length > 0 ? `: ${parts.join(', ')}` : ''}`;
  return `${formatTokens(totalTokens(tokens))} tokens (${formatTokens(tokens.input)} in · ${output})`;
}

/**
 * Add up the token use of a conversation's answers.
 *
 * @param messages - Messages.
 * @returns Sums by kind.
 */
export function sumTokens(messages: readonly ChatMessage[]): ChatAnswerTokens {
  return messages.reduce(
    (sum, { tokens }) =>
      tokens === null
        ? sum
        : {
            input: sum.input + tokens.input,
            thinking: sum.thinking + tokens.thinking,
            actions: sum.actions + tokens.actions,
            text: sum.text + tokens.text,
            output: sum.output + tokens.output,
          },
    NO_TOKENS,
  );
}

/**
 * Build the conversation total shown under the context gauge.
 *
 * @param messages - Messages.
 * @returns Summary, `null` when no answer was measured.
 */
export function chatTokensSummary(messages: readonly ChatMessage[]): ChatTokensSummary | null {
  const sum = sumTokens(messages);
  const total = totalTokens(sum);
  if (total === 0) {
    return null;
  }
  const detail = [
    `All answers of this chat: ${formatTokens(total)} tokens`,
    `Prompt: ${formatTokens(sum.input)}`,
    `Output: ${formatTokens(sum.output)}`,
    `Thinking: ${formatTokens(sum.thinking)}`,
    `Actions: ${formatTokens(sum.actions)}`,
    `Text: ${formatTokens(sum.text)}`,
  ].join('\n');
  const tokens = `${formatTokens(total)} tokens`;
  return { label: `${tokens} used`, short: tokens, detail };
}
