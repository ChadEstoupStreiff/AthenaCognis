import { calendarsOf, NEW_CALENDAR, removeCalendar, updateCalendar } from './agenda-calendars';

const WORK = {
  name: 'Work',
  link: 'https://a.org/w.ics',
  skip_all_day: true,
  share_people: false,
};

describe('calendarsOf', () => {
  it('reads entries, filling missing fields with defaults', () => {
    expect(calendarsOf([WORK, { link: 'https://b.org/x' }, 'junk', null, ['x']])).toEqual([
      WORK,
      { ...NEW_CALENDAR, link: 'https://b.org/x' },
    ]);
  });

  it('is empty when the value is not a list', () => {
    expect(calendarsOf(undefined)).toEqual([]);
    expect(calendarsOf('https://a.org/w.ics')).toEqual([]);
  });
});

describe('updateCalendar / removeCalendar', () => {
  it('changes or drops only the calendar at the index', () => {
    const list = [WORK, NEW_CALENDAR];
    expect(updateCalendar(list, 1, { name: 'Home' })).toEqual([
      WORK,
      { ...NEW_CALENDAR, name: 'Home' },
    ]);
    expect(removeCalendar(list, 0)).toEqual([NEW_CALENDAR]);
    expect(list).toEqual([WORK, NEW_CALENDAR]);
  });
});
