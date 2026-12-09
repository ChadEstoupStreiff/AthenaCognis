import type { ChatRouting, ChatSession } from '@domain/contracts';
import type { ProviderOption } from '../settings/ai-routing';

/**
 * Provider and model chosen for a session.
 *
 * @param session - Session, if any.
 * @returns Routing, `null` when the session follows the settings.
 */
export function routingOf(session: ChatSession | null): ChatRouting | null {
  const provider = session?.ai_type ?? '';
  const model = session?.model ?? '';
  return provider !== '' && model !== '' ? { provider, model } : null;
}

/**
 * Short label of a routing (`Ollama · llama3.2`).
 *
 * @param routing - Routing.
 * @param providers - Known providers (for their labels).
 * @returns Label; the raw provider value when unknown.
 */
export function routingLabel(routing: ChatRouting, providers: readonly ProviderOption[]): string {
  const label = providers.find((option) => option.value === routing.provider)?.label;
  return `${label ?? routing.provider} · ${routing.model}`;
}
