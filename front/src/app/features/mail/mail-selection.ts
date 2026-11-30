/**
 * Copy of a set with one id added or removed.
 *
 * @param set - Current ids.
 * @param id - Id to flip.
 * @returns New set.
 */
export function toggled(set: ReadonlySet<string>, id: string): ReadonlySet<string> {
  const next = new Set(set);
  if (!next.delete(id)) {
    next.add(id);
  }
  return next;
}

/**
 * Add every listed id between two positions (both included, in any order).
 *
 * @param set - Current ids.
 * @param ids - Listed ids, in list order.
 * @param from - Position clicked first.
 * @param to - Position shift-clicked.
 * @returns New set.
 */
export function withRange(
  set: ReadonlySet<string>,
  ids: readonly string[],
  from: number,
  to: number,
): ReadonlySet<string> {
  const [start, end] = from <= to ? [from, to] : [to, from];
  return new Set([...set, ...ids.slice(start, end + 1)]);
}

/**
 * Keep only ids still listed (the same set when nothing left the list).
 *
 * @param set - Current ids.
 * @param ids - Listed ids.
 * @returns Pruned set.
 */
export function pruned(set: ReadonlySet<string>, ids: readonly string[]): ReadonlySet<string> {
  const listed = new Set(ids);
  const kept = [...set].filter((id) => listed.has(id));
  return kept.length === set.size ? set : new Set(kept);
}
