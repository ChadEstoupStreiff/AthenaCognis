import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import type { ChatToolCall } from '@domain/contracts';

const ARGUMENT_PREVIEW_LENGTH = 60;

/** Tools that change data (shown with a pencil instead of a magnifier). */
const WRITE_TOOLS: ReadonlySet<string> = new Set([
  'create_task',
  'log_time',
  'link_file_to_project',
]);

/** Tool calls the assistant made for one answer, each expandable to its raw result. */
@Component({
  selector: 'ac-tool-trace',
  template: `
    <div class="trace" aria-label="Tools used">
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
  `,
  styles: `
    .trace {
      display: flex;
      flex-direction: column;
      gap: 4px;
      margin-bottom: 8px;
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
