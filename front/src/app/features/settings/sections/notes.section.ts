import { ChangeDetectionStrategy, Component } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { SelectButtonModule } from 'primeng/selectbutton';
import { SETTING_DEFAULTS } from '../../../core/settings/settings.store';
import { SettingsSection } from './settings-section';

const LAYOUT_OPTIONS = [
  { value: 'edit', label: 'Edit' },
  { value: 'split', label: 'Split' },
  { value: 'preview', label: 'Preview' },
  { value: 'rich', label: 'Rich text' },
];

/** Post-it page: default view. */
@Component({
  selector: 'ac-notes-section',
  imports: [FormsModule, SelectButtonModule],
  template: `
    <section class="group" id="notes" data-keywords="post-it note view layout rich text markdown">
      <h2>Post-it</h2>
      <div class="row">
        <div class="label">
          <strong>Default post-it view</strong
          ><small class="ac-muted">View used when opening the Post-it page.</small>
        </div>
        <p-selectbutton
          [options]="layouts"
          optionValue="value"
          [allowEmpty]="false"
          [ngModel]="text('notes_default_layout', defaultLayout)"
          (ngModelChange)="save('notes_default_layout', $event, true)"
          size="small"
          ariaLabel="Default post-it view"
        />
      </div>
    </section>
  `,
  styleUrl: './section.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotesSectionComponent extends SettingsSection {
  protected readonly layouts = LAYOUT_OPTIONS;
  protected readonly defaultLayout = SETTING_DEFAULTS.notes_default_layout;
}
