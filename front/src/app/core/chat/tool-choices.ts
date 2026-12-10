import { computed, inject, Injectable, resource, signal } from '@angular/core';
import type { AssistantTool, SettingValue, ToolApproval } from '@domain/contracts';
import { SettingsStore } from '../settings/settings.store';
import { ChatApi } from './chat.api';

/** Settings behind the composer Tools popup. */
export const TOOL_SETTING = {
  disabled: 'chat_tools_disabled',
  approval: 'chat_tools_approval',
  toolsAllowed: 'chat_tools_enabled',
  writeAllowed: 'chat_tools_allow_write',
} as const;

/** State of a tool in the tool picker: off, offered with approval, or offered freely. */
export type ToolMode = 'off' | 'ask' | 'auto';

/** Mode labels, in click order. */
export const TOOL_MODES: readonly { label: string; value: ToolMode }[] = [
  { label: 'Disabled', value: 'off' },
  { label: 'Ask first', value: 'ask' },
  { label: 'Auto', value: 'auto' },
];

/**
 * Mode after one click on a tool card (Disabled → Ask first → Auto → Disabled).
 *
 * @param mode - Current mode.
 * @returns Next mode.
 */
export function nextMode(mode: ToolMode): ToolMode {
  const index = TOOL_MODES.findIndex((option) => option.value === mode);
  return TOOL_MODES[(index + 1) % TOOL_MODES.length]?.value ?? 'off';
}

/**
 * Label of a mode.
 *
 * @param mode - Mode.
 * @returns Readable label.
 */
export function modeLabel(mode: ToolMode): string {
  return TOOL_MODES.find((option) => option.value === mode)?.label ?? mode;
}

/** What a message sends about tools. */
export interface ToolRequest {
  readonly tools: readonly string[];
  readonly ask: readonly string[];
}

/**
 * Whether a tool is offered with the given switches.
 *
 * @param tool - Tool.
 * @param toolsOn - Tools master switch.
 * @param writeOn - Write tools allowed.
 * @returns `true` when the model can call it.
 */
export function toolOffered(tool: AssistantTool, toolsOn: boolean, writeOn: boolean): boolean {
  return toolsOn && (!tool.writes || writeOn);
}

/**
 * Names of the offered tools the user kept ticked.
 *
 * @param offered - Offered tools.
 * @param disabled - Unticked names.
 * @returns Picked names.
 */
export function pickedTools(
  offered: readonly AssistantTool[],
  disabled: ReadonlySet<string>,
): string[] {
  return offered.filter((tool) => !disabled.has(tool.name)).map((tool) => tool.name);
}

/**
 * Per-tool approval setting as a map.
 *
 * @param value - Stored setting.
 * @returns Mode per tool name (empty when not a map).
 */
function approvalMap(value: SettingValue | undefined): Readonly<Record<string, unknown>> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Readonly<Record<string, unknown>>)
    : {};
}

/** Harmless tools (conversation-only, temporary files) that run without asking until the user sets them otherwise. */
const AUTO_BY_DEFAULT: ReadonlySet<string> = new Set([
  'get_chat_context',
  'read_item',
  'edit_chat_context',
  'create_temp_file',
]);

/**
 * Approval of one tool from the per-tool setting.
 *
 * @param value - Stored setting (`{tool: "auto" | "ask"}`).
 * @param name - Tool name.
 * @returns Stored mode; unset tools ask first, except the harmless ones.
 */
export function approvalOf(value: SettingValue | undefined, name: string): ToolApproval {
  const stored = approvalMap(value)[name];
  if (stored === 'auto' || stored === 'ask') {
    return stored;
  }
  return AUTO_BY_DEFAULT.has(name) ? 'auto' : 'ask';
}

