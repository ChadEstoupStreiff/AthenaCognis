/** Chat session (`GET /chat/list`). */
export interface ChatSession {
  readonly id: string;
  readonly title: string;
  readonly description: string | null;
  readonly date: string;
  /** Provider chosen for this conversation, null = Assistant routing of the settings. */
  readonly ai_type?: string | null;
  /** Model chosen for this conversation, null = Assistant routing of the settings. */
  readonly model?: string | null;
  /** Kept on top of the conversation list. */
  readonly pinned?: boolean;
}

/** Provider and model of one conversation. */
export interface ChatRouting {
  readonly provider: string;
  readonly model: string;
}

/** Raw chat message (`files`/`calendar` are JSON strings). */
export interface BackendChatMessage {
  readonly id: string;
  readonly session_id: string;
  readonly date: string;
  readonly user: string;
  readonly files: string | null;
  readonly calendar: string | null;
  readonly content: string;
  /** Tool calls of an answer (JSON list), absent or null when no tool ran. */
  readonly tools?: string | null;
  /** Attached tasks, mail, people and projects (JSON list), absent or null when none. */
  readonly attachments?: string | null;
  /** Tokens the model wrote for an answer, null for questions, errors and older answers. */
  readonly output_tokens?: number | null;
  /** Seconds the model spent writing them (from its first streamed chunk, summed over rounds). */
  readonly generation_seconds?: number | null;
  /** Seconds from the question to the stored answer (tool runs and approvals included). */
  readonly total_seconds?: number | null;
  /** True when the answer stopped early (budget spent, repeated calls). */
  readonly rounds_exhausted?: boolean | null;
  /** Plan of an answer made in plan mode (JSON list), null otherwise. */
  readonly plan?: string | null;
  /** What the model said between tool calls and its reasoning, null when nothing. */
  readonly thinking?: string | null;
  /** Prompt tokens of an answer, summed over its model rounds (null for questions and older answers). */
  readonly input_tokens?: number | null;
  /** Reasoning tokens of an answer (hidden reasoning included when the provider reports it). */
  readonly thinking_tokens?: number | null;
  /** Tokens of the tool calls the model wrote. */
  readonly action_tokens?: number | null;
  /** Tokens of the answer text. */
  readonly text_tokens?: number | null;
  /** Output total of an answer (provider count when reported). */
  readonly generated_tokens?: number | null;
}

/** One step of a plan-mode answer. */
export interface ChatPlanStep {
  readonly text: string;
  readonly status: 'pending' | 'in_progress' | 'done' | 'skipped';
  /** Short result, or why it was skipped. */
  readonly note: string;
}

/** Speed and duration of an answer. */
export interface ChatAnswerStats {
  readonly outputTokens: number;
  readonly generationSeconds: number;
  readonly totalSeconds: number;
}

/** Tokens an answer used over its model rounds. */
export interface ChatAnswerTokens {
  readonly input: number;
  readonly thinking: number;
  readonly actions: number;
  readonly text: number;
  /** Output total: provider count when reported, at least thinking + actions + text. */
  readonly output: number;
}

/** Kind of item the smart link picker searches (post-its and files are attached as files). */
export type ContextKind =
  'task' | 'mail' | 'note' | 'contact' | 'project' | 'meeting' | 'calendar' | 'file';

/** Search result of the attach picker (`GET /chat/context/search`). */
export interface ContextItem {
  readonly kind: ContextKind;
  /** Task id, mail id, note or file path, contact id, project name, meeting or time entry id. */
  readonly ref: string;
  readonly title: string;
  readonly subtitle: string | null;
  /** `YYYY-MM-DD` (due day, mail day, note day), null when none. */
  readonly date: string | null;
}

/** Task, mail, person, project, meeting or time entry attached to a message. */
export interface ChatAttachment {
  readonly kind: Exclude<ContextKind, 'note' | 'file'>;
  readonly ref: string;
  readonly title: string;
}

/** One tool call the assistant made while answering. */
export interface ChatToolCall {
  readonly name: string;
  readonly arguments: Readonly<Record<string, unknown>>;
  readonly ok: boolean;
  readonly result: string;
}

/** Calendar record as the chat backend expects it (`ChatMessageRequest.calendars`). */
export interface ChatCalendar {
  readonly title: string;
  readonly project: string;
  readonly date: string;
  readonly time_spent: number;
  readonly description: string | null;
  readonly location: string | null;
  readonly attendees: string | null;
}

/** File attached to a message (`retrieved` = found by RAG, `agent` = added by the assistant). */
export interface ChatFile {
  readonly path: string;
  readonly source: 'manual' | 'retrieved' | 'agent';
}

/** Who wrote a message. */
export type ChatRole = 'user' | 'assistant' | 'error' | 'cancelled';

/** Chat message as used by the SPA. */
export interface ChatMessage {
  readonly id: string;
  readonly date: string;
  readonly role: ChatRole;
  /** Model label for assistant messages (`<ai_type> - <model>`). */
  readonly sender: string;
  readonly content: string;
  readonly files: readonly ChatFile[];
  readonly calendars: readonly ChatCalendar[];
  readonly tools: readonly ChatToolCall[];
  readonly attachments: readonly ChatAttachment[];
  /** Speed and duration, null when not measured. */
  readonly stats: ChatAnswerStats | null;
  /** Tokens used by an answer (stopped ones too), null when not measured. */
  readonly tokens: ChatAnswerTokens | null;
  /** The answer stopped early (budget spent, repeated calls): it can be continued. */
  readonly roundsExhausted: boolean;
  /** Plan of a plan-mode answer, empty otherwise. */
  readonly plan: readonly ChatPlanStep[];
  /** What the model said between tool calls and its reasoning, empty when nothing. */
  readonly thinking: string;
}

