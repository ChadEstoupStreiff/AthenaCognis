import type { CustomProvider } from './custom-providers';

/** How a task picks its model. */
export type TaskKind = 'text' | 'vision' | 'transcription';

/** One AI task configured by `<key>_type` / `<key>_model` settings. */
export interface AiTask {
  readonly key: string;
  readonly label: string;
  readonly hint: string;
  /** PrimeIcons class shown before the label. */
  readonly icon: string;
  readonly kind: TaskKind;
  /** Provider value meaning "run locally" (vision tasks). */
  readonly localKey?: string;
  readonly localLabel?: string;
  /** Task whose routing applies while this one is not set. */
  readonly fallbackKey?: string;
}

/** Suffix of the per-task request size cap (`<key>_max_tokens`, empty = no cap). */
export const TOKEN_LIMIT_SUFFIX = '_max_tokens';

/**
 * Whether a task's requests can be capped in tokens (transcription is billed per minute).
 *
 * @param task - Task.
 * @returns True for text and vision tasks.
 */
export function supportsTokenLimit(task: AiTask): boolean {
  return task.kind !== 'transcription';
}

/**
 * Read a stored token cap.
 *
 * @param value - Setting value.
 * @returns Positive whole cap, or `null` when disabled.
 */
export function parseTokenLimit(value: unknown): number | null {
  const limit = typeof value === 'string' && value.trim() !== '' ? Number(value) : value;
  return typeof limit === 'number' && Number.isFinite(limit) && limit >= 1
    ? Math.floor(limit)
    : null;
}

/** Suffix of the per-task answer language (`<key>_language`, empty = adapt to content). */
export const LANGUAGE_SUFFIX = '_language';

/** Language option meaning "answer in the language of the content" (stored as empty). */
export const ADAPT_LANGUAGE = 'Adapt to content';

/** Longest language name kept (same bound as the backend). */
const MAX_LANGUAGE_LENGTH = 40;

/** Languages offered in the picker; any other name can be typed. */
export const LANGUAGE_OPTIONS: readonly string[] = [
  ADAPT_LANGUAGE,
  'English',
  'French',
  'Spanish',
  'German',
  'Italian',
  'Portuguese',
  'Dutch',
  'Polish',
  'Russian',
  'Arabic',
  'Hindi',
  'Chinese',
  'Japanese',
  'Korean',
];

/**
 * Whether a task answers in a chosen language (OCR, captions and transcription stay verbatim).
 *
 * @param task - Task.
 * @returns True for text tasks.
 */
export function supportsLanguage(task: AiTask): boolean {
  return task.kind === 'text';
}

/**
 * Read a stored answer language.
 *
 * @param value - Setting value.
 * @returns Language name, or `ADAPT_LANGUAGE` when unset.
 */
export function parseLanguage(value: unknown): string {
  const language = typeof value === 'string' ? cleanLanguage(value) : '';
  return language === '' ? ADAPT_LANGUAGE : language;
}

/**
 * Value stored for a picked or typed language.
 *
 * @param picked - Picker value.
 * @returns Language name, empty for "adapt to content".
 */
export function storedLanguage(picked: unknown): string {
  const language = typeof picked === 'string' ? cleanLanguage(picked) : '';
  return language === ADAPT_LANGUAGE ? '' : language;
}

/**
 * Normalize a language name (single line, bounded length).
 *
 * @param value - Raw name.
 * @returns Cleaned name.
 */
function cleanLanguage(value: string): string {
  return value.replace(/\s+/g, ' ').trim().slice(0, MAX_LANGUAGE_LENGTH).trim();
}

/** Provider option. */
export interface ProviderOption {
  readonly value: string;
  readonly label: string;
}

