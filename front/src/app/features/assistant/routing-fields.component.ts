import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  output,
  resource,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { ChatRouting } from '@domain/contracts';
import { SelectModule } from 'primeng/select';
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

/** Settings values, by key. */
type SettingValues = Readonly<Record<string, unknown>>;

/**
 * Provider and model of Settings → Assistant → AI routing.
 *
 * @param values - Settings.
 * @returns Default routing of the Assistant.
 */
export function defaultChatRouting(values: SettingValues): ChatRouting {
  return { provider: textOf(values['chat_type']), model: textOf(values['chat_model']) };
}

/**
 * Short name of an Assistant routing.
 *
 * @param routing - Provider and model, `null` while following the settings.
 * @param values - Settings (default routing and custom providers).
 * @returns `Default · model`, or the provider and model.
 */
export function chatRoutingLabel(routing: ChatRouting | null, values: SettingValues): string {
  if (routing === null) {
    return `Default · ${defaultChatRouting(values).model || 'not set'}`;
  }
  const custom = parseCustomProviders(values[CUSTOM_PROVIDERS_KEY]);
  return routingLabel(routing, allProvidersFor(chatTask(), custom));
}

/** Provider and model selects of the Assistant (conversation picker, presets). */
@Component({
  selector: 'ac-routing-fields',
  imports: [FormsModule, SelectModule],
  template: `
    <label>
      <span>Provider</span>
      <p-select
        [options]="providers()"
        optionLabel="label"
        optionValue="value"
        [ngModel]="provider()"
        (ngModelChange)="pickProvider($event)"
        appendTo="body"
        ariaLabel="Provider"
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
        ariaLabel="Model"
      />
    </label>
  `,
  styles: `
    :host {
      display: contents;
    }
    label {
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: 0;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RoutingFieldsComponent {
  private readonly api = inject(ApiClient);
  private readonly settings = inject(SettingsStore);
  protected readonly catalog = inject(ModelCatalogStore);
  protected readonly filterThreshold = FILTER_THRESHOLD;
  private readonly task = chatTask();

  /** Picked provider and model, `null` while following the settings. */
  readonly routing = input<ChatRouting | null>(null);
  /** New provider and model picked. */
  readonly changed = output<ChatRouting>();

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
  private readonly defaultRouting = computed(() => defaultChatRouting(this.settings.values()));

  protected readonly providers = computed(() => [
    ...providersFor(this.task, new Set(this.apiKeys().map(([setting]) => setting)), this.custom()),
  ]);
  /** Provider shown (follows the routing until another one is picked). */
  protected readonly provider = linkedSignal(
    () => (this.routing() ?? this.defaultRouting()).provider,
  );
  protected readonly models = computed(() => [
    ...modelsFor(this.task, this.provider(), this.installed(), this.catalog.catalog()),
  ]);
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
