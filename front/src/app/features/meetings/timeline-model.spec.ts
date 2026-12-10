import { columnPeaks, tickStep, zoomIndex, zoomLabel } from './timeline-model';

describe('meeting timeline model', () => {
  it('maps zoom levels to slider steps and labels', () => {
    expect(zoomIndex(300)).toBe(3);
    expect(zoomIndex(400)).toBe(3);
    expect(zoomLabel(30)).toBe('30 s');
    expect(zoomLabel(300)).toBe('5 min');
    expect(zoomLabel(3600)).toBe('1 h');
  });

  it('spaces ruler ticks for readability', () => {
    expect(tickStep(100)).toBe(1);
    expect(tickStep(5)).toBe(30);
    expect(tickStep(0.001)).toBe(3600);
  });

  it('keeps the loudest peak under each pixel', () => {
    const peaks = [0.1, 0.5, 0.2, 0.9, 0.3];
    expect(columnPeaks(peaks, 10, { start: 0, secondsPerPixel: 0.2 }, 3)).toEqual([0.5, 0.9, 0.3]);
    expect(columnPeaks(peaks, 10, { start: 0.4, secondsPerPixel: 0.05 }, 3)).toEqual([0.3, 0.3, 0]);
  });
});