/** Every AI task of the backend (setting key prefixes). */
export const AI_TASKS: readonly AiTask[] = [
  { key: 'chat', label: 'Assistant', hint: 'Conversations', icon: 'pi pi-comments', kind: 'text' },
  {
    key: 'refractor',
    label: 'Rewrite',
    hint: 'AI buttons under text areas',
    icon: 'pi pi-pencil',
    kind: 'text',
  },
  {
    key: 'link',
    label: 'Auto-link',
    hint: 'Relation suggestions between files',
    icon: 'pi pi-link',
    kind: 'text',
  },
  {
    key: 'research',
    label: 'Paper search',
    hint: 'AI search in Research → Discover related',
    icon: 'pi pi-book',
    kind: 'text',
  },
  {
    key: 'research_map',
    label: 'Semantic map',
    hint: 'Theme map of the papers in Research → Map → Semantic; uses Paper search until set',
    icon: 'pi pi-th-large',
    kind: 'text',
    fallbackKey: 'research',
  },
  {
    key: 'mail',
    label: 'Mail assistant',
    hint: 'Mail summaries, unread briefings and reply drafts',
    icon: 'pi pi-envelope',
    kind: 'text',
  },
  {
    key: 'mail_preview',
    label: 'Mail Preview',
    hint: 'AI title and 40-word summary of each mail; uses Mail assistant until set',
    icon: 'pi pi-eye',
    kind: 'text',
    fallbackKey: 'mail',
  },
  {
    key: 'mail_routing',
    label: 'Folder routing',
    hint: 'AI folder rules: which folder each new mail belongs to; uses Mail assistant until set',
    icon: 'pi pi-directions',
    kind: 'text',
    fallbackKey: 'mail',
  },
  {
    key: 'notification_digest',
    label: 'Morning digest',
    hint: 'Smart morning digest (Settings → Notifications); uses Assistant until set',
    icon: 'pi pi-sun',
    kind: 'text',
    fallbackKey: 'chat',
  },
  {
    key: 'summarization',
    label: 'Summaries',
    hint: 'Summary and keywords of every file',
    icon: 'pi pi-align-left',
    kind: 'text',
  },
  {
    key: 'meeting_notes',
    label: 'Meeting notes',
    hint: 'Summary, notes, per-speaker notes and to-dos of meetings; uses Summaries until set',
    icon: 'pi pi-users',
    kind: 'text',
    fallbackKey: 'summarization',
  },
  {
    key: 'activity',
    label: 'Activity generation',
    hint: 'Daily summaries and time entries of the Activity page; uses Summaries until set',
    icon: 'pi pi-bolt',
    kind: 'text',
    fallbackKey: 'summarization',
  },
  {
    key: 'tree',
    label: 'Section trees',
    hint: 'Section tree of documents (AI tab → Tree); uses Summaries until set',
    icon: 'pi pi-sitemap',
    kind: 'text',
    fallbackKey: 'summarization',
  },
  {
    key: 'blip',
    label: 'Image captions',
    hint: 'Describes images',
    icon: 'pi pi-image',
    kind: 'vision',
    localKey: 'local',
    localLabel: 'Local BLIP',
  },
  {
    key: 'ocr',
    label: 'Text in images',
    hint: 'OCR',
    icon: 'pi pi-file-edit',
    kind: 'vision',
    localKey: 'paddle',
    localLabel: 'Local PaddleOCR',
  },
  {
    key: 'transcription',
    label: 'Transcription',
    hint: 'Audio and video to text',
    icon: 'pi pi-microphone',
    kind: 'transcription',
  },
];

/** Text providers (values stored by the Streamlit front). */
export const TEXT_PROVIDERS: readonly ProviderOption[] = [
  { value: 'llama', label: 'Ollama (local)' },
  { value: 'Mistral', label: 'Mistral' },
  { value: 'ChatGPT', label: 'OpenAI' },
  { value: 'Gemini', label: 'Gemini' },
  { value: 'Claude', label: 'Claude' },
  { value: 'DeepSeek', label: 'DeepSeek' },
  { value: 'Groq', label: 'Groq' },
];

/** Text providers without image support in the vision tasks (captions, OCR). */
const TEXT_ONLY_PROVIDERS = new Set(['DeepSeek', 'Groq']);

