import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  inject,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { MultiSelectModule } from 'primeng/multiselect';
import { PasswordModule } from 'primeng/password';
import { SelectModule } from 'primeng/select';
import { TableModule } from 'primeng/table';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import {
  type MeetingModels,
  MeetingsApi,
  type TokenCheck,
} from '../../../core/meetings/meetings.api';
import { BytesPipe } from '../../../shared/pipes/bytes.pipe';
import { SPEECH_LANGUAGES } from '../speech-options';
import { DEFAULT_NOTE_KINDS, NOTE_KINDS } from '../../meetings/note-kinds';
import { AiRoutingComponent } from './ai-routing.component';
import { SettingsSection } from './settings-section';

const FETCH_POLL_MS = 2000;
const WHISPER_HINTS: Readonly<Record<string, string>> = {
  tiny: 'tiny · fastest, rough',
  base: 'base · fast',
  small: 'small · good live on 4 CPUs',
  medium: 'medium · better, slow on CPU',
  'large-v3-turbo': 'large-v3-turbo · near best, GPU advised',
  'large-v3': 'large-v3 · best, GPU needed',
};

/** Meetings: Hugging Face token, transcription and diarization models, model cache. */
@Component({
  selector: 'ac-meetings-section',
  imports: [
    FormsModule,
    ButtonModule,
    InputTextModule,
    MultiSelectModule,
    PasswordModule,
    SelectModule,
    TableModule,
    ToggleSwitchModule,
    AiRoutingComponent,
    BytesPipe,
  ],
  templateUrl: './meetings.section.html',
  styleUrls: ['./section.scss', './meetings.section.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MeetingsSectionComponent extends SettingsSection {
  private readonly api = inject(MeetingsApi);
  private timer: ReturnType<typeof setTimeout> | null = null;

  protected readonly models = signal<MeetingModels | null>(null);
  protected readonly check = signal<TokenCheck | null>(null);
  protected readonly checking = signal(false);
  protected readonly languages = [...SPEECH_LANGUAGES];
  protected readonly noteKinds = [...NOTE_KINDS];
  protected readonly defaultNoteKinds = DEFAULT_NOTE_KINDS;
  /** Whisper choices with a speed hint. */
  protected readonly whisperOptions = computed(() =>
    (this.models()?.whisper_models ?? []).map((value) => ({
      value,
      label: WHISPER_HINTS[value] ?? value,
    })),
  );
  /** pyannote pipeline choices. */
  protected readonly pipelineOptions = computed(() => [...(this.models()?.pyannote_models ?? [])]);

  /** Load the model state; stop polling with the page. */
  constructor() {
    super();
    void this.reload();
    inject(DestroyRef).onDestroy(() => {
      if (this.timer !== null) {
        clearTimeout(this.timer);
      }
    });
  }

  /**
   * Save the pipeline, then refresh the terms links.
   *
   * @param value - Pipeline repository.
   */
  protected async pickPipeline(value: string): Promise<void> {
    this.save('meeting_pyannote_model', value, true);
    this.check.set(null);
    await this.reload();
  }

  /** Check the token typed (or stored) against Hugging Face. */
  protected async checkToken(): Promise<void> {
    this.checking.set(true);
    try {
      this.check.set(
        await this.api.checkToken(
          this.text('meeting_hf_token'),
          this.text('meeting_pyannote_model', 'pyannote/speaker-diarization-3.1'),
        ),
      );
    } finally {
      this.checking.set(false);
    }
  }

  /** Download the configured models, then follow the progress. */
  protected async refetch(): Promise<void> {
    await this.api.refetch();
    await this.reload();
  }

  /** Reload the model state, again soon while a download runs. */
  private async reload(): Promise<void> {
    const state = await this.api.models();
    this.models.set(state);
    if (state.fetch.running) {
      this.timer = setTimeout(() => void this.reload(), FETCH_POLL_MS);
    }
  }
}
