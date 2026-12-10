import type { ChatPreset } from '@domain/contracts';
import { effortLabelOf } from './chat-model-picker.component';
import { chatRoutingLabel } from './routing-fields.component';

/** One AI setting a preset applies, shown as an icon with its description. */
export interface PresetOverride {
  readonly icon: string;
  readonly label: string;
}

/**
 * Describe the AI settings a preset applies when used.
 *
 * @param preset - Preset.
 * @param values - Settings (provider names, default routing).
 * @returns One entry per override, in order: model, effort, plan mode.
 */
export function presetOverrides(
  preset: ChatPreset,
  values: Readonly<Record<string, unknown>>,
): readonly PresetOverride[] {
  const overrides: PresetOverride[] = [];
  if (preset.routing !== null) {
    overrides.push({ icon: 'pi pi-microchip-ai', label: chatRoutingLabel(preset.routing, values) });
  }
  if (preset.effort !== null) {
    overrides.push({ icon: 'pi pi-lightbulb', label: `Thinking: ${effortLabelOf(preset.effort)}` });
  }
  if (preset.plan !== null) {
    overrides.push({ icon: 'pi pi-list-check', label: `Plan mode ${preset.plan ? 'on' : 'off'}` });
  }
  return overrides;
}
