import {
  formatAnswerStats,
  parseAttachments,
  parseChatFiles,
  parseToolCalls,
  parsePresets,
  serializePresets,
  stripUserDescription,
  toChatMessage,
} from './chat';

describe('chat mappers', () => {
  it('parses legacy and provenance file lists', () => {
    expect(parseChatFiles('["/a"]')).toEqual([{ path: '/a', source: 'manual' }]);
    expect(parseChatFiles('[{"path": "/b", "source": "retrieved"}]')).toEqual([
      { path: '/b', source: 'retrieved' },
    ]);
    expect(parseChatFiles(null)).toEqual([]);
    expect(parseChatFiles('[{"path": "/c", "source": "agent"}]')[0]?.source).toBe('agent');
    expect(parseChatFiles('not json')).toEqual([]);
  });

  it('strips the stored user description', () => {
    expect(stripUserDescription('User description: PhD\nline\n\nMessage: Hello')).toBe('Hello');
    expect(stripUserDescription('Hello')).toBe('Hello');
  });

  it('maps roles', () => {
    const base = { id: '1', session_id: 's', date: 'd', files: null, calendar: null, content: 'x' };
    expect(toChatMessage({ ...base, user: 'user' }).role).toBe('user');
    expect(toChatMessage({ ...base, user: 'llama - llama3.2:1b' })).toMatchObject({
      role: 'assistant',
      sender: 'llama - llama3.2:1b',
    });
    expect(toChatMessage({ ...base, user: 'system-error' }).role).toBe('error');
    expect(toChatMessage({ ...base, user: 'system-cancelled' }).role).toBe('cancelled');
  });

  it('parses stored tool calls and drops malformed ones', () => {
    const raw = JSON.stringify([
      { name: 'search_files', arguments: { query: 'x' }, ok: true, result: '[]' },
      { name: 'broken' },
    ]);
    expect(parseToolCalls(raw)).toEqual([
      { name: 'search_files', arguments: { query: 'x' }, ok: true, result: '[]' },
    ]);
    expect(parseToolCalls(null)).toEqual([]);
    expect(parseToolCalls('nope')).toEqual([]);
    const base = { id: '1', session_id: 's', date: 'd', files: null, calendar: null, content: 'x' };
    expect(toChatMessage({ ...base, user: 'a - b', tools: raw }).tools).toHaveLength(1);
    expect(toChatMessage({ ...base, user: 'a - b' }).tools).toEqual([]);
  });

  it('parses attachments and drops unknown kinds', () => {
    const raw = JSON.stringify([
      { kind: 'task', ref: 't1', title: 'Write' },
      { kind: 'note', ref: '/x.md' },
      { kind: 'mail', ref: 'm1' },
    ]);
    expect(parseAttachments(raw)).toEqual([
      { kind: 'task', ref: 't1', title: 'Write' },
      { kind: 'mail', ref: 'm1', title: 'm1' },
    ]);
    expect(parseAttachments(undefined)).toEqual([]);
  });

  it('reads legacy presets and round-trips overrides', () => {
    const none = { routing: null, effort: null, plan: null };
    expect(parsePresets([['A', 'a'], ['bad'], 3])).toEqual([{ title: 'A', message: 'a', ...none }]);
    const stored = [
      {
        title: 'B',
        message: 'b',
        routing: { provider: 'openai', model: 'gpt' },
        effort: 'high',
        plan: false,
      },
      { title: 'C', message: 'c' },
    ];
    const presets = parsePresets(stored);
    expect(presets[0]).toEqual({ ...stored[0] });
    expect(presets[1]).toEqual({ title: 'C', message: 'c', ...none });
    expect(serializePresets(presets)).toEqual(stored);
  });

  it('drops malformed preset overrides', () => {
    const [preset] = parsePresets([
      { title: 'D', message: 'd', routing: { provider: 'x' }, effort: 'huge', plan: 'yes' },
    ]);
    expect(preset).toEqual({ title: 'D', message: 'd', routing: null, effort: null, plan: null });
  });

  it('reads answer stats only when complete, and only for answers', () => {
    const base = { id: '1', session_id: 's', date: 'd', files: null, calendar: null, content: 'x' };
    const measured = { output_tokens: 100, generation_seconds: 4, total_seconds: 9.5 };
    expect(toChatMessage({ ...base, user: 'Claude - m', ...measured }).stats).toEqual({
      outputTokens: 100,
      generationSeconds: 4,
      totalSeconds: 9.5,
    });
    expect(toChatMessage({ ...base, user: 'Claude - m' }).stats).toBeNull();
    expect(toChatMessage({ ...base, user: 'user', ...measured }).stats).toBeNull();
  });

  it('reads token use of answers and stopped answers only when complete', () => {
    const base = { id: '1', session_id: 's', date: 'd', files: null, calendar: null, content: 'x' };
    const used = {
      input_tokens: 1000,
      thinking_tokens: 50,
      action_tokens: 20,
      text_tokens: 30,
      generated_tokens: 100,
    };
    const tokens = { input: 1000, thinking: 50, actions: 20, text: 30, output: 100 };
    expect(toChatMessage({ ...base, user: 'Claude - m', ...used }).tokens).toEqual(tokens);
    expect(toChatMessage({ ...base, user: 'system-cancelled', ...used }).tokens).toEqual(tokens);
    expect(
      toChatMessage({ ...base, user: 'Claude - m', ...used, text_tokens: null }).tokens,
    ).toBeNull();
    expect(toChatMessage({ ...base, user: 'user', ...used }).tokens).toBeNull();
  });

  it('formats speed and full time', () => {
    expect(formatAnswerStats({ outputTokens: 100, generationSeconds: 4, totalSeconds: 9.5 })).toBe(
      '25.0 tok/s · 9.5 s',
    );
    expect(formatAnswerStats({ outputTokens: 10, generationSeconds: 1, totalSeconds: 125 })).toBe(
      '10.0 tok/s · 2 min 05 s',
    );
    expect(formatAnswerStats({ outputTokens: 0, generationSeconds: 0, totalSeconds: 3 })).toBe(
      '3.0 s',
    );
  });
});
