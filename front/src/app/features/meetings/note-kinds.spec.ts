import { writtenKinds } from './note-kinds';

describe('meeting note kinds', () => {
  it('lists written notes in tab order, skipping empty ones', () => {
    expect(writtenKinds({ todos: '- [ ] x', summary: 'S', notes: '  ' }).map((k) => k.key)).toEqual(
      ['summary', 'todos'],
    );
    expect(writtenKinds({})).toEqual([]);
  });
});
