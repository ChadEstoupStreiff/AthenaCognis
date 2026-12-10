import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  model,
  output,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { ChatRouting, ThinkingEffort } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { PopoverModule } from 'primeng/popover';
import { SelectModule } from 'primeng/select';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { TooltipModule } from 'primeng/tooltip';
import { SettingsStore } from '../../core/settings/settings.store';
import { chatRoutingLabel, RoutingFieldsComponent } from './routing-fields.component';

/** Thinking effort choices, in order. */
export const EFFORT_OPTIONS: readonly { readonly value: ThinkingEffort; readonly label: string }[] =
  [
    { value: 'default', label: 'Model default' },
    { value: 'off', label: 'Off (least thinking)' },
    { value: 'low', label: 'Low' },
    { value: 'medium', label: 'Medium' },
    { value: 'high', label: 'High' },
    { value: 'max', label: 'Max' },
  ];

/**
 * Label of a thinking effort.
 *
 * @param effort - Effort.
 * @returns Label, empty when unknown.
 */
export function effortLabelOf(effort: ThinkingEffort): string {
  return EFFORT_OPTIONS.find((option) => option.value === effort)?.label ?? '';
}

/** Composer chip: provider and model of the conversation (default = Assistant routing settings). */
@Component({
  selector: 'ac-chat-model-picker',
  imports: [
    FormsModule,
    ButtonModule,
    PopoverModule,
    RoutingFieldsComponent,
    SelectModule,
    ToggleSwitchModule,
    TooltipModule,
  ],
  template: `
    <button
      type="button"
      class="toggle"
      [class.on]="routing() !== null || planMode() || effort() !== 'default'"
      pTooltip="Provider, model, thinking effort and plan mode"
      [attr.aria-label]="'AI: ' + label() + summary()"
      (click)="panel.toggle($event)"
    >
      <i class="pi pi-microchip-ai" aria-hidden="true"></i>
      <span class="caption">{{ label() }}</span>
      @if (effort() !== 'default') {
        <span class="badge" aria-hidden="true"
          ><i class="pi pi-lightbulb"></i><span class="caption">{{ effortLabel() }}</span></span
        >
      }
      @if (planMode()) {
        <span class="badge" aria-hidden="true"
          ><i class="pi pi-list-check"></i><span class="caption">Plan</span></span
        >
      }
    </button>
    <p-popover #panel appendTo="body">
      <div class="model-panel">
        <ac-routing-fields [routing]="routing()" (changed)="changed.emit($event)" />
        <p-button
          label="Use default"
          icon="pi pi-replay"
          size="small"
          [text]="true"
          [disabled]="routing() === null"
          pTooltip="Follow Settings → Assistant → AI routing"
          (onClick)="changed.emit(null); panel.hide()"
        />
        <label>
          <span>Thinking effort</span>
          <p-select
            [options]="effortOptions"
            optionLabel="label"
            optionValue="value"
            [ngModel]="effort()"
            (ngModelChange)="effort.set($event)"
            appendTo="body"
            ariaLabel="Thinking effort"
          />
          <small class="ac-muted"
            >How hard the model thinks before answering. Models that cannot change it use their
            default.</small
          >
        </label>
        <div class="switch-row">
          <span class="switch-label">
            <strong>Plan mode</strong>
            <small class="ac-muted">The assistant proposes a plan for you to review first.</small>
          </span>
          <p-toggleswitch
            [ngModel]="planMode()"
            (ngModelChange)="planMode.set($event)"
            ariaLabel="Plan mode"
          />
        </div>
      </div>
    </p-popover>
  `,
  styleUrl: './tools-menu.component.scss',
  styles: `
    .model-panel {
      display: flex;
      flex-direction: column;
      gap: 10px;
      min-width: 260px;
    }
    label {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .switch-row {
      display: flex;
      gap: 12px;
      align-items: center;
      justify-content: space-between;
    }
    .switch-label {
      display: flex;
      flex-direction: column;
      gap: 2px;
      max-width: 220px;
    }
    .badge {
      display: inline-flex;
      gap: 3px;
      align-items: center;
      padding-left: 6px;
      border-left: 1px solid currentColor;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ChatModelPickerComponent {
  private readonly settings = inject(SettingsStore);

  /** Routing of the conversation, `null` while it follows the settings. */
  readonly routing = input<ChatRouting | null>(null);
  /** New routing picked, `null` to follow the settings again. */
  readonly changed = output<ChatRouting | null>();
  /** Plan mode of the next messages (two-way). */
  readonly planMode = model(false);
  /** Thinking effort of the next messages (two-way). */
  readonly effort = model<ThinkingEffort>('default');
  protected readonly effortOptions = [...EFFORT_OPTIONS];
  protected readonly effortLabel = computed(() => effortLabelOf(this.effort()));
  /** Effort and plan mode for the accessible name. */
  protected readonly summary = computed(() => {
    const effort = this.effort() === 'default' ? '' : `, thinking ${this.effortLabel()}`;
    return effort + (this.planMode() ? ', plan mode' : '');
  });
  protected readonly label = computed(() =>
    chatRoutingLabel(this.routing(), this.settings.values()),
  );
}
