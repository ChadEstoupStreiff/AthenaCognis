import { routingLabel, routingOf } from './chat-routing';

describe('chat routing', () => {
  const base = { id: 's', title: 't', description: null, date: 'd' };

  it('reads a complete routing only', () => {
    expect(routingOf({ ...base, ai_type: 'llama', model: 'm' })).toEqual({
      provider: 'llama',
      model: 'm',
    });
    expect(routingOf({ ...base, ai_type: 'llama', model: null })).toBeNull();
    expect(routingOf(base)).toBeNull();
    expect(routingOf(null)).toBeNull();
  });

  it('labels with the provider name when known', () => {
    const providers = [{ value: 'llama', label: 'Ollama' }];
    expect(routingLabel({ provider: 'llama', model: 'm' }, providers)).toBe('Ollama · m');
    expect(routingLabel({ provider: 'x', model: 'm' }, providers)).toBe('x · m');
  });
});
