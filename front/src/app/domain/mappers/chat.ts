import type {
  ChatPlanStep,
  BackendChatMessage,
  ChatAnswerStats,
  ChatCalendar,
  ChatFile,
  ChatMessage,
  ChatPreset,
  ChatRole,
  ChatAttachment,
  ChatToolCall,
} from '../contracts/chat';
import type { CalendarRecord } from '../contracts/time';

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

const ATTACHMENT_KINDS: ReadonlySet<string> = new Set(['task', 'mail', 'contact', 'project']);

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

/**
 * Calendar record in the shape the chat backend expects.
 *
 * @param record - SPA record.
 * @returns Chat calendar.
 */
export function toChatCalendar(record: CalendarRecord): ChatCalendar {
  return {
    title: record.title,
    project: record.project,
    date: record.date,
    time_spent: record.hours,
    description: record.description,
    location: record.location,
    attendees: record.attendees,
  };
}

/**
 * Parse the `chat_presets` setting (`[[title, message], …]`).
 *
 * @param value - Setting value.
 * @returns Presets.
 */
export function parsePresets(value: unknown): ChatPreset[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.flatMap((entry: unknown): ChatPreset[] => {
    if (!Array.isArray(entry)) {
      return [];
    }
    const [title, message] = entry as unknown[];
    return typeof title === 'string' && typeof message === 'string' ? [{ title, message }] : [];
  });
}

/**
 * Serialize presets for the `chat_presets` setting.
 *
 * @param presets - Presets.
 * @returns Stored value.
 */
export function serializePresets(presets: readonly ChatPreset[]): string[][] {
  return presets.map((preset) => [preset.title, preset.message]);
}
