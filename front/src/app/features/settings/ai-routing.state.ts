import { computed, effect, inject, Injectable, resource, untracked } from '@angular/core';
import { ApiClient, backendUrl } from '../../core/api/api-client';
import { SettingsStore } from '../../core/settings/settings.store';
import { API_KEYS } from './ai-routing';
import { CUSTOM_PROVIDERS_KEY, parseCustomProviders } from './custom-providers';
import { ModelCatalogStore } from './model-catalog.store';

/** Installed Ollama model (`GET /ollama/list`). */
interface OllamaModel {
  readonly name: string;
}

/**
 * Model lists shared by every AI routing block of the settings page.
 *
 * Provided once per page so the blocks spread over several sections ask Ollama and the providers
 * only once.
 */
@Injectable()
export class AiRoutingState {
  private readonly api = inject(ApiClient);
  private readonly settings = inject(SettingsStore);
  private readonly models = inject(ModelCatalogStore);

  private readonly ollama = resource({
    params: () => this.models.reloads(),
    loader: () => this.api.get<OllamaModel[]>(backendUrl('/ollama/list'), { silent: true }),
  });
  /** Installed Ollama model names. */
  readonly installed = computed(() => (this.ollama.value() ?? []).map((model) => model.name));

  /** Stored API keys per key setting (empty ones left out). */
  private readonly apiKeys = computed(() => {
    const values = this.settings.values();
    return API_KEYS.map((item) => [item.key, values[item.key]] as const).filter(
      (entry): entry is readonly [string, string] =>
        typeof entry[1] === 'string' && entry[1].trim() !== '',
    );
  });
  /** Key settings holding a key. */
  readonly configuredKeys = computed(() => new Set(this.apiKeys().map(([setting]) => setting)));
  /** User-defined providers. */
  readonly custom = computed(() =>
    parseCustomProviders(this.settings.values()[CUSTOM_PROVIDERS_KEY]),
  );

  /** Load the live model lists: once per set of API keys, and for new custom providers. */
  constructor() {
    effect(() => {
      const keys = JSON.stringify(this.apiKeys());
      untracked(() => void this.models.ensureLoaded(keys));
    });
    effect(() => {
      const ids = this.custom().map((provider) => provider.id);
      untracked(() => void this.models.ensureListed(ids));
    });
  }
}
