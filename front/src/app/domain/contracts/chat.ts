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
}

/** Speed and duration of an answer. */
export interface ChatAnswerStats {
  readonly outputTokens: number;
  readonly generationSeconds: number;
  readonly totalSeconds: number;
}

/** Kind of item the attach picker searches (post-its are attached as files). */
export type ContextKind = 'task' | 'mail' | 'note' | 'contact' | 'project';

/** Search result of the attach picker (`GET /chat/context/search`). */
export interface ContextItem {
  readonly kind: ContextKind;
  /** Task id, mail id, note path, contact id or project name. */
  readonly ref: string;
  readonly title: string;
  readonly subtitle: string | null;
  /** `YYYY-MM-DD` (due day, mail day, note day), null when none. */
  readonly date: string | null;
}

/** Task, mail, person or project attached to a message. */
export interface ChatAttachment {
  readonly kind: Exclude<ContextKind, 'note'>;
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
}

/** Tools and approval of one answer (`POST /chat/{id}/regenerate`). */
export interface ChatGenerationOptions {
  /** Tools picked for this answer (empty: none). */
  readonly tools: readonly string[];
  /** Picked tools whose calls wait for the user's approval. */
  readonly ask: readonly string[];
}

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
}

/** User's answer to the pending tool calls (`POST /chat/{id}/approve`). */
export interface ChatToolDecision {
  /** Decision per pending call, in order. */
  readonly approved: readonly boolean[];
  /** Run every later call of this answer without asking again. */
  readonly autoApproveRest: boolean;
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
}

/** Message preset (stored as `[title, message]` in the `chat_presets` setting). */
export interface ChatPreset {
  readonly title: string;
  readonly message: string;
}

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
    | 'activity'
    | 'conversation'
    | 'internet'
    | 'code'
    | 'profile';
  /** Offered to the model with the current settings. */
  readonly enabled: boolean;
}
