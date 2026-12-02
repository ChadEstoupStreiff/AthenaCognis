import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { TooltipModule } from 'primeng/tooltip';

/** Token count, prefixed with "~" when some of its requests were estimated locally. */
@Component({
  selector: 'ac-token-count',
  imports: [DecimalPipe, TooltipModule],
  template: `
    @if (estimatedCalls() > 0) {
      <span
        class="approx"
        [pTooltip]="'Includes ' + estimatedCalls() + ' request(s) estimated locally'"
        >~{{ value() | number }}</span
      >
    } @else {
      {{ value() | number }}
    }
  `,
  styles: `
    .approx {
      cursor: help;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class TokenCountComponent {
  /** Token count. */
  readonly value = input.required<number>();
  /** Requests of the count whose tokens were estimated. */
  readonly estimatedCalls = input(0);
}
