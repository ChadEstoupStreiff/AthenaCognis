import type { AssistantTool } from '@domain/contracts';
import {
  callFields,
  changedArguments,
  fieldValue,
  humanize,
  initialValues,
  missingFields,
  parseLines,
} from './tool-call-form';

const CREATE_TASK: AssistantTool = {
  name: 'create_task',
  description: 'Create a task.',
  writes: true,
  group: 'projects',
  enabled: true,
  params: [
    { name: 'title', type: 'string', description: 'Title', required: true },
    { name: 'description', type: 'string', description: 'Details', required: false },
    { name: 'hours', type: 'number', description: 'Estimate', required: false },
    { name: 'tags', type: 'string[]', description: 'Tags', required: false },
    { name: 'urgent', type: 'boolean', description: 'Urgent', required: false },
  ],
};
const CALL = { name: 'create_task', arguments: { title: 'Review', hours: '2', tags: 'a, b' } };

describe('tool call form', () => {
  it('labels identifiers', () => {
    expect(humanize('create_task')).toBe('Create task');
    expect(humanize('due_date')).toBe('Due date');
  });

  it('lists declared arguments, the omitted optional ones included', () => {
    const fields = callFields(CALL, CREATE_TASK);
    expect(fields.map((field) => field.name)).toEqual([
      'title',
      'description',
      'hours',
      'tags',
      'urgent',
    ]);
    expect(fields.find((field) => field.name === 'description')?.long).toBe(true);
    expect(fields.find((field) => field.name === 'title')?.long).toBe(false);
  });

  it('falls back to the written arguments for an unknown tool', () => {
    const fields = callFields({ name: 'x', arguments: { done: true, count: 3 } }, undefined);
    expect(fields.map((field) => [field.name, field.type])).toEqual([
      ['done', 'boolean'],
      ['count', 'number'],
    ]);
  });

  it('normalizes values to their field type', () => {
    expect(fieldValue('2', 'number')).toBe(2);
    expect(fieldValue('a, b', 'string[]')).toEqual(['a', 'b']);
    expect(fieldValue(undefined, 'string[]')).toEqual([]);
    expect(fieldValue('true', 'boolean')).toBe(true);
    expect(fieldValue({ a: 1 }, 'string')).toBe('{"a":1}');
  });

  it('sends arguments only when the user changed something', () => {
    const fields = callFields(CALL, CREATE_TASK);
    const initial = initialValues(CALL, fields);
    expect(changedArguments(CALL, fields, initial)).toBeNull();
    const edited = { ...initial, title: 'Review PR' };
    expect(changedArguments(CALL, fields, edited)).toEqual(edited);
  });

  it('reports empty required fields', () => {
    const fields = callFields(CALL, CREATE_TASK);
    expect(missingFields(fields, { ...initialValues(CALL, fields), title: '' })).toEqual(['Title']);
  });

  it('keeps list items with commas and edits plan steps one per line', () => {
    expect(fieldValue(['Find a, b', 'Sum'], 'string[]')).toEqual(['Find a, b', 'Sum']);
    expect(parseLines('Find a, b\n\n  Sum ')).toEqual(['Find a, b', 'Sum']);
    const plan = {
      name: 'set_plan',
      description: '',
      writes: false,
      group: 'conversation' as const,
      enabled: true,
      params: [{ name: 'steps', type: 'string[]' as const, description: '', required: true }],
    };
    expect(callFields({ name: 'set_plan', arguments: { steps: ['A'] } }, plan)[0]?.long).toBe(true);
  });
});
