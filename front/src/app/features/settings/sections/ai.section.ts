import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  resource,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InputNumberModule } from 'primeng/inputnumber';
import { SelectModule } from 'primeng/select';
import { TextareaModule } from 'primeng/textarea';
import { ApiClient, backendUrl } from '../../../core/api/api-client';
import { SettingsStore } from '../../../core/settings/settings.store';
import {
  AI_TASKS,
  type AiTask,
  allProvidersFor,
  API_KEYS,
  keySettingOf,
  LANGUAGE_OPTIONS,
  LANGUAGE_SUFFIX,
  modelsFor,
  parseLanguage,
  parseTokenLimit,
  type ProviderOption,
  providersFor,
  storedLanguage,
  supportsLanguage,
  supportsTokenLimit,
  TOKEN_LIMIT_SUFFIX,
} from '../ai-routing';
import {
  CUSTOM_PROVIDERS_KEY,
  type CustomProvider,
  isCustomProvider,
  parseCustomProviders,
} from '../custom-providers';
import { ModelCatalogStore } from '../model-catalog.store';
import { SettingsSection } from './settings-section';

/** Installed Ollama model (`GET /ollama/list`). */
interface OllamaModel {
  readonly name: string;
}

/** Routing of one task. */
interface RoutingRow {
  readonly task: AiTask;
  readonly provider: string;
  readonly model: string;
  readonly providers: ProviderOption[];
  readonly models: string[];
  readonly isCustom: boolean;
  /** Models come from a live list (cloud or custom provider): any name can be typed. */
  readonly isRemote: boolean;
  /** Shown in the model picker while it has no model. */
  readonly modelHint: string;
  /** Settings prefix the routing is read from (the fallback task while this one is unset). */
  readonly source: string;
  /** Request size cap in tokens, `null` = no cap. */
  readonly maxTokens: number | null;
  /** Answer language shown in the picker (`ADAPT_LANGUAGE` when unset). */
  readonly language: string;
}

/** Highest token cap accepted by the input. */
const MAX_TOKEN_LIMIT = 10_000_000;
/** Step of the token cap buttons. */
const TOKEN_LIMIT_STEP = 1000;

