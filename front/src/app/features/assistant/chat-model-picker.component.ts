import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  model,
  output,
  resource,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { ChatRouting, ThinkingEffort } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { PopoverModule } from 'primeng/popover';
import { SelectModule } from 'primeng/select';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { TooltipModule } from 'primeng/tooltip';
import { ApiClient, backendUrl } from '../../core/api/api-client';
import { SettingsStore } from '../../core/settings/settings.store';
import {
  AI_TASKS,
  type AiTask,
  allProvidersFor,
  API_KEYS,
  keySettingOf,
  modelsFor,
  providersFor,
} from '../settings/ai-routing';
import {
  CUSTOM_PROVIDERS_KEY,
  isCustomProvider,
  parseCustomProviders,
} from '../settings/custom-providers';
import { ModelCatalogStore } from '../settings/model-catalog.store';
import { routingLabel } from './chat-routing';

/** Installed Ollama model (`GET /ollama/list`). */
interface OllamaModel {
  readonly name: string;
}

const CHAT_TASK_KEY = 'chat';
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
/** Model lists longer than this get a search box. */
const FILTER_THRESHOLD = 8;

/**
 * Read a text setting.
 *
 * @param value - Setting value.
 * @returns Text, empty when not a string.
 */
function textOf(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

/**
 * Assistant task of the routing settings.
 *
 * @returns Task.
 * @throws Error when the task list lost the Assistant.
 */
function chatTask(): AiTask {
  const task = AI_TASKS.find((item) => item.key === CHAT_TASK_KEY);
  if (task === undefined) {
    throw new Error('Assistant task missing from AI_TASKS');
  }
  return task;
}

/** Composer chip: provider and model of the conversation (default = Assistant routing settings). */
@Component({
  selector: 'ac-chat-model-picker',
  imports: [
    FormsModule,
    ButtonModule,
    PopoverModule,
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
        <label>
          <span>Provider</span>
          <p-select
            [options]="providers()"
            optionLabel="label"
            optionValue="value"
            [ngModel]="provider()"
            (ngModelChange)="pickProvider($event)"
            appendTo="body"
            ariaLabel="Conversation provider"
          />
        </label>
        <label>
          <span>Model</span>
          <p-select
            [options]="models()"
            [ngModel]="routing()?.provider === provider() ? routing()?.model : null"
            (ngModelChange)="pickModel($event)"
            [filter]="models().length > filterThreshold"
            [editable]="true"
            [placeholder]="catalog.loading() ? 'Loading models…' : 'Pick or type a model'"
            appendTo="body"
            ariaLabel="Conversation model"
          />
        </label>
        <p-button
          label="Use default"
          icon="pi pi-replay"
          size="small"
          [text]="true"
          [disabled]="routing() === null"
          pTooltip="Follow Settings → AI routing → Assistant"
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
  private readonly api = inject(ApiClient);
  private readonly settings = inject(SettingsStore);
  protected readonly catalog = inject(ModelCatalogStore);
  protected readonly filterThreshold = FILTER_THRESHOLD;
  private readonly task = chatTask();

  /** Routing of the conversation, `null` while it follows the settings. */
  readonly routing = input<ChatRouting | null>(null);
  /** New routing picked, `null` to follow the settings again. */
  readonly changed = output<ChatRouting | null>();
  /** Plan mode of the next messages (two-way). */
  readonly planMode = model(false);
  /** Thinking effort of the next messages (two-way). */
  readonly effort = model<ThinkingEffort>('default');
  protected readonly effortOptions = [...EFFORT_OPTIONS];
  protected readonly effortLabel = computed(
    () => EFFORT_OPTIONS.find((option) => option.value === this.effort())?.label ?? '',
  );
  /** Effort and plan mode for the accessible name. */
  protected readonly summary = computed(() => {
    const effort = this.effort() === 'default' ? '' : `, thinking ${this.effortLabel()}`;
    return effort + (this.planMode() ? ', plan mode' : '');
  });

  private readonly ollama = resource({
    params: () => this.catalog.reloads(),
    loader: () => this.api.get<OllamaModel[]>(backendUrl('/ollama/list'), { silent: true }),
  });
  private readonly installed = computed(() =>
    (this.ollama.value() ?? []).map((model) => model.name),
  );
  private readonly custom = computed(() =>
    parseCustomProviders(this.settings.values()[CUSTOM_PROVIDERS_KEY]),
  );
  private readonly apiKeys = computed(() => {
    const values = this.settings.values();
    return API_KEYS.map((item) => [item.key, values[item.key]] as const).filter(
      (entry): entry is readonly [string, string] =>
        typeof entry[1] === 'string' && entry[1].trim() !== '',
    );
  });
  private readonly defaultRouting = computed<ChatRouting>(() => {
    const values = this.settings.values();
    return { provider: textOf(values['chat_type']), model: textOf(values['chat_model']) };
  });

  protected readonly providers = computed(() => [
    ...providersFor(this.task, new Set(this.apiKeys().map(([setting]) => setting)), this.custom()),
  ]);
  /** Provider shown in the panel (follows the routing until another one is picked). */
  protected readonly provider = linkedSignal(
    () => (this.routing() ?? this.defaultRouting()).provider,
  );
  protected readonly models = computed(() => [
    ...modelsFor(this.task, this.provider(), this.installed(), this.catalog.catalog()),
  ]);
  protected readonly label = computed(() => {
    const known = allProvidersFor(this.task, this.custom());
    const routing = this.routing();
    return routing === null
      ? `Default · ${this.defaultRouting().model || 'not set'}`
      : routingLabel(routing, known);
  });

  /** Load the live model lists of the configured providers. */
  constructor() {
    effect(() => {
      const keys = JSON.stringify(this.apiKeys());
      untracked(() => void this.catalog.ensureLoaded(keys));
    });
  }

  /**
   * Show a provider's models and pick its first one (waits for the live list).
   *
   * @param provider - Provider value.
   */
  protected async pickProvider(provider: string): Promise<void> {
    this.provider.set(provider);
    if (isCustomProvider(provider)) {
      await this.catalog.ensureListed([provider]);
    } else if (keySettingOf(provider) !== undefined) {
      await this.catalog.settled();
    }
    const first = this.models()[0];
    if (this.provider() === provider && first !== undefined) {
      this.changed.emit({ provider, model: first });
    }
  }

  /**
   * Use a model of the shown provider.
   *
   * @param model - Picked or typed model.
   */
  protected pickModel(model: unknown): void {
    const name = typeof model === 'string' ? model.trim() : '';
    if (name !== '') {
      this.changed.emit({ provider: this.provider(), model: name });
    }
  }
}
