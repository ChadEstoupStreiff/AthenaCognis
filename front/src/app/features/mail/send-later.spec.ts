import { sendLaterPresets } from './send-later';

describe('sendLaterPresets', () => {
  it('offers the evening, tomorrow and Monday on a Wednesday morning', () => {
    const wednesday = new Date(2026, 11, 2, 10, 30);
    const presets = sendLaterPresets(wednesday);
    expect(presets.map((preset) => preset.label)).toEqual([
      'In 1 hour',
      'This evening 18:00',
      'Tomorrow 08:00',
      'Monday 08:00',
    ]);
    expect(presets[0]?.at).toEqual(new Date(2026, 11, 2, 11, 30));
    expect(presets[3]?.at).toEqual(new Date(2026, 11, 7, 8, 0));
  });

  it('drops the evening when late and Monday when tomorrow is Monday', () => {
    const sundayNight = new Date(2026, 11, 6, 21, 0);
    expect(sendLaterPresets(sundayNight).map((preset) => preset.label)).toEqual([
      'In 1 hour',
      'Tomorrow 08:00',
    ]);
  });

  it('picks the following Monday on a Monday', () => {
    const monday = new Date(2026, 11, 7, 20, 0);
    expect(sendLaterPresets(monday).at(-1)?.at).toEqual(new Date(2026, 11, 14, 8, 0));
  });
});
