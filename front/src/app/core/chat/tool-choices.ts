import { computed, inject, Injectable, resource, signal } from '@angular/core';
import type { AssistantTool, SettingValue, ToolApproval } from '@domain/contracts';
import { SettingsStore } from '../settings/settings.store';
import { ChatApi } from './chat.api';

/** Settings behind the composer Tools popup. */
export const TOOL_SETTING = {
  ragOn: 'chat_rag_enabled_default',
  disabled: 'chat_tools_disabled',
  approval: 'chat_tools_approval',
  ragAllowed: 'chat_rag_enabled',
  toolsAllowed: 'chat_tools_enabled',
  writeAllowed: 'chat_tools_allow_write',
} as const;

/** Approval choices, as shown in the composer and in Settings. */
export const APPROVAL_OPTIONS: readonly { label: string; value: ToolApproval }[] = [
  { label: 'Auto', value: 'auto' },
  { label: 'Ask first', value: 'ask' },
];

/** What a message sends about retrieval and tools. */
export interface ToolRequest {
  readonly rag_enabled: boolean;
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

/**
 * Approval of one tool from the per-tool setting.
 *
 * @param value - Stored setting (`{tool: "auto" | "ask"}`).
 * @param name - Tool name.
 * @returns Mode, `ask` unless the tool is set to `auto`.
 */
export function approvalOf(value: SettingValue | undefined, name: string): ToolApproval {
  return approvalMap(value)[name] === 'auto' ? 'auto' : 'ask';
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
  /** Retrieval allowed by Settings. */
  readonly ragAllowed = computed(() => this.value(TOOL_SETTING.ragAllowed) !== false);
  /** Tools allowed by Settings. */
  readonly toolsAllowed = computed(() => this.value(TOOL_SETTING.toolsAllowed) !== false);
  /** Retrieval on (set in Settings → Assistant). */
  readonly ragOn = computed(() => this.ragAllowed() && this.value(TOOL_SETTING.ragOn) === true);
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
  /** Offered tools of the Search section. */
  readonly searchTools = computed(() => this.offered().filter((tool) => tool.group === 'search'));
  /** Offered tools of the Edit actions section. */
  readonly editTools = computed(() => this.offered().filter((tool) => tool.group === 'edit'));
  /** Ticked tool names. */
  readonly picked = computed(() => pickedTools(this.offered(), this.disabled()));
  /** Ticked tools set to ask first. */
  readonly asked = computed(() => this.picked().filter((name) => this.approval(name) === 'ask'));

  /**
   * Fields a message sends.
   *
   * @returns Retrieval, picked tools and approval mode.
   */
  request(): ToolRequest {
    return { rag_enabled: this.ragOn(), tools: this.picked(), ask: this.asked() };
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
   * Tick or untick one tool.
   *
   * @param name - Tool name.
   * @param on - Ticked.
   */
  setTool(name: string, on: boolean): void {
    this.toggle([name], on);
  }

  /**
   * Tick or untick a group of tools.
   *
   * @param tools - Tools of the group.
   * @param on - Ticked.
   */
  setGroup(tools: readonly AssistantTool[], on: boolean): void {
    this.toggle(
      tools.map((tool) => tool.name),
      on,
    );
  }

  /**
   * Choose the approval of one tool.
   *
   * @param name - Tool name.
   * @param mode - Mode.
   */
  setApproval(name: string, mode: ToolApproval): void {
    const modes = approvalMap(this.value(TOOL_SETTING.approval));
    this.write(TOOL_SETTING.approval, { ...modes, [name]: mode });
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
