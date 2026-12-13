import { signal } from '@angular/core';
import { type ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { vi } from 'vitest';
import type { ContactSummary } from '@domain/contracts';
import { CatalogStore } from '../../core/catalog/catalog.store';
import {
  type PersonOption,
  personOptions,
  type SpeakerPerson,
  SpeakerPersonComponent,
} from './speaker-person.component';

const PEOPLE = [
  { id: 'a', name: 'Ada Lovelace' },
  { id: 'g', name: 'Grace Hopper' },
] as unknown as ContactSummary[];

describe('personOptions', () => {
  it('lists everyone for an empty search', () => {
    expect(personOptions(PEOPLE, ' ').map((option) => option.contactId)).toEqual(['a', 'g']);
  });

  it('filters by name, case ignored, and offers the typed name as is', () => {
    expect(personOptions(PEOPLE, 'ada')).toEqual([
      { label: 'Ada Lovelace', contactId: 'a', name: 'Ada Lovelace' },
      { label: 'Use “ada” (not in People)', contactId: null, name: 'ada' },
    ]);
  });

  it('offers no typed-name line when someone has that name, case ignored', () => {
    expect(personOptions(PEOPLE, 'grace HOPPER ')).toEqual([
      { label: 'Grace Hopper', contactId: 'g', name: 'Grace Hopper' },
    ]);
  });
});

describe('SpeakerPersonComponent', () => {
  let fixture: ComponentFixture<SpeakerPersonComponent>;
  let sent: SpeakerPerson[];
  let host: {
    search(text: string): void;
    scheduleCommit(): void;
    pick(option: PersonOption): void;
    onModel(value: string): void;
    options(): PersonOption[];
  };

  beforeEach(() => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      imports: [SpeakerPersonComponent],
      providers: [
        provideRouter([]),
        { provide: CatalogStore, useValue: { contactList: signal(PEOPLE) } },
      ],
    });
    fixture = TestBed.createComponent(SpeakerPersonComponent);
    fixture.componentRef.setInput('name', '');
    fixture.componentRef.setInput('placeholder', 'Speaker 1');
    sent = [];
    fixture.componentInstance.chosen.subscribe((person) => sent.push(person));
    host = fixture.componentInstance as unknown as typeof host;
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('gives a new full list on every empty search, so the list opens before typing', () => {
    host.search('');
    const first = host.options();
    host.search('');
    expect(host.options()).toHaveLength(2);
    expect(host.options()).not.toBe(first);
  });

  it('lets a pick that follows the blur win over the half-typed text', () => {
    host.onModel('ad');
    host.scheduleCommit();
    host.pick({ label: 'Ada Lovelace', contactId: 'a', name: 'Ada Lovelace' });
    vi.advanceTimersByTime(1000);
    expect(sent).toEqual([{ contact_id: 'a', name: 'Ada Lovelace' }]);
  });

  it('sends the typed name after a blur without a pick', () => {
    host.onModel('grace hopper');
    host.scheduleCommit();
    expect(sent).toEqual([]);
    vi.advanceTimersByTime(1000);
    expect(sent).toEqual([{ contact_id: 'g', name: 'grace hopper' }]);
  });
});
