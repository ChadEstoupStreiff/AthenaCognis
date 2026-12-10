import { PROCESS_STEPS, stepsToRun } from './process-steps';

describe('meeting process steps', () => {
  it('lists audio steps then one step per note', () => {
    expect(PROCESS_STEPS.slice(0, 3).map((step) => step.key)).toEqual([
      'transcription',
      'speakers',
      'notes:summary',
    ]);
  });

  it('keeps menu order and drops speakers when transcription runs', () => {
    expect(stepsToRun(new Set(['notes:todos', 'speakers']))).toEqual(['speakers', 'notes:todos']);
    expect(stepsToRun(new Set(['speakers', 'transcription']))).toEqual(['transcription']);
    expect(stepsToRun(new Set())).toEqual([]);
  });
});
