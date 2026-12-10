import type { ChatPreset } from '@domain/contracts';
import { presetOverrides } from './preset-overrides';

const BASE: ChatPreset = { title: 'T', message: 'm', routing: null, effort: null, plan: null };

describe('presetOverrides', () => {
  it('lists nothing for a text-only preset', () => {
    expect(presetOverrides(BASE, {})).toEqual([]);
  });

  it('lists model, effort and plan mode in order', () => {
    const preset: ChatPreset = {
      ...BASE,
      routing: { provider: 'ollama', model: 'qwen3' },
      effort: 'high',
      plan: false,
    };
    const overrides = presetOverrides(preset, {});
    expect(overrides.map((item) => item.icon)).toEqual([
      'pi pi-microchip-ai',
      'pi pi-lightbulb',
      'pi pi-list-check',
    ]);
    expect(overrides[0]?.label).toContain('qwen3');
    expect(overrides[1]?.label).toBe('Thinking: High');
    expect(overrides[2]?.label).toBe('Plan mode off');
  });
});
