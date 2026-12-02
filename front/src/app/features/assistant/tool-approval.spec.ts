import { TestBed } from '@angular/core/testing';
import type { ChatToolDecision } from '@domain/contracts';
import { type Confirmation, ConfirmationService } from 'primeng/api';
import { argumentLines, ToolApprovalComponent } from './tool-approval.component';

const CALLS = [
  { name: 'log_time', arguments: { hours: 2 } },
  { name: 'list_projects', arguments: {} },
];

/**
 * Render the card with two pending calls, recording decisions and confirmations.
 *
 * @returns Emitted decisions, requested confirmations and the auto button.
 */
function renderCard(): {
  decisions: ChatToolDecision[];
  confirmations: Confirmation[];
  autoButton: HTMLButtonElement;
} {
  const confirmations: Confirmation[] = [];
  const confirm = {
    confirm: (confirmation: Confirmation) => {
      confirmations.push(confirmation);
      return confirm;
    },
  };
  TestBed.configureTestingModule({
    providers: [{ provide: ConfirmationService, useValue: confirm }],
  });
  const fixture = TestBed.createComponent(ToolApprovalComponent);
  fixture.componentRef.setInput('calls', CALLS);
  const decisions: ChatToolDecision[] = [];
  fixture.componentInstance.decide.subscribe((decision) => decisions.push(decision));
  fixture.detectChanges();
  const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
  const autoButton = buttons.find((button) =>
    button.textContent.includes('Auto until end of message'),
  );
  if (autoButton === undefined) {
    throw new Error('Auto button missing');
  }
  return { decisions, confirmations, autoButton };
}

describe('tool approval', () => {
  it('lists call arguments as key: value lines', () => {
    expect(argumentLines({ name: 'log_time', arguments: { hours: 2, title: 'Review' } })).toEqual([
      'hours: 2',
      'title: Review',
    ]);
  });

  it('asks for confirmation before running the rest of the answer automatically', () => {
    const { decisions, confirmations, autoButton } = renderCard();

    autoButton.click();
    expect(confirmations.length).toBe(1);
    expect(decisions).toEqual([]);

    confirmations[0]?.accept?.();
    expect(decisions).toEqual([{ approved: [true, true], autoApproveRest: true }]);
  });

  it('sends nothing when the confirmation is cancelled', () => {
    const { decisions, confirmations, autoButton } = renderCard();

    autoButton.click();
    confirmations[0]?.reject?.();
    expect(decisions).toEqual([]);
  });
});