/** Which provider and model each AI task uses. */
@Component({
  selector: 'ac-ai-section',
  imports: [FormsModule, InputNumberModule, SelectModule, TextareaModule],
  template: `
    <section class="group" id="ai">
      <h2>AI routing</h2>
      <p class="ac-muted intro">
        Pick the engine of each task. Cloud providers appear once their API key is set (Providers
        below); their models are asked live to the provider and kept for the session (“Reload
        models” refreshes them). Ollama models must be installed first. You can also type a model
        name. Max tokens refuses any request of the task larger than that size (prompt and context,
        images estimated), to avoid big unattended bills; empty = no limit. Language sets the
        language of the task's answers: “Adapt to content” answers in the language of the message,
        file or mail; pick or type any other language to always answer in it.
      </p>
      <div class="matrix">
        @for (row of rows(); track row.task.key) {
          <div class="matrix-row with-limit">
            <div class="label">
              <strong class="task-title"
                ><i [class]="row.task.icon" aria-hidden="true"></i>{{ row.task.label }}</strong
              ><small class="ac-muted">{{ row.task.hint }}</small>
            </div>
            <p-select
              [options]="row.providers"
              optionLabel="label"
              optionValue="value"
              [ngModel]="row.provider"
              (ngModelChange)="setProvider(row.task, $event)"
              appendTo="body"
              [ariaLabel]="row.task.label + ' provider'"
            />
            @if (row.models.length > 0 || row.isRemote) {
              <p-select
                [options]="row.models"
                [ngModel]="row.model"
                (ngModelChange)="setModel(row, $event)"
                [filter]="row.models.length > 8"
                [editable]="row.provider === 'llama' || row.isRemote"
                [placeholder]="row.modelHint"
                appendTo="body"
                [ariaLabel]="row.task.label + ' model'"
              />
            } @else {
              <span class="ac-muted">{{
                row.provider === 'llama' ? 'No Ollama model installed' : 'Built-in model'
              }}</span>
            }
            @if (supportsLimit(row.task)) {
              <p-inputnumber
                [ngModel]="row.maxTokens"
                (ngModelChange)="setLimit(row, $event)"
                [min]="1"
                [max]="maxTokenLimit"
                [step]="tokenLimitStep"
                placeholder="No limit"
                suffix=" tok"
                [fluid]="true"
                [ariaLabel]="row.task.label + ' max tokens per request'"
              />
            } @else {
              <span class="ac-muted">—</span>
            }
            @if (canPickLanguage(row.task)) {
              <p-select
                [options]="languageOptions"
                [ngModel]="row.language"
                (ngModelChange)="setLanguage(row, $event)"
                [editable]="true"
                appendTo="body"
                [ariaLabel]="row.task.label + ' answer language'"
              />
            } @else {
              <span class="ac-muted">Verbatim</span>
            }
          </div>
        }
      </div>
      <div class="row stacked">
        <div class="label">
          <strong>Answer style</strong
          ><small class="ac-muted"
            >Instruction added to every text and assistant request (not OCR, captions or
            transcription, which must stay verbatim). Empty = no instruction.</small
          >
        </div>
        <textarea
          pTextarea
          [rows]="2"
          [autoResize]="true"
          [ngModel]="text('ai_style_instruction')"
          (ngModelChange)="save('ai_style_instruction', $event)"
          aria-label="Answer style instruction"
        ></textarea>
      </div>
    </section>
  `,
  styleUrl: './section.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AiSectionComponent extends SettingsSection {
  private readonly api = inject(ApiClient);
  private readonly settings = inject(SettingsStore);
  private readonly models = inject(ModelCatalogStore);
  protected readonly maxTokenLimit = MAX_TOKEN_LIMIT;
  protected readonly tokenLimitStep = TOKEN_LIMIT_STEP;
  protected readonly supportsLimit = supportsTokenLimit;
  protected readonly canPickLanguage = supportsLanguage;
  protected readonly languageOptions = [...LANGUAGE_OPTIONS];

  private readonly ollama = resource({
    params: () => this.models.reloads(),
    loader: () => this.api.get<OllamaModel[]>(backendUrl('/ollama/list'), { silent: true }),
  });
  private readonly installed = computed(() =>
    (this.ollama.value() ?? []).map((model) => model.name),
  );

  /** Stored API keys per key setting (empty ones left out). */
  private readonly apiKeys = computed(() => {
    const values = this.settings.values();
    return API_KEYS.map((item) => [item.key, values[item.key]] as const).filter(
      (entry): entry is readonly [string, string] =>
        typeof entry[1] === 'string' && entry[1].trim() !== '',
    );
  });
  private readonly configuredKeys = computed(
    () => new Set(this.apiKeys().map(([setting]) => setting)),
  );

  /** One row per task, recomputed only when settings or model lists change. */
  protected readonly rows = computed<readonly RoutingRow[]>(() => {
    const custom = parseCustomProviders(this.settings.values()[CUSTOM_PROVIDERS_KEY]);
    return AI_TASKS.map((task) => this.rowOf(task, this.installed(), custom));
  });

  /** Load the live model lists: once per set of API keys, and for new custom providers. */
  constructor() {
    super();
    effect(() => {
      const keys = JSON.stringify(this.apiKeys());
      untracked(() => void this.models.ensureLoaded(keys));
    });
    effect(() => {
      const custom = parseCustomProviders(this.settings.values()[CUSTOM_PROVIDERS_KEY]);
      untracked(() => void this.models.ensureListed(custom.map((provider) => provider.id)));
    });
  }

  /**
   * Change provider and pick its first model (waits for the provider's live list).
   *
   * @param task - Task.
   * @param provider - Provider.
   */
  protected async setProvider(task: AiTask, provider: string): Promise<void> {
    this.save(`${task.key}_type`, provider, true);
    const isRemote = isCustomProvider(provider) || keySettingOf(provider) !== undefined;
    if (isRemote) {
      await (isCustomProvider(provider)
        ? this.models.ensureListed([provider])
        : this.models.settled());
      if (this.text(`${task.key}_type`) !== provider) {
        return;
      }
    }
    const first = modelsFor(task, provider, this.installed(), this.models.catalog())[0];
    if (first !== undefined || isRemote) {
      this.save(`${task.key}_model`, first ?? '', true);
    }
  }

  /**
   * Change model; an inherited routing becomes the task's own.
   *
   * @param row - Routing row.
   * @param model - Model.
   */
  protected setModel(row: RoutingRow, model: string): void {
    if (this.text(`${row.task.key}_type`) === '') {
      this.save(`${row.task.key}_type`, row.provider, true);
    }
    this.save(`${row.task.key}_model`, model, true);
  }

  /**
   * Change the token cap; an inherited routing becomes the task's own (the cap follows routing).
   *
   * @param row - Routing row.
   * @param limit - Cap, `null` when cleared.
   */
  protected setLimit(row: RoutingRow, limit: number | null): void {
    const value = parseTokenLimit(limit);
    if (value === row.maxTokens) {
      return;
    }
    this.adoptRouting(row);
    this.save(`${row.task.key}${TOKEN_LIMIT_SUFFIX}`, value);
  }

  /**
   * Change the answer language; an inherited routing becomes the task's own (it follows routing).
   *
   * @param row - Routing row.
   * @param picked - Picked or typed language.
   */
  protected setLanguage(row: RoutingRow, picked: unknown): void {
    const value = storedLanguage(picked);
    if (parseLanguage(value) === row.language) {
      return;
    }
    this.adoptRouting(row);
    this.save(`${row.task.key}${LANGUAGE_SUFFIX}`, value);
  }

  /**
   * Copy an inherited routing (fallback task) to the task's own settings.
   *
   * @param row - Routing row.
   */
  private adoptRouting(row: RoutingRow): void {
    if (row.source === row.task.key) {
      return;
    }
    this.save(`${row.task.key}_type`, row.provider, true);
    this.save(`${row.task.key}_model`, row.model, true);
  }

  /**
   * Build a row (the current model stays listed even if unknown).
   *
   * @param task - Task.
   * @param installed - Installed Ollama models.
   * @param custom - User-defined providers.
   * @returns Row.
   */
  private rowOf(
    task: AiTask,
    installed: readonly string[],
    custom: readonly CustomProvider[],
  ): RoutingRow {
    const own = this.text(`${task.key}_type`);
    const source = own === '' && task.fallbackKey !== undefined ? task.fallbackKey : task.key;
    const provider = this.text(`${source}_type`);
    const model = this.text(`${source}_model`);
    const list = modelsFor(task, provider, installed, this.models.catalog());
    const isCustom = isCustomProvider(provider);
    const isRemote = isCustom || keySettingOf(provider) !== undefined;
    const isUnlisted = model !== '' && !list.includes(model) && (list.length > 0 || isRemote);
    const models = isUnlisted ? [model, ...list] : [...list];
    const providers = this.providerOptions(task, provider, custom);
    const modelHint = this.modelHint(provider);
    const maxTokens = parseTokenLimit(this.writer.value(`${source}${TOKEN_LIMIT_SUFFIX}`));
    const language = parseLanguage(this.writer.value(`${source}${LANGUAGE_SUFFIX}`));
    return {
      task,
      provider,
      model,
      providers,
      models,
      isCustom,
      isRemote,
      modelHint,
      source,
      maxTokens,
      language,
    };
  }

  /**
   * Providers offered for a task; the current one stays listed (flagged) when no longer usable.
   *
   * @param task - Task.
   * @param provider - Current provider.
   * @param custom - User-defined providers.
   * @returns Options.
   */
  private providerOptions(
    task: AiTask,
    provider: string,
    custom: readonly CustomProvider[],
  ): ProviderOption[] {
    const options = [...providersFor(task, this.configuredKeys(), custom)];
    if (provider === '' || options.some((option) => option.value === provider)) {
      return options;
    }
    const known = allProvidersFor(task, custom).find((option) => option.value === provider);
    const label = known === undefined ? 'Removed provider' : `${known.label} (no API key)`;
    return [...options, { value: provider, label }];
  }

  /**
   * Status shown in an empty model picker.
   *
   * @param provider - Provider.
   * @returns Loading state or why the provider's list is unknown.
   */
  private modelHint(provider: string): string {
    if (this.models.loading()) {
      return 'Loading models…';
    }
    return this.models.catalog()[provider]?.error ?? 'Type a model name';
  }
}