/** Tools and approval of one answer (`POST /chat/{id}/regenerate`). */
export interface ChatGenerationOptions {
  /** Tools picked for this answer (empty: none). */
  readonly tools: readonly string[];
  /** Picked tools whose calls wait for the user's approval. */
  readonly ask: readonly string[];
  /** Plan mode: the assistant proposes a plan, reviewed by the user, before acting. */
  readonly plan?: boolean;
  /** Thinking effort of the answer. */
  readonly effort?: ThinkingEffort;
}

/** How hard the model thinks: `default` leaves it to the provider. */
export type ThinkingEffort = 'default' | 'off' | 'low' | 'medium' | 'high' | 'max';

/** Body of `POST /chat/{id}/message`. */
export interface ChatMessageRequest extends ChatGenerationOptions {
  readonly content: string;
  readonly files: readonly string[];
  readonly calendars: readonly ChatCalendar[];
  readonly attachments: readonly ChatAttachment[];
}

/** Tool approval: run calls at once, or wait for the user. */
export type ToolApproval = 'auto' | 'ask';

/** Tool call waiting for the user's approval. */
export interface ChatPendingCall {
  readonly name: string;
  readonly arguments: Readonly<Record<string, unknown>>;
  /** Why it is asked even though the tool runs automatically (outside content was read first). */
  readonly reason?: string | null;
}

/** User's answer to the pending tool calls (`POST /chat/{id}/approve`). */
export interface ChatToolDecision {
  /** Decision per pending call, in order. */
  readonly approved: readonly boolean[];
  /** Run every later call of this answer without asking again. */
  readonly autoApproveRest: boolean;
  /** Arguments as the user edited them, per call (`null` = run as written); omitted when none changed. */
  readonly arguments?: readonly (Readonly<Record<string, ToolArgumentValue>> | null)[];
}

/** Generation state (`GET /chat/{id}/is_running`). */
export interface ChatRunState {
  /** `titling`: answer saved, the AI is (re)naming the conversation. */
  readonly state: 'running' | 'titling' | 'not_running';
  readonly answer?: string;
  /** Tool calls finished so far. */
  readonly tools?: readonly ChatToolCall[];
  /** Tool calls waiting for approval (ask-first mode). */
  readonly pending?: readonly ChatPendingCall[];
  /** Model round running now (1-based), 0 before the first. */
  readonly round?: number;
  /** Most model rounds allowed for this answer, 0 for no limit. */
  readonly max_rounds?: number;
  /** `checking` while the model reviews its answer before giving it. */
  readonly phase?: 'working' | 'checking';
  /** Plan of a plan-mode answer so far. */
  readonly plan?: readonly ChatPlanStep[];
  /** What the model said between tool calls and its reasoning so far. */
  readonly thinking?: string;
}

/** How full the model's context is for the next message (`GET /chat/context/size`). */
export interface ChatContextSize {
  /** Prompt tokens: system text, kept messages, summary and tools (the draft is not counted). */
  readonly used_tokens: number;
  /** Tokens the conversation may use. */
  readonly budget_tokens: number;
  /** Context window of the model. */
  readonly window_tokens: number;
  readonly total_messages: number;
  /** Older messages replaced by the running summary. */
  readonly summarized_messages: number;
  /** Older messages out of the window, summarized at the next answer. */
  readonly pending_messages: number;
  /** Tokens of the tool rules and declarations. */
  readonly tools_tokens: number;
}

/** Message preset of the `chat_presets` setting, with the AI settings it applies when used. */
export interface ChatPreset {
  readonly title: string;
  readonly message: string;
  /** Provider and model to switch the conversation to, `null` to keep the current one. */
  readonly routing: ChatRouting | null;
  /** Thinking effort to use, `null` to keep the current one. */
  readonly effort: ThinkingEffort | null;
  /** Plan mode to turn on or off, `null` to keep the current one. */
  readonly plan: boolean | null;
}

/** Stored preset: a legacy `[title, message]` pair, or an object with optional overrides. */
export type StoredChatPreset =
  | readonly [string, string]
  | {
      readonly title: string;
      readonly message: string;
      readonly routing?: ChatRouting;
      readonly effort?: ThinkingEffort;
      readonly plan?: boolean;
    };

/** Coverage and build progress of the retrieval (RAG) index (`GET /chat/rag/status`). */
export interface RagIndexStatus {
  /** Summarized files with an embedding. */
  readonly indexed: number;
  /** Summarized files (only summarized files can be indexed). */
  readonly indexable: number;
  readonly running: boolean;
  /** Files encoded by the current or last build. */
  readonly done: number;
  /** Files the current or last build had to encode. */
  readonly total: number;
  readonly error: string | null;
}

/** Value of a tool argument as the approval card edits it. */
export type ToolArgumentValue = string | number | boolean | readonly string[] | null;

/** One argument of an assistant tool. */
export interface AssistantToolParam {
  readonly name: string;
  readonly type: 'string' | 'integer' | 'number' | 'boolean' | 'string[]';
  readonly description: string;
  readonly required: boolean;
}

/** Assistant tool (`GET /chat/tools`). */
export interface AssistantTool {
  readonly name: string;
  readonly description: string;
  /** Changes the user's data (create, log, link); gated by "Allow changes". */
  readonly writes: boolean;
  /** Popup section. */
  readonly group:
    | 'files'
    | 'projects'
    | 'time'
    | 'people'
    | 'notes'
    | 'meetings'
    | 'activity'
    | 'conversation'
    | 'internet'
    | 'code'
    | 'profile';
  /** Offered to the model with the current settings. */
  readonly enabled: boolean;
  /** Arguments, in declaration order (absent from older backends). */
  readonly params?: readonly AssistantToolParam[];
}
