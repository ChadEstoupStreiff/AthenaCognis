import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  model,
  signal,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { ChatPreset, ChatRouting, ThinkingEffort } from '@domain/contracts';
import { parsePresets, serializePresets } from '@domain/mappers';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { SelectModule } from 'primeng/select';
import { TextareaModule } from 'primeng/textarea';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { TooltipModule } from 'primeng/tooltip';
import { NotifyService } from '../../core/notify/notify.service';
import { SettingsStore } from '../../core/settings/settings.store';
import { EFFORT_OPTIONS } from './chat-model-picker.component';
import { presetOverrides } from './preset-overrides';
import { defaultChatRouting, RoutingFieldsComponent } from './routing-fields.component';

/** Effort set when the override is ticked. */
const DEFAULT_PRESET_EFFORT: ThinkingEffort = 'high';
const NEW_PRESET: ChatPreset = {
  title: 'New preset',
  message: '',
  routing: null,
  effort: null,
  plan: null,
};
const COPY_SUFFIX = ' (copy)';

/** Manage chat message presets (setting `chat_presets`): text plus the AI settings each one applies. */
@Component({
  selector: 'ac-presets-dialog',
  imports: [
    FormsModule,
    ButtonModule,
    CheckboxModule,
    DialogModule,
    InputTextModule,
    RoutingFieldsComponent,
    SelectModule,
    TextareaModule,
    ToggleSwitchModule,
    TooltipModule,
  ],
  template: `
    <p-dialog
      header="Message presets"
      [modal]="true"
      [(visible)]="visible"
      [style]="{ width: 'min(1000px, 98vw)' }"
      [contentStyle]="{ overflow: 'hidden' }"
    >
      <div class="layout">
        <nav class="list" aria-label="Presets">
          @for (preset of presets(); track $index; let index = $index) {
            <button
              type="button"
              class="item"
              [class.active]="index === selected()"
              [class.invalid]="!isValid(preset)"
              (click)="selected.set(index)"
            >
              <span class="title">{{ preset.title || 'Untitled' }}</span>
              @for (badge of badgesOf(preset); track badge.icon) {
                <i [class]="badge.icon" [pTooltip]="badge.label" aria-hidden="true"></i>
              }
            </button>
          } @empty {
            <p class="ac-muted empty">No presets yet.</p>
          }
          <p-button
            label="Add preset"
            icon="pi pi-plus"
            size="small"
            [text]="true"
            (onClick)="add()"
          />
        </nav>

        @if (current(); as preset) {
          <section class="editor" aria-label="Edit preset">
            <div class="actions">
              <p-button
                icon="pi pi-arrow-up"
                [text]="true"
                size="small"
                severity="secondary"
                ariaLabel="Move up"
                pTooltip="Move up"
                [disabled]="selected() === 0"
                (onClick)="move(-1)"
              />
              <p-button
                icon="pi pi-arrow-down"
                [text]="true"
                size="small"
                severity="secondary"
                ariaLabel="Move down"
                pTooltip="Move down"
                [disabled]="selected() === presets().length - 1"
                (onClick)="move(1)"
              />
              <p-button
                icon="pi pi-copy"
                [text]="true"
                size="small"
                severity="secondary"
                ariaLabel="Duplicate"
                pTooltip="Duplicate"
                (onClick)="duplicate()"
              />
              <p-button
                icon="pi pi-trash"
                [text]="true"
                size="small"
                severity="danger"
                ariaLabel="Delete preset"
                pTooltip="Delete"
                (onClick)="remove()"
              />
            </div>

            <label class="field">
              <span>Title</span>
              <input
                pInputText
                [ngModel]="preset.title"
                (ngModelChange)="update({ title: $event })"
                placeholder="📧 Meeting follow-up"
              />
            </label>
            <label class="field grow">
              <span>Message</span>
              <textarea
                pTextarea
                class="message"
                [ngModel]="preset.message"
                (ngModelChange)="update({ message: $event })"
                placeholder="Text put in the composer when the preset is used"
              ></textarea>
            </label>

            <fieldset class="overrides">
              <legend>AI settings when used</legend>
              <p class="ac-muted hint">
                Ticked settings replace the conversation's when the preset is picked; the others
                stay as they are.
              </p>

              <div class="override">
                <p-checkbox
                  [binary]="true"
                  inputId="preset-routing"
                  [ngModel]="preset.routing !== null"
                  (ngModelChange)="toggleRouting($event)"
                />
                <label for="preset-routing"><strong>Provider and model</strong></label>
                @if (preset.routing; as routing) {
                  <div class="value routing">
                    <ac-routing-fields
                      [routing]="routing"
                      (changed)="update({ routing: $event })"
                    />
                  </div>
                }
              </div>

              <div class="override">
                <p-checkbox
                  [binary]="true"
                  inputId="preset-effort"
                  [ngModel]="preset.effort !== null"
                  (ngModelChange)="update({ effort: $event ? defaultEffort : null })"
                />
                <label for="preset-effort"><strong>Thinking effort</strong></label>
                @if (preset.effort !== null) {
                  <div class="value">
                    <p-select
                      [options]="effortOptions"
                      optionLabel="label"
                      optionValue="value"
                      [ngModel]="preset.effort"
                      (ngModelChange)="update({ effort: $event })"
                      appendTo="body"
                      ariaLabel="Thinking effort"
                    />
                  </div>
                }
              </div>

              <div class="override">
                <p-checkbox
                  [binary]="true"
                  inputId="preset-plan"
                  [ngModel]="preset.plan !== null"
                  (ngModelChange)="update({ plan: $event ? true : null })"
                />
                <label for="preset-plan"><strong>Plan mode</strong></label>
                @if (preset.plan !== null) {
                  <div class="value switch">
                    <p-toggleswitch
                      [ngModel]="preset.plan"
                      (ngModelChange)="update({ plan: $event })"
                      ariaLabel="Plan mode"
                    />
                    <span class="ac-muted">{{ preset.plan ? 'On' : 'Off' }}</span>
                  </div>
                }
              </div>
            </fieldset>
          </section>
        } @else {
          <section class="editor placeholder ac-muted">Add a preset to edit it.</section>
        }
      </div>

      <ng-template #footer>
        @if (invalidCount() > 0) {
          <span class="ac-muted skipped"
            >{{ invalidCount() }} preset(s) without title or message will not be saved.</span
          >
        }
        <p-button
          label="Cancel"
          severity="secondary"
          [text]="true"
          (onClick)="visible.set(false)"
        />
        <p-button label="Save" icon="pi pi-check" [loading]="saving()" (onClick)="save()" />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .layout {
      display: grid;
      grid-template-columns: 240px 1fr;
      gap: 16px;
      height: min(70vh, 680px);
    }
    .list {
      display: flex;
      flex-direction: column;
      gap: 2px;
      overflow: auto;
      padding-right: 8px;
      border-right: 1px solid var(--ac-panel-border);
    }
    .item {
      display: flex;
      gap: 6px;
      align-items: center;
      width: 100%;
      padding: 8px 10px;
      border: none;
      border-radius: 6px;
      background: none;
      color: inherit;
      font: inherit;
      text-align: left;
      cursor: pointer;
    }
    .item:hover {
      background: var(--p-content-hover-background);
    }
    .item.active {
      background: var(--p-highlight-background);
      color: var(--p-highlight-color);
    }
    .item.invalid .title {
      font-style: italic;
      opacity: 0.7;
    }
    .item .title {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .item i {
      font-size: 0.8rem;
      opacity: 0.7;
    }
    .empty {
      padding: 8px 10px;
    }
    .editor {
      display: flex;
      flex-direction: column;
      gap: 12px;
      min-height: 0;
      overflow: auto;
      padding-right: 4px;
    }
    .placeholder {
      align-items: center;
      justify-content: center;
    }
    .actions {
      display: flex;
      justify-content: flex-end;
      gap: 2px;
      margin-bottom: -8px;
    }
    .field {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .field.grow {
      flex: 1;
      min-height: 160px;
    }
    .message {
      flex: 1;
      width: 100%;
      min-height: 140px;
      resize: none;
      font-family: inherit;
    }
    .overrides {
      display: flex;
      flex-direction: column;
      gap: 10px;
      margin: 0;
      padding: 10px 12px 12px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 8px;
    }
    legend {
      padding: 0 4px;
      font-weight: 600;
    }
    .hint {
      margin: 0;
      font-size: 0.85rem;
    }
    .override {
      display: grid;
      grid-template-columns: auto 1fr;
      gap: 6px 10px;
      align-items: center;
    }
    .value {
      grid-column: 2;
    }
    .value.routing {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
    }
    .value.switch {
      display: flex;
      gap: 8px;
      align-items: center;
    }
    .skipped {
      margin-right: auto;
      font-size: 0.85rem;
    }
    @media (max-width: 720px) {
      .layout {
        grid-template-columns: 1fr;
        grid-template-rows: auto 1fr;
      }
      .list {
        max-height: 160px;
        padding-right: 0;
        border-right: none;
        border-bottom: 1px solid var(--ac-panel-border);
      }
      .value.routing {
        grid-template-columns: 1fr;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PresetsDialogComponent {
  private readonly settings = inject(SettingsStore);
  private readonly notify = inject(NotifyService);

  /** Visibility (two-way). */
  readonly visible = model(false);

  protected readonly presets = signal<readonly ChatPreset[]>([]);
  protected readonly selected = signal(0);
  protected readonly saving = signal(false);
  protected readonly effortOptions = [...EFFORT_OPTIONS];
  protected readonly defaultEffort = DEFAULT_PRESET_EFFORT;
  protected readonly current = computed(() => this.presets()[this.selected()] ?? null);
  protected readonly invalidCount = computed(
    () => this.presets().filter((preset) => !this.isValid(preset)).length,
  );

  /** Load presets when opened. */
  constructor() {
    effect(() => {
      if (this.visible()) {
        untracked(() => {
          this.presets.set(parsePresets(this.settings.values()['chat_presets']));
          this.selected.set(0);
        });
      }
    });
  }

  /**
   * Whether a preset has a title and a message.
   *
   * @param preset - Preset.
   * @returns True when it will be saved.
   */
  protected isValid(preset: ChatPreset): boolean {
    return preset.title.trim() !== '' && preset.message.trim() !== '';
  }

  /**
   * Icons of the AI settings a preset applies.
   *
   * @param preset - Preset.
   * @returns Icon and label per override.
   */
  protected badgesOf(preset: ChatPreset): readonly { icon: string; label: string }[] {
    return presetOverrides(preset, this.settings.values());
  }

  /**
   * Edit the selected preset.
   *
   * @param patch - Changed fields.
   */
  protected update(patch: Partial<ChatPreset>): void {
    const index = this.selected();
    this.presets.update((list) =>
      list.map((preset, position) => (position === index ? { ...preset, ...patch } : preset)),
    );
  }

  /**
   * Turn the provider and model override on (starting from the settings) or off.
   *
   * @param enabled - Override wanted.
   */
  protected toggleRouting(enabled: boolean): void {
    const routing: ChatRouting | null = enabled ? defaultChatRouting(this.settings.values()) : null;
    this.update({ routing });
  }

  /** Add an empty preset and select it. */
  protected add(): void {
    this.presets.update((list) => [...list, NEW_PRESET]);
    this.selected.set(this.presets().length - 1);
  }

  /** Copy the selected preset after it and select the copy. */
  protected duplicate(): void {
    const index = this.selected();
    const source = this.presets()[index];
    if (source === undefined) {
      return;
    }
    const copy = { ...source, title: `${source.title}${COPY_SUFFIX}` };
    this.presets.update((list) => [...list.slice(0, index + 1), copy, ...list.slice(index + 1)]);
    this.selected.set(index + 1);
  }

  /**
   * Move the selected preset up or down (order of the composer menu).
   *
   * @param offset - -1 for up, 1 for down.
   */
  protected move(offset: number): void {
    const from = this.selected();
    const to = from + offset;
    const list = [...this.presets()];
    const preset = list[from];
    if (preset === undefined || to < 0 || to >= list.length) {
      return;
    }
    list.splice(from, 1);
    list.splice(to, 0, preset);
    this.presets.set(list);
    this.selected.set(to);
  }

  /** Remove the selected preset. */
  protected remove(): void {
    const index = this.selected();
    this.presets.update((list) => list.filter((_, position) => position !== index));
    this.selected.set(Math.max(0, Math.min(index, this.presets().length - 1)));
  }

  /** Save to settings. */
  protected async save(): Promise<void> {
    this.saving.set(true);
    try {
      const valid = this.presets().filter((preset) => this.isValid(preset));
      await this.settings.set('chat_presets', serializePresets(valid));
      this.notify.success('Presets saved.');
      this.visible.set(false);
    } finally {
      this.saving.set(false);
    }
  }
}
