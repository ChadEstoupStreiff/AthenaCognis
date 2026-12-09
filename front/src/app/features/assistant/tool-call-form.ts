import type {
  AssistantTool,
  AssistantToolParam,
  ChatPendingCall,
  ToolArgumentValue,
} from '@domain/contracts';

/** Argument names whose text is long (shown as a text area). */
const LONG_TEXT_NAMES: ReadonlySet<string> = new Set([
  'body',
  'content',
  'description',
  'message',
  'note',
  'notes',
  'summary',
  'text',
]);
/** List arguments edited one item per line (items may contain commas). */
const LINE_LIST_NAMES: ReadonlySet<string> = new Set(['steps']);
/** Text longer than this is shown as a text area. */
const LONG_TEXT_LENGTH = 60;
const LIST_SEPARATOR = ',';

/** One editable argument of a pending call. */
export interface CallField {
  readonly name: string;
  readonly label: string;
  readonly type: AssistantToolParam['type'];
  readonly description: string;
  readonly required: boolean;
  /** Text shown as a text area; for a list, one item per line. */
  readonly long: boolean;
}

/** Editable values of a call, by argument name. */
export type CallValues = Readonly<Record<string, ToolArgumentValue>>;

/**
 * Words of an identifier, first one capitalized (`create_task` → `Create task`).
 *
 * @param identifier - Snake case name.
 * @returns Readable label.
 */
export function humanize(identifier: string): string {
  const words = identifier.replaceAll('_', ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * Type of an argument the catalog does not declare, from its value.
 *
 * @param value - Raw value.
 * @returns Field type.
 */
function inferredType(value: unknown): AssistantToolParam['type'] {
  if (typeof value === 'boolean') {
    return 'boolean';
  }
  if (typeof value === 'number') {
    return 'number';
  }
  return Array.isArray(value) ? 'string[]' : 'string';
}

/**
 * Read a raw value as a number.
 *
 * @param raw - Value written by the model.
 * @returns Number, `null` when not numeric.
 */
function asNumber(raw: unknown): number | null {
  const parsed = typeof raw === 'number' || typeof raw === 'string' ? Number(raw) : Number.NaN;
  return Number.isFinite(parsed) ? parsed : null;
}

/**
 * Read a raw value as a flag (`"true"`, `"yes"`, `"1"` count as true).
 *
 * @param raw - Value written by the model.
 * @returns Flag.
 */
function asFlag(raw: unknown): boolean {
  return raw === true || (typeof raw === 'string' && ['true', 'yes', '1'].includes(raw));
}

/**
 * Read a raw value as text (structured values as JSON).
 *
 * @param raw - Value written by the model.
 * @returns Text.
 */
function asText(raw: unknown): string {
  return typeof raw === 'string' ? raw : JSON.stringify(raw);
}

/**
 * Read a raw value as a list of texts (a single text is split on commas).
 *
 * @param raw - Value written by the model.
 * @returns Items.
 */
function asList(raw: unknown): string[] {
  if (Array.isArray(raw)) {
    return raw
      .map(asText)
      .map((item) => item.trim())
      .filter((item) => item !== '');
  }
  return parseList(asText(raw));
}

/**
 * Normalize a raw argument to its field type.
 *
 * @param raw - Value written by the model.
 * @param type - Field type.
 * @returns Editable value (`null` when absent).
 */
export function fieldValue(raw: unknown, type: AssistantToolParam['type']): ToolArgumentValue {
  if (raw === undefined || raw === null || raw === '') {
    return type === 'string[]' ? [] : null;
  }
  switch (type) {
    case 'boolean':
      return asFlag(raw);
    case 'integer':
    case 'number':
      return asNumber(raw);
    case 'string[]':
      return asList(raw);
    case 'string':
      return asText(raw);
  }
}

/**
 * Split text with one item per line into trimmed items.
 *
 * @param text - Typed text.
 * @returns Non-empty items.
 */
export function parseLines(text: string): string[] {
  return text
    .split('\n')
    .map((item) => item.trim())
    .filter((item) => item !== '');
}

/**
 * Split comma-separated text into trimmed items.
 *
 * @param text - Typed text.
 * @returns Non-empty items.
 */
export function parseList(text: string): string[] {
  return text
    .split(LIST_SEPARATOR)
    .map((item) => item.trim())
    .filter((item) => item !== '');
}

/**
 * Editable fields of a call: the tool's declared arguments, else the ones the model wrote.
 *
 * @param call - Pending call.
 * @param tool - Its catalog entry, `undefined` when unknown.
 * @returns Fields, in declaration order.
 */
export function callFields(call: ChatPendingCall, tool: AssistantTool | undefined): CallField[] {
  const params: readonly AssistantToolParam[] =
    tool?.params ??
    Object.entries(call.arguments).map(([name, value]) => ({
      name,
      type: inferredType(value),
      description: '',
      required: false,
    }));
  return params.map((param) => {
    const raw = call.arguments[param.name];
    return {
      name: param.name,
      label: humanize(param.name),
      type: param.type,
      description: param.description,
      required: param.required,
      long:
        (param.type === 'string[]' && LINE_LIST_NAMES.has(param.name)) ||
        (param.type === 'string' &&
          (LONG_TEXT_NAMES.has(param.name) ||
            (typeof raw === 'string' && raw.length > LONG_TEXT_LENGTH))),
    };
  });
}

/**
 * Starting values of the fields.
 *
 * @param call - Pending call.
 * @param fields - Its fields.
 * @returns Values by name.
 */
export function initialValues(call: ChatPendingCall, fields: readonly CallField[]): CallValues {
  return Object.fromEntries(
    fields.map((field) => [field.name, fieldValue(call.arguments[field.name], field.type)]),
  );
}

/**
 * Arguments to send when the user changed something.
 *
 * @param call - Pending call.
 * @param fields - Its fields.
 * @param values - Values as edited.
 * @returns Edited arguments, `null` when nothing changed (the call runs as written).
 */
export function changedArguments(
  call: ChatPendingCall,
  fields: readonly CallField[],
  values: CallValues,
): CallValues | null {
  const initial = initialValues(call, fields);
  const changed = fields.some(
    (field) => JSON.stringify(initial[field.name]) !== JSON.stringify(values[field.name]),
  );
  return changed ? values : null;
}

/**
 * Required fields left empty.
 *
 * @param fields - Fields.
 * @param values - Values.
 * @returns Labels of the empty required fields.
 */
export function missingFields(fields: readonly CallField[], values: CallValues): string[] {
  return fields
    .filter((field) => {
      const value = values[field.name];
      return (
        field.required &&
        (value === null || value === '' || (Array.isArray(value) && value.length === 0))
      );
    })
    .map((field) => field.label);
}
