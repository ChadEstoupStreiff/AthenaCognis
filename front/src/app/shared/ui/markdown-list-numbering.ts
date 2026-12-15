import { ensureSyntaxTree, syntaxTree } from '@codemirror/language';
import {
  type ChangeSpec,
  EditorState,
  type Extension,
  Transaction,
  type TransactionSpec,
} from '@codemirror/state';
import type { SyntaxNode } from '@lezer/common';

const PARSE_TIMEOUT_MS = 200;
const MARK_PATTERN = /^(\d+)([.)])$/;

/** Changed span of the new document. */
interface Span {
  readonly from: number;
  readonly to: number;
}

/**
 * Replacements giving the items of one ordered list consecutive numbers from its first one.
 *
 * @param state - Editor state.
 * @param list - `OrderedList` node.
 * @returns Mark replacements, empty when already numbered.
 */
function listChanges(state: EditorState, list: SyntaxNode): ChangeSpec[] {
  const changes: ChangeSpec[] = [];
  let next: number | null = null;
  for (const item of list.getChildren('ListItem')) {
    const mark = item.getChild('ListMark');
    const match = mark === null ? null : MARK_PATTERN.exec(state.sliceDoc(mark.from, mark.to));
    if (mark === null || match === null) {
      continue;
    }
    const [, digits = '', delimiter = '.'] = match;
    next ??= Number(digits);
    const expected = `${String(next)}${delimiter}`;
    if (expected !== match[0]) {
      changes.push({ from: mark.from, to: mark.to, insert: expected });
    }
    next += 1;
  }
  return changes;
}

/**
 * Renumber the ordered lists touching some spans, so their items count up from the first one.
 *
 * @param state - Editor state, its document already changed.
 * @param spans - Changed spans of that document.
 * @returns Mark replacements, in document order.
 */
export function renumberLists(state: EditorState, spans: readonly Span[]): ChangeSpec[] {
  if (spans.length === 0) {
    return [];
  }
  const tree = ensureSyntaxTree(state, state.doc.length, PARSE_TIMEOUT_MS) ?? syntaxTree(state);
  const lists = new Map<number, SyntaxNode>();
  for (const span of spans) {
    tree.iterate({
      from: span.from,
      to: span.to,
      enter: (node) => {
        if (node.name === 'OrderedList') {
          lists.set(node.from, node.node);
        }
      },
    });
  }
  return [...lists.values()].flatMap((list) => listChanges(state, list));
}

/**
 * Changed spans of a transaction, in its new document.
 *
 * @param transaction - Transaction.
 * @returns Spans.
 */
function changedSpans(transaction: Transaction): Span[] {
  const spans: Span[] = [];
  transaction.changes.iterChangedRanges((_fromA, _toA, fromB, toB) => {
    spans.push({ from: fromB, to: toB });
  });
  return spans;
}

/**
 * Keep ordered list numbers consecutive after every local edit (outside syncs are left as is).
 *
 * @returns Extension.
 */
export function listRenumbering(): Extension {
  return EditorState.transactionFilter.of((transaction): TransactionSpec | TransactionSpec[] => {
    if (!transaction.docChanged || transaction.annotation(Transaction.remote) === true) {
      return transaction;
    }
    const changes = renumberLists(transaction.state, changedSpans(transaction));
    return changes.length === 0 ? transaction : [transaction, { changes, sequential: true }];
  });
}
