/** Browser names, most specific first (Edge and Opera also say Chrome, Chrome says Safari). */
const BROWSERS: readonly (readonly [RegExp, string])[] = [
  [/Edg(e|A|iOS)?\//, 'Edge'],
  [/OPR\/|Opera/, 'Opera'],
  [/Firefox\/|FxiOS\//, 'Firefox'],
  [/Chrome\/|CriOS\//, 'Chrome'],
  [/Safari\//, 'Safari'],
];

/** Systems, most specific first (iPadOS and Android also mention other systems). */
const SYSTEMS: readonly (readonly [RegExp, string])[] = [
  [/iPhone/, 'iPhone'],
  [/iPad/, 'iPad'],
  [/Android/, 'Android'],
  [/Windows/, 'Windows'],
  [/Mac OS X|Macintosh/, 'macOS'],
  [/CrOS/, 'ChromeOS'],
  [/Linux/, 'Linux'],
];

/**
 * First label whose pattern matches.
 *
 * @param userAgent - User-Agent header.
 * @param table - Patterns and labels.
 * @returns Label or null.
 */
function firstMatch(
  userAgent: string,
  table: readonly (readonly [RegExp, string])[],
): string | null {
  return table.find(([pattern]) => pattern.test(userAgent))?.[1] ?? null;
}

/**
 * Short device name from a User-Agent, e.g. "Firefox on macOS".
 *
 * @param userAgent - User-Agent header.
 * @returns Readable label.
 */
export function deviceLabel(userAgent: string): string {
  const browser = firstMatch(userAgent, BROWSERS);
  const system = firstMatch(userAgent, SYSTEMS);
  if (browser !== null && system !== null) {
    return `${browser} on ${system}`;
  }
  return browser ?? system ?? 'Unknown device';
}