/** Retrieval, per-tool and approval choices of the composer, saved as settings. */
@Injectable({ providedIn: 'root' })
export class ToolChoices {
  private readonly settings = inject(SettingsStore);
  private readonly chat = inject(ChatApi);
  /** Values written but maybe not reloaded yet (keeps the popup responsive). */
  private readonly written = signal<Readonly<Record<string, SettingValue>>>({});

  /** Every assistant tool. */
  readonly catalog = resource({ loader: () => this.chat.tools() });
  /** Tools allowed by Settings. */
  readonly toolsAllowed = computed(() => this.value(TOOL_SETTING.toolsAllowed) !== false);
  /** Unticked tool names. */
  readonly disabled = computed<ReadonlySet<string>>(() => {
    const value = this.value(TOOL_SETTING.disabled);
    return new Set(Array.isArray(value) ? value.filter((item) => typeof item === 'string') : []);
  });
  /** Tools the settings offer. */
  readonly offered = computed(() => {
    const writeOn = this.value(TOOL_SETTING.writeAllowed) !== false;
    return (this.catalog.value() ?? []).filter((tool) =>
      toolOffered(tool, this.toolsAllowed(), writeOn),
    );
  });
  /** Ticked tool names. */
  readonly picked = computed(() => pickedTools(this.offered(), this.disabled()));
  /** Ticked tools set to ask first. */
  readonly asked = computed(() => this.picked().filter((name) => this.approval(name) === 'ask'));

  /**
   * Fields a message sends.
   *
   * @returns Picked tools and approval mode.
   */
  request(): ToolRequest {
    return { tools: this.picked(), ask: this.asked() };
  }

  /**
   * Approval of one tool.
   *
   * @param name - Tool name.
   * @returns Mode.
   */
  approval(name: string): ToolApproval {
    return approvalOf(this.value(TOOL_SETTING.approval), name);
  }

  /**
   * Mode of one tool (disabled, ask first or auto).
   *
   * @param name - Tool name.
   * @returns Mode.
   */
  mode(name: string): ToolMode {
    return this.disabled().has(name) ? 'off' : this.approval(name);
  }

  /**
   * Move one tool to its next mode.
   *
   * @param name - Tool name.
   */
  cycleTool(name: string): void {
    this.setMode([name], nextMode(this.mode(name)));
  }

  /**
   * Put every tool of a group in one mode.
   *
   * @param tools - Tools of the group.
   * @param mode - Mode.
   */
  setGroupMode(tools: readonly AssistantTool[], mode: ToolMode): void {
    this.setMode(
      tools.map((tool) => tool.name),
      mode,
    );
  }

  /**
   * Put tools in one mode: untick them, or tick them with that approval.
   *
   * @param names - Tool names.
   * @param mode - Mode.
   */
  private setMode(names: readonly string[], mode: ToolMode): void {
    this.toggle(names, mode !== 'off');
    if (mode === 'off') {
      return;
    }
    const modes = { ...approvalMap(this.value(TOOL_SETTING.approval)) };
    for (const name of names) {
      modes[name] = mode;
    }
    this.write(TOOL_SETTING.approval, modes);
  }

  /**
   * Tick or untick tools by name.
   *
   * @param names - Tool names.
   * @param on - Ticked.
   */
  private toggle(names: readonly string[], on: boolean): void {
    const disabled = new Set(this.disabled());
    for (const name of names) {
      if (on) {
        disabled.delete(name);
      } else {
        disabled.add(name);
      }
    }
    this.write(TOOL_SETTING.disabled, [...disabled].sort());
  }

  /**
   * Current value, preferring a value just written.
   *
   * @param key - Setting key.
   * @returns Value.
   */
  private value(key: string): SettingValue | undefined {
    return this.written()[key] ?? this.settings.values()[key];
  }

  /**
   * Save a setting and show it at once.
   *
   * @param key - Setting key.
   * @param value - Value.
   */
  private write(key: string, value: SettingValue): void {
    this.written.update((written) => ({ ...written, [key]: value }));
    void this.settings.set(key, value);
  }
}
