import { TestBed } from '@angular/core/testing';
import type { ChatToolDecision } from '@domain/contracts';
import { type Confirmation, ConfirmationService } from 'primeng/api';
import { ToolApprovalComponent } from './tool-approval.component';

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

  it('sends the arguments the user edited', async () => {
    TestBed.configureTestingModule({
      providers: [{ provide: ConfirmationService, useValue: { confirm: () => undefined } }],
    });
    const fixture = TestBed.createComponent(ToolApprovalComponent);
    fixture.componentRef.setInput('calls', [{ name: 'log_time', arguments: { title: 'Review' } }]);
    const decisions: ChatToolDecision[] = [];
    fixture.componentInstance.decide.subscribe((decision) => decisions.push(decision));
    fixture.detectChanges();
    await fixture.whenStable();
    const root = fixture.nativeElement as HTMLElement;
    const input = root.querySelector<HTMLInputElement>('input[aria-label="Title"]');
    if (input === null) {
      throw new Error('Title field missing');
    }
    input.value = 'Code review';
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    const run = [...root.querySelectorAll('button')].find((button) =>
      button.textContent.includes('Run 1 of 1'),
    );
    run?.click();
    expect(decisions).toEqual([
      { approved: [true], autoApproveRest: false, arguments: [{ title: 'Code review' }] },
    ]);
  });

  it('says why a call runs only with approval', () => {
    TestBed.configureTestingModule({
      providers: [{ provide: ConfirmationService, useValue: { confirm: () => undefined } }],
    });
    const fixture = TestBed.createComponent(ToolApprovalComponent);
    fixture.componentRef.setInput('calls', [
      {
        name: 'create_task',
        arguments: {},
        reason: 'Asked because the assistant read outside content first',
      },
    ]);
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).querySelector('.reason')?.textContent).toContain(
      'read outside content',
    );
  });
});