/** Providers of the vision tasks. */
const VISION_PROVIDERS: readonly ProviderOption[] = TEXT_PROVIDERS.filter(
  (provider) => !TEXT_ONLY_PROVIDERS.has(provider.value),
);

/** Transcription providers. */
export const TRANSCRIPTION_PROVIDERS: readonly ProviderOption[] = [
  { value: 'local', label: 'Local (faster-whisper + speakers, as Meetings)' },
  { value: 'qwen_asr', label: 'Local (Qwen3-ASR)' },
  { value: 'openai', label: 'OpenAI Whisper' },
  { value: 'groq', label: 'Groq Whisper' },
];

/** Models of the local transcription engines (no live list to ask). */
const LOCAL_TRANSCRIPTION_MODELS: Readonly<Record<string, readonly string[]>> = {
  local: ['tiny', 'base', 'small', 'medium', 'large-v3-turbo', 'large-v3'],
  qwen_asr: ['Qwen/Qwen3-ASR-0.6B', 'Qwen/Qwen3-ASR-1.7B'],
};

const VISION_TAGS = ['llava', 'moondream', 'bakllava', 'minicpm', 'vision'];

/** Live models of one provider (`GET /ai/models`). */
export interface RemoteModels {
  readonly text: readonly string[];
  readonly vision: readonly string[];
  readonly transcription: readonly string[];
  /** Why the list is unknown (no key, key rejected…), null when loaded. */
  readonly error: string | null;
}

/** Live models per provider value (`<task>_type` setting). */
export type RemoteCatalog = Readonly<Record<string, RemoteModels>>;

/**
 * Strings of an unknown array.
 *
 * @param value - Value.
 * @returns Strings (empty when not an array).
 */
function stringsOf(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : [];
}

/**
 * Validate a `GET /ai/models` answer (malformed entries dropped).
 *
 * @param raw - Body.
 * @returns Catalog.
 */
export function parseRemoteCatalog(raw: unknown): RemoteCatalog {
  if (typeof raw !== 'object' || raw === null) {
    return {};
  }
  const entries = Object.entries(raw as Record<string, unknown>)
    .filter((entry): entry is [string, Record<string, unknown>] => {
      const value = entry[1];
      return typeof value === 'object' && value !== null;
    })
    .map(([provider, value]): [string, RemoteModels] => [
      provider,
      {
        text: stringsOf(value['text']),
        vision: stringsOf(value['vision']),
        transcription: stringsOf(value['transcription']),
        error: typeof value['error'] === 'string' ? value['error'] : null,
      },
    ]);
  return Object.fromEntries(entries);
}

/**
 * Number of distinct models of a provider.
 *
 * @param models - Live models.
 * @returns Count.
 */
export function modelCount(models: RemoteModels): number {
  return new Set([...models.text, ...models.vision, ...models.transcription]).size;
}

/**
 * Every provider of a task, configured or not.
 *
 * @param task - Task.
 * @param custom - User-defined providers (text tasks only).
 * @returns Providers.
 */
export function allProvidersFor(
  task: AiTask,
  custom: readonly CustomProvider[] = [],
): readonly ProviderOption[] {
  if (task.kind === 'transcription') {
    return TRANSCRIPTION_PROVIDERS;
  }
  if (task.kind === 'vision' && task.localKey !== undefined) {
    return [{ value: task.localKey, label: task.localLabel ?? 'Local' }, ...VISION_PROVIDERS];
  }
  if (task.kind !== 'text') {
    return TEXT_PROVIDERS;
  }
  return [...TEXT_PROVIDERS, ...custom.map(({ id, name }) => ({ value: id, label: name }))];
}

/**
 * Providers usable for a task: local and custom ones, cloud ones only with an API key.
 *
 * @param task - Task.
 * @param configuredKeys - API-key settings holding a key.
 * @param custom - User-defined providers (text tasks only).
 * @returns Providers.
 */
