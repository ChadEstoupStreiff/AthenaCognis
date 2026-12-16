import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import type { ChatToolCall } from '@domain/contracts';

const ARGUMENT_PREVIEW_LENGTH = 60;

/** Tools that change data (shown with a pencil instead of a magnifier). */
const WRITE_TOOLS: ReadonlySet<string> = new Set([
  'create_task',
  'update_task',
  'create_project',
  'log_time',
  'link_file_to_project',
  'create_note',
  'append_note',
  'edit_note',
  'draft_mail',
  'update_mail_draft',
  'move_mail',
  'forward_mail',
  'send_mail_draft',
  'add_contact',
  'update_contact',
  'tag_file',
  'save_web_page_to_library',
  'download_file',
  'create_temp_file',
  'save_temp_file_to_library',
]);

/** Actions box: the tool calls of one answer (like the Thinking box), each expandable to its raw result. */
@Component({
  selector: 'ac-tool-trace',
  template: `
    <details class="box" [open]="live()">
      <summary class="caption">
        <i [class]="live() ? 'pi pi-spin pi-cog' : 'pi pi-bolt'" aria-hidden="true"></i>
        {{ caption() }}
      </summary>
      <div class="trace" aria-label="Actions">
        @for (call of calls(); track $index) {
          <details class="call" [class.failed]="!call.ok">
            <summary>
              <i [class]="iconOf(call)" aria-hidden="true"></i>
              <code>{{ call.name }}</code>
              <span class="args ac-muted">{{ argumentsOf(call) }}</span>
            </summary>
            <pre>{{ call.result }}</pre>
          </details>
        }
      </div>
    </details>
  `,
  styles: `
    .box {
      margin-bottom: 8px;
      padding: 6px 10px;
      border-left: 3px solid var(--ac-panel-border);
      border-radius: 6px;
      background: color-mix(in srgb, var(--ac-muted) 6%, transparent);
      font-size: calc(12px * var(--ac-font-scale));
    }
    .caption {
      color: var(--ac-muted);
      font-weight: 600;
    }
    .trace {
      display: flex;
      flex-direction: column;
      gap: 4px;
      max-height: 260px;
      margin-top: 4px;
      overflow-y: auto;
    }
    .call {
      border: 1px solid var(--p-content-border-color);
      border-radius: 8px;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .call.failed summary i {
      color: var(--p-red-500);
    }
    summary {
      display: flex;
      align-items: center;
      gap: 6px;
      padding: 4px 8px;
      cursor: pointer;
      list-style: none;
      min-width: 0;
    }
    summary::-webkit-details-marker {
      display: none;
    }
    .args {
      overflow: hidden;
      white-space: nowrap;
      text-overflow: ellipsis;
    }
    pre {
      margin: 0;
      padding: 8px;
      max-height: 240px;
      overflow: auto;
      border-top: 1px solid var(--p-content-border-color);
      white-space: pre-wrap;
      word-break: break-word;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ToolTraceComponent {
  /** Tool calls in order. */
  readonly calls = input.required<readonly ChatToolCall[]>();
  /** The answer is running: open, with a spinner. */
  readonly live = input(false);
  /** `Working · 3 actions` / `5 actions · 1 failed`. */
  protected readonly caption = computed(() => {
    const calls = this.calls();
    const failed = calls.filter((call) => !call.ok).length;
    const count = `${calls.length} action${calls.length === 1 ? '' : 's'}`;
    const failures = failed > 0 ? ` · ${failed} failed` : '';
    return this.live() ? `Working · ${count}${failures}` : `${count}${failures}`;
  });

  /**
   * Icon of a call: failure, data change or lookup.
   *
   * @param call - Tool call.
   * @returns PrimeIcons class.
   */
  protected iconOf(call: ChatToolCall): string {
    if (!call.ok) {
      return 'pi pi-exclamation-circle';
    }
    return WRITE_TOOLS.has(call.name) ? 'pi pi-pencil' : 'pi pi-search';
  }

  /**
   * Short text of the call arguments.
   *
   * @param call - Tool call.
   * @returns `key: value` pairs, truncated.
   */
  protected argumentsOf(call: ChatToolCall): string {
    const text = Object.entries(call.arguments)
      .map(([key, value]) => `${key}: ${typeof value === 'string' ? value : JSON.stringify(value)}`)
      .join(', ');
    return text.length > ARGUMENT_PREVIEW_LENGTH
      ? `${text.slice(0, ARGUMENT_PREVIEW_LENGTH)}…`
      : text;
  }
}
