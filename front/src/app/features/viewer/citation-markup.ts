import type { SummaryCitation } from '@domain/contracts';

const MARKER = /\[c(\d+)\]/g;

/**
 * Replace the `[cN]` markers of a summary with clickable citation chips.
 *
 * Markers without a matching citation are dropped.
 *
 * @param markdown - Summary with markers.
 * @param citations - Citations of the summary.
 * @returns Markdown with inline chip HTML (kept by the sanitizer).
 */
export function citationMarkup(markdown: string, citations: readonly SummaryCitation[]): string {
  const byNumber = new Map(citations.map((citation) => [citation.number, citation]));
  return markdown.replace(MARKER, (_marker, digits: string) => {
    const citation = byNumber.get(Number(digits));
    if (citation === undefined) {
      return '';
    }
    const label = `Source ${citation.number}, ${citation.status} match`;
    return `<sup class="ac-cite ${citation.status}" data-cite="${citation.number}" role="button" tabindex="0" aria-label="${label}">${citation.number}</sup>`;
  });
}

/**
 * Citation number of a clicked chip.
 *
 * @param target - Event target.
 * @returns Number, or null when the target is not a chip.
 */
export function citationNumberOf(target: EventTarget | null): number | null {
  const chip = target instanceof Element ? target.closest<HTMLElement>('[data-cite]') : null;
  const value = Number(chip?.dataset['cite']);
  return chip === null || !Number.isInteger(value) ? null : value;
}
