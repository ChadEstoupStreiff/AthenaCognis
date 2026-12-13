import type {
  ChatPlanStep,
  BackendChatMessage,
  ChatAnswerStats,
  ChatAnswerTokens,
  ChatCalendar,
  ChatFile,
  ChatMessage,
  ChatPreset,
  ChatRole,
  ChatRouting,
  StoredChatPreset,
  ThinkingEffort,
  ChatAttachment,
  ChatToolCall,
} from '../contracts/chat';

const SECONDS_PER_MINUTE = 60;
const PLAN_STATUSES: ReadonlySet<string> = new Set(['pending', 'in_progress', 'done', 'skipped']);
const DESCRIPTION_PREFIX = /^User description: [\s\S]*?\n\nMessage: /;
const SYSTEM_ROLES: Readonly<Record<string, ChatRole>> = {
  user: 'user',
  'system-error': 'error',
  'system-cancelled': 'cancelled',
};

/**
 * Parse a JSON string, returning a fallback when invalid.
 *
 * @param raw - JSON text or null.
 * @returns The parsed value, or `null`.
 */
function parseJson(raw: string | null): unknown {
  if (raw === null || raw === '') {
    return null;
  }
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

/**
 * Read the stored source of a file.
 *
 * @param value - Stored source.
 * @returns Source, `manual` when unknown.
 */
function fileSource(value: unknown): ChatFile['source'] {
  return value === 'retrieved' || value === 'agent' ? value : 'manual';
}

/**
 * Normalize attached files (plain paths for user messages, `{path, source}` for answers).
 *
 * @param raw - Stored JSON.
 * @returns Files.
 */
export function parseChatFiles(raw: string | null): ChatFile[] {
  const value = parseJson(raw);
  if (!Array.isArray(value)) {
    return [];
  }
  return value.flatMap((item: unknown): ChatFile[] => {
    if (typeof item === 'string') {
      return [{ path: item, source: 'manual' }];
    }
    const record = (typeof item === 'object' && item !== null ? item : {}) as Record<
      string,
      unknown
    >;
    const path = record['path'];
    return typeof path === 'string' ? [{ path, source: fileSource(record['source']) }] : [];
  });
}

/**
 * Read one stored tool call, or `null` when malformed.
 *
 * @param item - Parsed JSON item.
 * @returns Tool call.
 */
function toToolCall(item: unknown): ChatToolCall | null {
  if (typeof item !== 'object' || item === null) {
    return null;
  }
  const record = item as Record<string, unknown>;
  const { name, ok, result } = record;
  const args = record['arguments'];
  if (typeof name !== 'string' || typeof ok !== 'boolean' || typeof result !== 'string') {
    return null;
  }
  return {
    name,
    ok,
    result,
    arguments: typeof args === 'object' && args !== null ? (args as Record<string, unknown>) : {},
  };
}

/**
 * Parse the tool calls stored with an answer.
 *
 * @param raw - Stored JSON (or an already-parsed list from the run state).
 * @returns Tool calls, empty when none or malformed.
 */
export function parseToolCalls(
  raw: string | readonly unknown[] | null | undefined,
): ChatToolCall[] {
  const value = typeof raw === 'string' ? parseJson(raw) : (raw ?? null);
  if (!Array.isArray(value)) {
    return [];
  }
  return value.flatMap((item: unknown) => {
    const call = toToolCall(item);
    return call === null ? [] : [call];
  });
}

const ATTACHMENT_KINDS: ReadonlySet<string> = new Set([
  'task',
  'mail',
  'contact',
  'project',
  'meeting',
]);

/**
 * Parse the tasks, mail, people and projects attached to a message.
 *
 * @param raw - Stored JSON.
 * @returns Attachments, malformed items dropped.
 */
export function parseAttachments(raw: string | null | undefined): ChatAttachment[] {
  const value = parseJson(raw ?? null);
  if (!Array.isArray(value)) {
    return [];
  }
  return value.flatMap((item: unknown): ChatAttachment[] => {
    if (typeof item !== 'object' || item === null) {
      return [];
    }
    const { kind, ref, title } = item as Record<string, unknown>;
    return typeof kind === 'string' && ATTACHMENT_KINDS.has(kind) && typeof ref === 'string'
      ? [
          {
            kind: kind as ChatAttachment['kind'],
            ref,
            title: typeof title === 'string' ? title : ref,
          },
        ]
      : [];
  });
}

/**
 * Read the stored speed and duration of an answer.
 *
 * @param message - Raw message.
 * @returns Stats, `null` when any value is missing.
 */
export function parseAnswerStats(message: BackendChatMessage): ChatAnswerStats | null {
  const { output_tokens, generation_seconds, total_seconds } = message;
  if (
    typeof output_tokens !== 'number' ||
    typeof generation_seconds !== 'number' ||
    typeof total_seconds !== 'number'
  ) {
    return null;
  }
  return {
    outputTokens: output_tokens,
    generationSeconds: generation_seconds,
    totalSeconds: total_seconds,
  };
}

/**
 * Read the stored token use of an answer.
 *
 * @param message - Raw message.
 * @returns Tokens, `null` when any count is missing.
 */
export function parseAnswerTokens(message: BackendChatMessage): ChatAnswerTokens | null {
  const { input_tokens, thinking_tokens, action_tokens, text_tokens, generated_tokens } = message;
  if (
    typeof input_tokens !== 'number' ||
    typeof thinking_tokens !== 'number' ||
    typeof action_tokens !== 'number' ||
    typeof text_tokens !== 'number' ||
    typeof generated_tokens !== 'number'
  ) {
    return null;
  }
  return {
    input: input_tokens,
    thinking: thinking_tokens,
    actions: action_tokens,
    text: text_tokens,
    output: generated_tokens,
  };
}

/**
 * Format a duration (`8.4 s`, `2 min 05 s`).
 *
 * @param seconds - Duration in seconds.
 * @returns Short label.
 */
function formatDuration(seconds: number): string {
  if (seconds < SECONDS_PER_MINUTE) {
    return `${seconds.toFixed(1)} s`;
  }
  const rounded = Math.round(seconds);
  const minutes = Math.floor(rounded / SECONDS_PER_MINUTE);
  const rest = String(rounded % SECONDS_PER_MINUTE).padStart(2, '0');
  return `${minutes} min ${rest} s`;
}

/**
 * Caption of an answer's speed and duration (`42.3 tok/s · 12.4 s`).
 *
 * @param stats - Stats.
 * @returns Label; speed omitted when the writing time is zero.
 */
export function formatAnswerStats(stats: ChatAnswerStats): string {
  const duration = formatDuration(stats.totalSeconds);
  if (stats.generationSeconds <= 0) {
    return duration;
  }
  const speed = stats.outputTokens / stats.generationSeconds;
  return `${speed.toFixed(1)} tok/s · ${duration}`;
}

/**
 * Remove the "User description: … Message: " prefix the backend stores in user messages.
 *
 * @param content - Stored content.
 * @returns What the user typed.
 */
export function stripUserDescription(content: string): string {
  return content.replace(DESCRIPTION_PREFIX, '');
}

/**
 * Normalize a stored message.
 *
 * @param message - Raw message.
 * @returns SPA message.
 */
export function toChatMessage(message: BackendChatMessage): ChatMessage {
  const role = SYSTEM_ROLES[message.user] ?? 'assistant';
  const calendars = parseJson(message.calendar);
  return {
    id: message.id,
    date: message.date,
    role,
    sender: role === 'assistant' ? message.user : '',
    content: role === 'user' ? stripUserDescription(message.content) : message.content,
    files: parseChatFiles(message.files),
    calendars: Array.isArray(calendars) ? (calendars as ChatCalendar[]) : [],
    tools: parseToolCalls(message.tools),
    attachments: parseAttachments(message.attachments),
    stats: role === 'assistant' ? parseAnswerStats(message) : null,
    tokens: role === 'assistant' || role === 'cancelled' ? parseAnswerTokens(message) : null,
    roundsExhausted: message.rounds_exhausted === true,
    plan: parsePlan(message.plan),
    thinking: message.thinking ?? '',
  };
}

/**
 * Read the stored plan of an answer.
 *
 * @param raw - JSON list, null or absent.
 * @returns Steps (malformed ones skipped).
 */
export function parsePlan(raw: string | null | undefined): ChatPlanStep[] {
  const parsed = parseJson(raw ?? null);
  if (!Array.isArray(parsed)) {
    return [];
  }
  return parsed.filter(
    (step): step is ChatPlanStep =>
      typeof step === 'object' &&
      step !== null &&
      typeof (step as ChatPlanStep).text === 'string' &&
      PLAN_STATUSES.has((step as ChatPlanStep).status),
  );
}

/** Thinking efforts a preset may set. */
const PRESET_EFFORTS: ReadonlySet<string> = new Set([
  'default',
  'off',
  'low',
  'medium',
  'high',
  'max',
]);

/**
 * Read a stored routing.
 *
 * @param value - Stored value.
 * @returns Provider and model, `null` when absent or malformed.
 */
function presetRouting(value: unknown): ChatRouting | null {
  if (typeof value !== 'object' || value === null) {
    return null;
  }
  const { provider, model } = value as Record<string, unknown>;
  return typeof provider === 'string' &&
    typeof model === 'string' &&
    provider !== '' &&
    model !== ''
    ? { provider, model }
    : null;
}

/**
 * Read the AI settings a stored preset overrides.
 *
 * @param fields - Stored preset object.
 * @returns Routing, effort and plan mode, `null` for each one absent or malformed.
 */
function presetOverrideFields(
  fields: Readonly<Record<string, unknown>>,
): Pick<ChatPreset, 'routing' | 'effort' | 'plan'> {
  const { routing, effort, plan } = fields;
  return {
    routing: presetRouting(routing),
    effort:
      typeof effort === 'string' && PRESET_EFFORTS.has(effort) ? (effort as ThinkingEffort) : null,
    plan: typeof plan === 'boolean' ? plan : null,
  };
}

/**
 * Read one stored preset.
 *
 * @param entry - Legacy `[title, message]` pair or preset object.
 * @returns Preset, `null` when malformed.
 */
function toPreset(entry: unknown): ChatPreset | null {
  const fields: Readonly<Record<string, unknown>> = Array.isArray(entry)
    ? { title: entry[0], message: entry[1] }
    : typeof entry === 'object' && entry !== null
      ? (entry as Record<string, unknown>)
      : {};
  const { title, message } = fields;
  if (typeof title !== 'string' || typeof message !== 'string') {
    return null;
  }
  return { title, message, ...presetOverrideFields(fields) };
}

/**
 * Parse the `chat_presets` setting.
 *
 * @param value - Setting value: list of `[title, message]` pairs or preset objects.
 * @returns Presets.
 */
export function parsePresets(value: unknown): ChatPreset[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.map(toPreset).filter((preset): preset is ChatPreset => preset !== null);
}

/**
 * Serialize presets for the `chat_presets` setting (overrides left unset are omitted).
 *
 * @param presets - Presets.
 * @returns Stored value.
 */
export function serializePresets(presets: readonly ChatPreset[]): StoredChatPreset[] {
  return presets.map((preset) => ({
    title: preset.title,
    message: preset.message,
    ...(preset.routing === null ? {} : { routing: preset.routing }),
    ...(preset.effort === null ? {} : { effort: preset.effort }),
    ...(preset.plan === null ? {} : { plan: preset.plan }),
  }));
}
