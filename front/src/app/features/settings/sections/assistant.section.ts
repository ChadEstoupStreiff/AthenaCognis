import { ChangeDetectionStrategy, Component, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { InputNumberModule } from 'primeng/inputnumber';
import { TextareaModule } from 'primeng/textarea';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { PresetsDialogComponent } from '../../assistant/presets-dialog.component';
import { KnowledgeSectionComponent } from './knowledge.section';
import { AiRoutingComponent } from './ai-routing.component';
import { SettingsSection } from './settings-section';
import { ViewSettingComponent } from './view-setting';

/** Assistant (chat): defaults, limits, retrieval and tools. */
@Component({
  selector: 'ac-assistant-section',
  imports: [
    AiRoutingComponent,
    FormsModule,
    ButtonModule,
    InputNumberModule,
    TextareaModule,
    ToggleSwitchModule,
    KnowledgeSectionComponent,
    PresetsDialogComponent,
    ViewSettingComponent,
  ],
  template: `
    <section
      class="group"
      id="assistant"
      data-keywords="chat conversation llm ai about me instructions prompt presets tools rag retrieval knowledge index timeout"
    >
      <h2>Assistant</h2>
      <ac-ai-routing [tasks]="['chat']" />
      <div class="row stacked" data-keywords="profile bio personal context who am i">
        <div class="label">
          <strong>About me</strong
          ><small class="ac-muted"
            >Who you are, your work and preferences. The assistant reads it with the about_me tool
            (Tools picker → You).</small
          >
        </div>
        <textarea
          pTextarea
          [rows]="4"
          [autoResize]="true"
          [ngModel]="text('chat_user_description')"
          (ngModelChange)="save('chat_user_description', $event)"
          aria-label="About me"
        ></textarea>
      </div>
      <div class="row stacked" data-keywords="system prompt rules behaviour behavior">
        <div class="label">
          <strong>Custom instructions</strong
          ><small class="ac-muted"
            >How the assistant should behave in every conversation: tone, format, language, what to
            avoid. Added to its system prompt.</small
          >
        </div>
        <textarea
          pTextarea
          [rows]="4"
          [autoResize]="true"
          [ngModel]="text('chat_custom_instructions')"
          (ngModelChange)="save('chat_custom_instructions', $event)"
          placeholder="e.g. Answer concisely, use bullet points, reply in French."
          aria-label="Custom instructions"
        ></textarea>
      </div>
      <div class="row" data-keywords="conversation name rename automatic">
        <div class="label">
          <strong>AI titles</strong
          ><small class="ac-muted"
            >The AI names and describes each conversation after its first answer, and renames it
            when the topic changes. Renaming a conversation by hand stops it for that one.</small
          >
        </div>
        <p-toggleswitch
          [ngModel]="writer.value('chat_auto_title') !== false"
          (ngModelChange)="save('chat_auto_title', $event, true)"
          ariaLabel="AI titles"
        />
      </div>
      <div class="row" data-keywords="concurrent simultaneous multiple">
        <div class="label">
          <strong>Parallel answers</strong
          ><small class="ac-muted">Conversations generating at once.</small>
        </div>
        <p-inputnumber
          [ngModel]="num('chat_max_concurrent_generations', 3)"
          (ngModelChange)="save('chat_max_concurrent_generations', $event ?? 3)"
          [min]="1"
          [max]="20"
          [showButtons]="true"
          ariaLabel="Parallel answers"
        />
      </div>
      <div class="row" data-keywords="time limit wait duration slow">
        <div class="label">
          <strong>Answer timeout</strong
          ><small class="ac-muted">Seconds before a generation is stopped.</small>
        </div>
        <p-inputnumber
          [ngModel]="num('chat_llm_timeout_seconds', 300)"
          (ngModelChange)="save('chat_llm_timeout_seconds', $event ?? 300)"
          [min]="10"
          [step]="30"
          [showButtons]="true"
          ariaLabel="Answer timeout"
        />
      </div>
      <ac-view-setting key="chat_files_default_representation_mode" label="File picker view" />
      <div class="row" data-keywords="templates snippets prompts quick">
        <div class="label"><strong>Message presets</strong></div>
        <p-button
          label="Manage presets"
          icon="pi pi-bookmark"
          size="small"
          severity="secondary"
          [outlined]="true"
          (onClick)="managing.set(true)"
        />
      </div>
      <ac-knowledge-section />
    </section>
    <ac-presets-dialog [(visible)]="managing" />
  `,
  styleUrl: './section.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AssistantSectionComponent extends SettingsSection {
  protected readonly managing = signal(false);
}
