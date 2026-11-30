import { ChangeDetectionStrategy, Component } from '@angular/core';

/** One Markdown convention read by the Manual source. */
interface ManualSyntax {
  readonly mark: string;
  readonly effect: string;
}

const SYNTAX: readonly ManualSyntax[] = [
  {
    mark: '## 09:30 Title',
    effect: 'Starts a separate activity at 09:30 (any heading level, 9h30 works too).',
  },
  { mark: '## 09:30–11:00 Title', effect: 'Start and end; the duration comes from the range.' },
  { mark: '#tag', effect: 'Tag of the activity (e.g. #sales, #project/alpha).' },
  { mark: '@name', effect: 'Person involved, listed with the activity.' },
  { mark: '~2h  ~1h30  ~45m', effect: 'Duration; several marks add up and override the range.' },
  { mark: '- [ ] task  /  - [x] task', effect: 'Open and done tasks of the activity.' },
  { mark: 'https://…', effect: 'First link becomes the link of the activity.' },
];

const EXAMPLE = `Slow morning, mostly reading.

## 09:30–11:00 Client call ACME #sales @alice
- [x] Sent quote https://crm.example.org/q/42
- [ ] Follow up Friday

## 14:00 Refactor mail rules #godassistant ~2h`;

/** Explains the Markdown conventions of the Manual source. */
@Component({
  selector: 'ac-manual-help',
  template: `
    <section class="help ac-panel" aria-label="How manual entries are read">
      <h2><i class="pi pi-info-circle" aria-hidden="true"></i> How manual entries are read</h2>
      <p class="ac-muted">
        Write freely in Markdown. Text without a timed heading stays one journal entry at noon. Each
        heading starting with a time becomes its own activity, at that time, with the text below it.
        Marks are read anywhere in the activity, except in code.
      </p>
      <div class="cols">
        <table>
          <tbody>
            @for (row of syntax; track row.mark) {
              <tr>
                <td>
                  <code>{{ row.mark }}</code>
                </td>
                <td>{{ row.effect }}</td>
              </tr>
            }
          </tbody>
        </table>
        <pre aria-label="Example"><code>{{ example }}</code></pre>
      </div>
      <p class="ac-muted">
        This example gives 3 activities: the journal at noon, the call at 09:30 (1h30, tag sales,
        with alice, 1 done and 1 open task, linked to the quote) and the refactor at 14:00 (2h).
      </p>
    </section>
  `,
  styles: `
    :host {
      display: block;
      margin-top: 16px;
    }
    .help {
      padding: 14px 16px;
    }
    h2 {
      margin: 0 0 6px;
      font-size: calc(14px * var(--ac-font-scale));
    }
    p {
      margin: 6px 0;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .cols {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 16px;
      align-items: start;
    }
    table {
      border-collapse: collapse;
      font-size: calc(13px * var(--ac-font-scale));
    }
    td {
      padding: 4px 8px 4px 0;
      vertical-align: top;
    }
    td:first-child {
      white-space: nowrap;
    }
    pre {
      margin: 0;
      padding: 10px 12px;
      overflow: auto;
      border: 1px solid var(--ac-panel-border);
      border-radius: 10px;
      font-size: calc(12px * var(--ac-font-scale));
    }
    @media (max-width: 900px) {
      .cols {
        grid-template-columns: 1fr;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ManualHelpComponent {
  protected readonly syntax = SYNTAX;
  protected readonly example = EXAMPLE;
}
