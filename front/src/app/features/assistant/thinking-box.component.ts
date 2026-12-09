import {
  afterRenderEffect,
  ChangeDetectionStrategy,
  Component,
  type ElementRef,
  input,
  viewChild,
} from '@angular/core';

/** Thinking box: what the model said between tool calls and its reasoning, under the plan. */
@Component({
  selector: 'ac-thinking-box',
  template: `
    <details class="thinking" [open]="live()">
      <summary>
        <i [class]="live() ? 'pi pi-spin pi-spinner' : 'pi pi-lightbulb'" aria-hidden="true"></i>
        {{ live() ? 'Thinking' : 'Thought process' }}
      </summary>
      <div class="text" #scroller>{{ text() }}</div>
    </details>
  `,
  styles: `
    .thinking {
      margin-bottom: 8px;
      padding: 6px 10px;
      border-left: 3px solid var(--ac-panel-border);
      border-radius: 6px;
      background: color-mix(in srgb, var(--ac-muted) 6%, transparent);
      color: var(--ac-muted);
      font-size: calc(12px * var(--ac-font-scale));
    }
    summary {
      display: flex;
      gap: 6px;
      align-items: center;
      cursor: pointer;
      font-weight: 600;
      list-style: none;
    }
    summary::-webkit-details-marker {
      display: none;
    }
    .text {
      max-height: 180px;
      margin-top: 4px;
      overflow-y: auto;
      white-space: pre-wrap;
      word-break: break-word;
      font-style: italic;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ThinkingBoxComponent {
  /** Text to show. */
  readonly text = input.required<string>();
  /** The answer is running: open, and follow the newest text. */
  readonly live = input(false);
  private readonly scroller = viewChild<ElementRef<HTMLElement>>('scroller');

  /** Keep the newest reasoning in view while the answer runs. */
  constructor() {
    afterRenderEffect(() => {
      this.text();
      const box = this.scroller()?.nativeElement;
      if (this.live() && box !== undefined) {
        box.scrollTop = box.scrollHeight;
      }
    });
  }
}
