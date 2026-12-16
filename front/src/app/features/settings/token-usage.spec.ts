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
  type UsageEstimate,
  type UsageTotals,
  costLabel,
  formatCost,
  formatEnergy,
} from './token-usage';

const estimate: UsageEstimate = {
  cost_usd: 0,
  unpriced_tokens: 0,
  energy_wh: 0,
  co2_grams: 0,
  water_ml: 0,
};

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

  it('splits days per provider model, most tokens first, filling missing days', () => {
    const series = dailySeries(
      [
        { day: '2026-11-30', provider: 'Claude', model: 'a', estimate, totals: totals(10, 5) },
        { day: '2026-12-01', provider: 'Claude', model: 'b', estimate, totals: totals(40, 0) },
        { day: '2026-12-01', provider: 'Claude', model: 'a', estimate, totals: totals(1, 1) },
      ],
      { firstDay: '2026-11-29', lastDay: '2026-12-01' },
    );
    expect(series.map((entry) => [entry.model, entry.cells.map((cell) => cell.value)])).toEqual([
      ['b', [0, 0, 40]],
      ['a', [0, 15, 2]],
    ]);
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

  it('formats cost and energy', () => {
    expect(formatCost(1.234)).toBe('$1.23');
    expect(formatCost(0.0031)).toBe('$0.0031');
    expect(formatEnergy(12.3)).toBe('12.30 Wh');
    expect(formatEnergy(1200)).toBe('1.20 kWh');
  });

  it('labels partly or fully unpriced costs', () => {
    expect(costLabel({ totals: totals(10, 0), estimate: { ...estimate, cost_usd: 1 } })).toBe(
      '$1.00',
    );
    expect(
      costLabel({ totals: totals(10, 0), estimate: { ...estimate, unpriced_tokens: 10 } }),
    ).toBe('Unknown');
    expect(
      costLabel({
        totals: totals(10, 0),
        estimate: { ...estimate, cost_usd: 1, unpriced_tokens: 4 },
      }),
    ).toBe('≥ $1.00');
  });

  it('charts another metric per day', () => {
    const series = dailySeries(
      [
        {
          day: '2026-12-01',
          provider: 'Claude',
          model: 'a',
          totals: totals(1, 1),
          estimate: { ...estimate, cost_usd: 2 },
        },
      ],
      { firstDay: '2026-12-01', lastDay: '2026-12-01' },
      (entry) => entry.estimate.cost_usd,
    );
    expect(series[0]?.cells[0]?.value).toBe(2);
  });

  it('marks counts holding estimated requests', () => {
    expect(approxMark(2)).toBe('~');
    expect(approxMark(0)).toBe('');
  });
});
