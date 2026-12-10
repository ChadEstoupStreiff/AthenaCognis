import { ChangeDetectionStrategy, Component } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InputNumberModule } from 'primeng/inputnumber';
import { SelectModule } from 'primeng/select';
import { SelectButtonModule } from 'primeng/selectbutton';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { DEFAULT_SPEAKER_PIPELINE, SPEAKER_PIPELINES, SPEECH_LANGUAGES } from '../speech-options';
import { AiRoutingComponent } from './ai-routing.component';
import { SettingsSection } from './settings-section';
import { ViewSettingComponent } from './view-setting';

const AUTO_JOBS = [
  { key: 'enable_auto_preview', label: 'Previews', hint: 'Thumbnails of uploaded files.' },
  { key: 'enable_auto_summary', label: 'Summaries', hint: 'Summary and keywords of text files.' },
  { key: 'enable_auto_ocr', label: 'Text in images', hint: 'OCR and captions of images.' },
  { key: 'enable_auto_transcription', label: 'Transcription', hint: 'Audio and video to text.' },
];
const QUALITY_OPTIONS = [
  { value: 'low', label: '144p' },
  { value: 'medium', label: '360p' },
  { value: 'high', label: '720p' },
];

/** Library page: default view, automatic processing on upload and file previews. */
@Component({
  selector: 'ac-library-section',
  imports: [
    AiRoutingComponent,
    FormsModule,
    InputNumberModule,
    SelectModule,
    SelectButtonModule,
    ToggleSwitchModule,
    ViewSettingComponent,
  ],
  template: `
    <section
      class="group"
      id="library"
      data-keywords="files documents uploads processing ocr transcription captions previews thumbnails summaries duplicates explorer"
    >
      <h2>Library</h2>
      <ac-ai-routing [tasks]="['summarization', 'tree', 'link', 'blip', 'ocr', 'transcription']" />
      <ac-view-setting key="explorer_default_representation_mode" label="Default view" />
      <div class="row" data-keywords="duplicate same file already uploaded check">
        <div class="label">
          <strong>Warn about duplicates</strong
          ><small class="ac-muted">Ask before uploading a file already in the library.</small>
        </div>
        <p-toggleswitch
          [ngModel]="writer.value('upload_duplicate_check') !== false"
          (ngModelChange)="save('upload_duplicate_check', $event, true)"
          ariaLabel="Warn about duplicates"
        />
      </div>

      @if (text('transcription_type', 'local') === 'local') {
        <h3 class="subhead" id="library-transcription">Local transcription</h3>
        <p class="ac-muted intro">
          Same engine as Meetings (faster-whisper, pyannote speakers), with its own settings. The
          Hugging Face token is the one of Settings › Meetings.
        </p>
        <div class="row">
          <div class="label">
            <strong>Language</strong
            ><small class="ac-muted">Setting it avoids wrong guesses on short files.</small>
          </div>
          <p-select
            [options]="languages"
            optionLabel="label"
            optionValue="value"
            [ngModel]="text('transcription_language')"
            (ngModelChange)="save('transcription_language', $event, true)"
            appendTo="body"
            ariaLabel="Transcription language"
          />
        </div>
        <div class="row" data-keywords="diarization pyannote who speaks">
          <div class="label">
            <strong>Detect speakers</strong
            ><small class="ac-muted">Lines start with “Speaker N”. Slower.</small>
          </div>
          <p-toggleswitch
            [ngModel]="writer.value('transcription_diarization') !== false"
            (ngModelChange)="save('transcription_diarization', $event, true)"
            ariaLabel="Detect speakers"
          />
        </div>
        @if (writer.value('transcription_diarization') !== false) {
          <div class="row" data-keywords="diarization pyannote">
            <div class="label"><strong>Speaker model</strong></div>
            <p-select
              [options]="pipelines"
              [ngModel]="text('transcription_pyannote_model', defaultPipeline)"
              (ngModelChange)="save('transcription_pyannote_model', $event, true)"
              appendTo="body"
              ariaLabel="Speaker model"
            />
          </div>
        }
      }

      <h3 class="subhead" id="processing">Processing on upload</h3>
      <p class="ac-muted intro">
        Run automatically on every upload. Engines are set in AI routing above.
      </p>
      @for (job of autoJobs; track job.key) {
        <div class="row">
          <div class="label">
            <strong>{{ job.label }}</strong
            ><small class="ac-muted">{{ job.hint }}</small>
          </div>
          <p-toggleswitch
            [ngModel]="flag(job.key)"
            (ngModelChange)="save(job.key, $event, true)"
            [ariaLabel]="job.label"
          />
        </div>
      }

      <h3 class="subhead" id="previews">Previews</h3>
      <div class="row" data-keywords="resolution video 144p 360p 720p">
        <div class="label"><strong>Preview quality</strong></div>
        <p-selectbutton
          [options]="qualities"
          optionValue="value"
          [allowEmpty]="false"
          [ngModel]="text('preview_quality', 'medium')"
          (ngModelChange)="save('preview_quality', $event, true)"
          size="small"
          ariaLabel="Preview quality"
        />
      </div>
      <div class="row">
        <div class="label">
          <strong>Text preview</strong
          ><small class="ac-muted">Characters shown for text files.</small>
        </div>
        <p-inputnumber
          [ngModel]="num('preview_text_chars', 300)"
          (ngModelChange)="save('preview_text_chars', $event ?? 300)"
          [min]="50"
          [max]="5000"
          [step]="50"
          [showButtons]="true"
          ariaLabel="Text preview characters"
        />
      </div>
      <div class="row">
        <div class="label">
          <strong>Archive preview</strong
          ><small class="ac-muted">Entries listed for zip/tar files.</small>
        </div>
        <p-inputnumber
          [ngModel]="num('preview_zip_subfiles', 15)"
          (ngModelChange)="save('preview_zip_subfiles', $event ?? 15)"
          [min]="1"
          [max]="100"
          [showButtons]="true"
          ariaLabel="Archive preview entries"
        />
      </div>
    </section>
  `,
  styleUrl: './section.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LibrarySectionComponent extends SettingsSection {
  protected readonly autoJobs = AUTO_JOBS;
  protected readonly qualities = QUALITY_OPTIONS;
  protected readonly languages = [...SPEECH_LANGUAGES];
  protected readonly pipelines = [...SPEAKER_PIPELINES];
  protected readonly defaultPipeline = DEFAULT_SPEAKER_PIPELINE;
}