export function providersFor(
  task: AiTask,
  configuredKeys: ReadonlySet<string>,
  custom: readonly CustomProvider[] = [],
): readonly ProviderOption[] {
  return allProvidersFor(task, custom).filter((option) => {
    const setting = keySettingOf(option.value);
    return setting === undefined || configuredKeys.has(setting);
  });
}

/**
 * Models selectable for a task and provider.
 *
 * @param task - Task.
 * @param provider - Provider value.
 * @param installed - Installed Ollama models.
 * @param remote - Live lists of the cloud and custom providers.
 * @returns Model names (empty for local vision engines, or while a live list is not loaded).
 */
export function modelsFor(
  task: AiTask,
  provider: string,
  installed: readonly string[],
  remote: RemoteCatalog = {},
): readonly string[] {
  if (provider === 'llama' && task.kind !== 'transcription') {
    const vision = installed.filter((model) => VISION_TAGS.some((tag) => model.includes(tag)));
    return task.kind === 'vision' && vision.length > 0 ? vision : installed;
  }
  if (provider === task.localKey) {
    return [];
  }
  if (task.kind === 'transcription' && provider in LOCAL_TRANSCRIPTION_MODELS) {
    return LOCAL_TRANSCRIPTION_MODELS[provider] ?? [];
  }
  return liveModels(remote[provider], task.kind);
}

/**
 * Live models of a provider for a task kind.
 *
 * @param models - Live lists of the provider, if loaded.
 * @param kind - Task kind.
 * @returns Models (empty when not loaded or failed).
 */
function liveModels(models: RemoteModels | undefined, kind: TaskKind): readonly string[] {
  return models?.error === null ? models[kind] : [];
}

/** API-key settings, with the provider they unlock. */
export const API_KEYS: readonly {
  readonly key: string;
  readonly label: string;
  /** Where to create a key. */
  readonly url: string;
  /** Provider's description of its models. */
  readonly modelsUrl: string;
  /** Provider value whose live model list this key unlocks. */
  readonly provider: string;
}[] = [
  {
    key: 'mistral_api_key',
    label: 'Mistral',
    url: 'https://console.mistral.ai/api-keys',
    modelsUrl: 'https://docs.mistral.ai/getting-started/models/',
    provider: 'Mistral',
  },
  {
    key: 'openai_api_key',
    label: 'OpenAI',
    url: 'https://platform.openai.com/api-keys',
    modelsUrl: 'https://platform.openai.com/docs/models',
    provider: 'ChatGPT',
  },
  {
    key: 'gemini_api_key',
    label: 'Google Gemini',
    url: 'https://aistudio.google.com/apikey',
    modelsUrl: 'https://ai.google.dev/gemini-api/docs/models',
    provider: 'Gemini',
  },
  {
    key: 'groq_api_key',
    label: 'Groq',
    url: 'https://console.groq.com/keys',
    modelsUrl: 'https://console.groq.com/docs/models',
    provider: 'Groq',
  },
  {
    key: 'anthropic_api_key',
    label: 'Anthropic Claude',
    url: 'https://console.anthropic.com/settings/keys',
    modelsUrl: 'https://docs.anthropic.com/en/docs/about-claude/models/overview',
    provider: 'Claude',
  },
  {
    key: 'deepseek_api_key',
    label: 'DeepSeek',
    url: 'https://platform.deepseek.com/api_keys',
    modelsUrl: 'https://api-docs.deepseek.com/quick_start/pricing',
    provider: 'DeepSeek',
  },
];

/** Transcription provider values sharing a text provider's key. */
const TRANSCRIPTION_KEYS: Readonly<Record<string, string>> = {
  openai: 'openai_api_key',
  groq: 'groq_api_key',
};

/**
 * API-key setting a cloud provider needs.
 *
 * @param provider - Provider value.
 * @returns Key setting, `undefined` for local and custom providers.
 */
export function keySettingOf(provider: string): string | undefined {
  return API_KEYS.find((item) => item.provider === provider)?.key ?? TRANSCRIPTION_KEYS[provider];
}
