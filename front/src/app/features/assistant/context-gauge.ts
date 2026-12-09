import type { ChatContextSize } from '@domain/contracts';

/** Characters per token used to estimate the draft (the backend counts the rest). */
const CHARS_PER_TOKEN = 4;
const THOUSAND = 1000;
/** Share of the budget above which the gauge warns. */
const WARN_SHARE = 0.8;
const PERCENT = 100;

/** What the composer shows about the model's context. */
export interface ContextGauge {
  /** Short label, e.g. `12.4k / 90k`. */
  readonly label: string;
  /** Filled share of the budget, 0 to 100. */
  readonly percent: number;
  /** Close to or over the budget. */
  readonly warn: boolean;
  /** Breakdown shown on hover. */
  readonly detail: string;
}

/**
 * Write a token count briefly.
 *
 * @param tokens - Tokens.
 * @returns `950`, `12.4k`, `128k`.
 */
export function formatTokens(tokens: number): string {
  if (tokens < THOUSAND) {
    return String(Math.round(tokens));
  }
  const thousands = tokens / THOUSAND;
  return `${thousands >= PERCENT ? Math.round(thousands) : thousands.toFixed(1).replace(/\.0$/, '')}k`;
}

/**
 * Estimate the tokens of the message being written.
 *
 * @param draft - Composer text.
 * @returns Tokens.
 */
export function draftTokens(draft: string): number {
  return Math.ceil(draft.length / CHARS_PER_TOKEN);
}

/**
 * Lines explaining what the summary covers.
 *
 * @param size - Context size.
 * @returns Summary lines (none when nothing left the window).
 */
function summaryLines(size: ChatContextSize): string[] {
  const lines: string[] = [];
  if (size.summarized_messages > 0) {
    lines.push(`${size.summarized_messages} older messages replaced by a summary`);
  }
  if (size.pending_messages > 0) {
    lines.push(`${size.pending_messages} older messages will be summarized with the next answer`);
  }
  return lines;
}

/**
 * Build the composer gauge.
 *
 * @param size - Context size from the backend.
 * @param draft - Composer text.
 * @returns Gauge.
 */
export function contextGauge(size: ChatContextSize, draft: string): ContextGauge {
  const typed = draftTokens(draft);
  const used = size.used_tokens + typed;
  const share = size.budget_tokens > 0 ? used / size.budget_tokens : 0;
  const detail = [
    `Conversation: ${formatTokens(size.used_tokens - size.tools_tokens)} tokens`,
    `Tools: ${formatTokens(size.tools_tokens)}`,
    `Your message: ${formatTokens(typed)}`,
    `Budget: ${formatTokens(size.budget_tokens)} of a ${formatTokens(size.window_tokens)} model window`,
    ...summaryLines(size),
  ].join('\n');
  return {
    label: `${formatTokens(used)} / ${formatTokens(size.budget_tokens)}`,
    percent: Math.min(PERCENT, Math.round(share * PERCENT)),
    warn: share >= WARN_SHARE,
    detail,
  };
}
