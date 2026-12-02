import {
  ADAPT_LANGUAGE,
  AI_TASKS,
  type AiTask,
  modelCount,
  keySettingOf,
  modelsFor,
  parseLanguage,
  parseRemoteCatalog,
  parseTokenLimit,
  providersFor,
  storedLanguage,
  supportsLanguage,
  supportsTokenLimit,
} from './ai-routing';

const task = (key: string): AiTask => AI_TASKS.find((item) => item.key === key)!;

describe('AI routing', () => {
  it('gives every task its own PrimeIcons icon', () => {
    const icons = AI_TASKS.map((item) => item.icon);
    expect(icons.every((icon) => /^pi pi-[a-z-]+$/.test(icon))).toBe(true);
    expect(new Set(icons).size).toBe(icons.length);
  });

  it('caps request size of text and vision tasks only', () => {
    expect(supportsTokenLimit(task('chat'))).toBe(true);
    expect(supportsTokenLimit(task('blip'))).toBe(true);
    expect(supportsTokenLimit(task('transcription'))).toBe(false);
  });

  it('reads token caps, empty or invalid = no cap', () => {
    expect([null, undefined, '', ' ', 0, -3, 'abc', true].map(parseTokenLimit)).toEqual(
      Array(8).fill(null),
    );
    expect([8000, '16000', 1500.7].map(parseTokenLimit)).toEqual([8000, 16000, 1500]);
  });

  it('sets an answer language on text tasks only', () => {
    expect(supportsLanguage(task('mail'))).toBe(true);
    expect(supportsLanguage(task('ocr'))).toBe(false);
    expect(supportsLanguage(task('transcription'))).toBe(false);
  });

  it('reads stored languages, empty or invalid = adapt to content', () => {
    expect([undefined, null, '', '  ', 3].map(parseLanguage)).toEqual(
      Array(5).fill(ADAPT_LANGUAGE),
    );
    expect(parseLanguage(' Brazilian\n Portuguese ')).toBe('Brazilian Portuguese');
  });

  it('stores picked languages, adapt to content as empty', () => {
    expect(storedLanguage(ADAPT_LANGUAGE)).toBe('');
    expect(storedLanguage('  ')).toBe('');
    expect(storedLanguage(null)).toBe('');
    expect(storedLanguage(' Klingon ')).toBe('Klingon');
    expect(storedLanguage('x'.repeat(60))).toBe('x'.repeat(40));
  });

  it('routes section trees through summaries until set', () => {
    expect(task('tree').fallbackKey).toBe('summarization');
    expect(task('tree').kind).toBe('text');
  });

  it('offers local engines for vision tasks', () => {
    const allKeys = new Set(['anthropic_api_key', 'deepseek_api_key', 'groq_api_key']);
    const values = (key: string): string[] =>
      providersFor(task(key), allKeys).map((provider) => provider.value);
    expect(providersFor(task('ocr'), new Set())[0]).toEqual({
      value: 'paddle',
      label: 'Local PaddleOCR',
    });
    expect(values('chat')).toContain('Claude');
    expect(values('chat')).toContain('DeepSeek');
    expect(values('blip')).not.toContain('DeepSeek');
    expect(values('chat')).toContain('Groq');
    expect(values('ocr')).not.toContain('Groq');
  });

  it('hides cloud providers without an API key', () => {
    const values = (key: string, keys: string[]): string[] =>
      providersFor(task(key), new Set(keys)).map((provider) => provider.value);
    expect(values('chat', [])).toEqual(['llama']);
    expect(values('ocr', [])).toEqual(['paddle', 'llama']);
    expect(values('transcription', [])).toEqual(['local', 'qwen_asr']);
    expect(values('chat', ['mistral_api_key'])).toEqual(['llama', 'Mistral']);
    expect(values('transcription', ['groq_api_key'])).toEqual(['local', 'qwen_asr', 'groq']);
    expect(keySettingOf('ChatGPT')).toBe('openai_api_key');
    expect(keySettingOf('openai')).toBe('openai_api_key');
    expect(keySettingOf('llama')).toBeUndefined();
  });

  it('lists models per provider', () => {
    expect(modelsFor(task('chat'), 'llama', ['llama3.2:1b'])).toEqual(['llama3.2:1b']);
    expect(modelsFor(task('blip'), 'llama', ['llama3.2:1b', 'llava:7b'])).toEqual(['llava:7b']);
    expect(modelsFor(task('ocr'), 'paddle', [])).toEqual([]);
    expect(modelsFor(task('transcription'), 'local', [])).toContain('large-v3');
    expect(modelsFor(task('transcription'), 'qwen_asr', [])).toEqual([
      'Qwen/Qwen3-ASR-0.6B',
      'Qwen/Qwen3-ASR-1.7B',
    ]);
  });

  it('lists cloud models from live lists only, no built-in prelist', () => {
    const remote = parseRemoteCatalog({
      Claude: { text: ['claude-new'], vision: ['claude-new'], transcription: [], error: null },
      Mistral: { text: [], vision: [], transcription: [], error: 'Key rejected' },
      groq: { text: [], vision: [], transcription: ['whisper-x'], error: null },
    });
    expect(modelsFor(task('chat'), 'Claude', [], remote)).toEqual(['claude-new']);
    expect(modelsFor(task('chat'), 'Mistral', [], remote)).toEqual([]);
    expect(modelsFor(task('chat'), 'ChatGPT', [], remote)).toEqual([]);
    expect(modelsFor(task('chat'), 'Gemini', [])).toEqual([]);
    expect(modelsFor(task('transcription'), 'groq', [], remote)).toEqual(['whisper-x']);
    expect(modelsFor(task('transcription'), 'openai', [])).toEqual([]);
    expect(modelsFor(task('chat'), 'llama', ['llama3.2:1b'], remote)).toEqual(['llama3.2:1b']);
  });

  it('validates the live catalog and counts distinct models', () => {
    const remote = parseRemoteCatalog({
      Claude: { text: ['a', 1], vision: ['a', 'b'], error: 5 },
      broken: 'nope',
    });
    expect(Object.keys(remote)).toEqual(['Claude']);
    expect(remote['Claude']).toEqual({
      text: ['a'],
      vision: ['a', 'b'],
      transcription: [],
      error: null,
    });
    expect(modelCount(remote['Claude']!)).toBe(2);
    expect(parseRemoteCatalog(null)).toEqual({});
  });
});
