import { argumentLines } from './tool-approval.component';

describe('tool approval', () => {
  it('lists call arguments as key: value lines', () => {
    expect(argumentLines({ name: 'log_time', arguments: { hours: 2, title: 'Review' } })).toEqual([
      'hours: 2',
      'title: Review',
    ]);
  });
});
