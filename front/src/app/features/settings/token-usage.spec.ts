import {
  approxMark,
  compactTokens,
  customPeriod,
  rangePeriod,
  dailySeries,
  featureName,
  periodDays,
  presetPeriod,
  providerName,
  providerSlots,
  sharePercent,
  usageByProvider,
  type UsageTotals,
} from './token-usage';

const totals = (input: number, output: number): UsageTotals => ({
  input_tokens: input,
  output_tokens: output,
  calls: 1,
  estimated_calls: 0,
});

describe('Token usage', () => {
  const today = new Date(2026, 11, 2);

  it('gives the period of each preset', () => {
    expect(presetPeriod('today', today)).toEqual({ firstDay: '2026-12-02', lastDay: '2026-12-02' });
    expect(presetPeriod('week', today).firstDay).toBe('2026-11-26');
    expect(presetPeriod('month', today).firstDay).toBe('2026-12-01');
    expect(presetPeriod('days30', today).firstDay).toBe('2026-11-03');
  });

  it('lists every day of a period', () => {
    expect(periodDays({ firstDay: '2026-11-29', lastDay: '2026-12-01' })).toEqual([
      '2026-11-29',
      '2026-11-30',
      '2026-12-01',
    ]);
  });

  it('names providers and features', () => {
    expect(providerName('llama')).toBe('Ollama (local)');
    expect(providerName('My vLLM')).toBe('My vLLM');
    expect(featureName('chat')).toBe('Assistant');
    expect(featureName('unknown')).toBe('unknown');
  });

  it('shortens token counts', () => {
    expect(compactTokens(950)).toBe('950');
    expect(compactTokens(12_340)).toBe('12.3k');
    expect(compactTokens(4_100_000)).toBe('4.1M');
  });

  it('fills missing days with zero', () => {
    const series = dailySeries([{ day: '2026-11-30', provider: 'Claude', totals: totals(10, 5) }], {
      firstDay: '2026-11-29',
      lastDay: '2026-12-01',
    });
    expect(series.providers.get('Claude')?.map((cell) => cell.tokens)).toEqual([0, 15, 0]);
  });

  it('keeps built-in colors fixed and folds extra custom providers', () => {
    const slots = providerSlots(['Claude', 'zeta', 'alpha']);
    expect(slots.get('Claude')).toBe(4);
    expect(slots.get('alpha')).toBe(7);
    expect(slots.get('zeta')).toBe(-1);
  });

  it('totals the models of each provider, most tokens first', () => {
    const rows = usageByProvider([
      { provider: 'Claude', model: 'a', totals: totals(1, 1) },
      { provider: 'Gemini', model: 'b', totals: totals(5, 5) },
      { provider: 'Claude', model: 'c', totals: totals(2, 3) },
    ]);
    expect(rows.map((row) => [row.provider, row.models, row.totals.input_tokens])).toEqual([
      ['Gemini', 1, 5],
      ['Claude', 2, 3],
    ]);
    expect(rows[1]?.totals.calls).toBe(2);
  });

  it('gives shares in percent', () => {
    expect(sharePercent(1, 3)).toBe('33.3%');
    expect(sharePercent(0, 0)).toBe('0%');
  });

  it('orders the picked custom days and waits for both', () => {
    const later = new Date(2026, 10, 20);
    const earlier = new Date(2026, 10, 3);
    expect(customPeriod([later, earlier])).toEqual({
      firstDay: '2026-11-03',
      lastDay: '2026-11-20',
    });
    expect(customPeriod([earlier, null])).toBeNull();
    expect(rangePeriod('custom', [], today)).toBeNull();
    expect(rangePeriod('today', [], today)?.firstDay).toBe('2026-12-02');
  });

  it('marks counts holding estimated requests', () => {
    expect(approxMark(2)).toBe('~');
    expect(approxMark(0)).toBe('');
  });
});
