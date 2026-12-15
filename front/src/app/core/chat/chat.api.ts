import { inject, Injectable } from '@angular/core';
import type {
  AssistantTool,
  BackendChatMessage,
  ChatMessage,
  ChatGenerationOptions,
  ChatMessageRequest,
  ChatRouting,
  ChatContextSize,
  ChatRunState,
  ChatSession,
  ChatToolDecision,
  ContextItem,
  ContextKind,
  RagIndexStatus,
} from '@domain/contracts';
import { toChatMessage } from '@domain/mappers';
import { ApiClient, backendUrl } from '../api/api-client';
import { DataSync } from '../state/data-sync.service';

/** Chat sessions and messages. */
@Injectable({ providedIn: 'root' })
export class ChatApi {
  private readonly api = inject(ApiClient);
  private readonly sync = inject(DataSync);

  /**
   * Sessions, newest first.
   *
   * @returns Sessions.
   */
  sessions(): Promise<ChatSession[]> {
    return this.api.get<ChatSession[]>(backendUrl('/chat/list'));
  }

  /**
   * Create a session.
   *
   * @param title - Title.
   * @returns New session id.
   */
  async create(title: string): Promise<string> {
    const session = await this.api.post<{ id: string }>(backendUrl('/chat/create'), undefined, {
      params: { title },
    });
    this.sync.invalidate('chat');
    return session.id;
  }

  /**
   * Rename/describe a session.
   *
   * @param id - Session id.
   * @param title - Title.
   * @param description - Description.
   */
  async edit(id: string, title: string, description: string): Promise<void> {
    await this.api.put(backendUrl(`/chat/${id}/edit`), undefined, {
      params: { title, description },
    });
    this.sync.invalidate('chat');
  }

  /**
   * Pin a session on top of the list, or unpin it.
   *
   * @param id - Session id.
   * @param pinned - Whether it stays on top.
   */
  async setPinned(id: string, pinned: boolean): Promise<void> {
    await this.api.put(backendUrl(`/chat/${id}/pin`), { pinned });
    this.sync.invalidate('chat');
  }

  /**
   * Choose the provider and model of a session.
   *
   * @param id - Session id.
   * @param routing - Provider and model, `null` to follow the settings again.
   */
  async setRouting(id: string, routing: ChatRouting | null): Promise<void> {
    await this.api.put(backendUrl(`/chat/${id}/model`), {
      ai_type: routing?.provider ?? null,
      model: routing?.model ?? null,
    });
    this.sync.invalidate('chat');
  }

  /**
   * Delete a session.
   *
   * @param id - Session id.
   */
  async delete(id: string): Promise<void> {
    await this.api.delete(backendUrl(`/chat/${id}`));
    this.sync.invalidate('chat');
  }

  /**
   * Messages of a session, oldest first.
   *
   * @param id - Session id.
   * @returns Messages.
   */
  async messages(id: string): Promise<ChatMessage[]> {
    return (await this.api.get<BackendChatMessage[]>(backendUrl(`/chat/${id}/messages`))).map(
      toChatMessage,
    );
  }

  /**
   * Send a message (the answer is generated in the background).
   *
   * @param id - Session id.
   * @param request - Message.
   */
  async send(id: string, request: ChatMessageRequest): Promise<void> {
    await this.api.post(backendUrl(`/chat/${id}/message`), request);
  }

  /**
   * Generation state with the partial answer.
   *
   * @param id - Session id.
   * @returns State.
   */
  runState(id: string): Promise<ChatRunState> {
    return this.api.get<ChatRunState>(backendUrl(`/chat/${id}/is_running`), { silent: true });
  }

  /**
   * Address of the live state stream of an answer (server-sent events).
   *
   * @param id - Session id.
   * @param waitForStart - Keep listening a few seconds when nothing runs yet (message just sent).
   * @returns Stream URL.
   */
  eventsUrl(id: string, waitForStart: boolean): string {
    return `${backendUrl(`/chat/${id}/events`)}${waitForStart ? '?wait=true' : ''}`;
  }

  /**
   * How full the model's context is for the next message.
   *
   * @param id - Session id, `undefined` for a new conversation.
   * @param tools - Tools picked in the composer.
   * @returns Context size.
   */
  contextSize(id: string | undefined, tools: readonly string[]): Promise<ChatContextSize> {
    const params = { tools, no_tools: tools.length === 0 ? 'true' : undefined, session_id: id };
    return this.api.get<ChatContextSize>(backendUrl('/chat/context/size'), {
      params,
      silent: true,
    });
  }

  /**
   * Branch a conversation before one message (to send an edited version of it).
   *
   * @param id - Session id.
   * @param messageId - First message left out.
   * @returns Id of the new conversation.
   */
  async fork(id: string, messageId: string): Promise<string> {
    const branch = await this.api.post<{ id: string }>(backendUrl(`/chat/${id}/fork`), {
      message_id: messageId,
    });
    this.sync.invalidate('chat');
    return branch.id;
  }

  /**
   * Stop the generation.
   *
   * @param id - Session id.
   */
  async cancel(id: string): Promise<void> {
    await this.api.post(backendUrl(`/chat/${id}/cancel`), undefined, { silent: true });
  }

  /**
   * Answer the last question again, without adding a message.
   *
   * @param id - Session id.
   * @param options - Retrieval, tools and approval.
   */
  async regenerate(id: string, options: ChatGenerationOptions): Promise<void> {
    await this.api.post(backendUrl(`/chat/${id}/regenerate`), options);
  }

  /**
   * Approve or decline the tool calls a running answer waits on.
   *
   * @param id - Session id.
   * @param decision - Decision per pending call, and whether later calls of this answer run without asking.
   */
  async approve(id: string, decision: ChatToolDecision): Promise<void> {
    await this.api.post(backendUrl(`/chat/${id}/approve`), {
      approved: decision.approved,
      auto_approve_rest: decision.autoApproveRest,
      arguments: decision.arguments ?? null,
    });
  }

  /**
   * Coverage and build progress of the retrieval index.
   *
   * @returns Status.
   */
  ragStatus(): Promise<RagIndexStatus> {
    return this.api.get<RagIndexStatus>(backendUrl('/chat/rag/status'), { silent: true });
  }

  /**
   * Index the summarized files missing from the retrieval index (in the background).
   *
   * @returns Status right after the start.
   */
  buildRagIndex(): Promise<RagIndexStatus> {
    return this.api.post<RagIndexStatus>(backendUrl('/chat/rag/index'));
  }

  /**
   * Search tasks, mail, post-its, people or projects to attach.
   *
   * @param kind - Item kind.
   * @param query - Text to look for (empty: recent or all items).
   * @returns Items.
   */
  searchContext(kind: ContextKind, query: string): Promise<ContextItem[]> {
    return this.api.get<ContextItem[]>(backendUrl('/chat/context/search'), {
      params: { kind, query },
      silent: true,
    });
  }

  /**
   * Assistant tools and whether the settings enable them.
   *
   * @returns Tools.
   */
  tools(): Promise<AssistantTool[]> {
    return this.api.get<AssistantTool[]>(backendUrl('/chat/tools'));
  }
}
