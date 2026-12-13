import { type ComponentFixture, TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import {
  type MeetingDetail,
  type MeetingPdfParts,
  MeetingsApi,
} from '../../core/meetings/meetings.api';
import { NotifyService } from '../../core/notify/notify.service';
import { MeetingPdfDialogComponent } from './pdf-dialog.component';

const MEETING = {
  id: 'm1',
  title: 'Budget',
  created: '2026-03-02T10:00:00',
  segments: [{ start: 0, end: 1, text: 'Hi.', speaker: 'SPEAKER_00' }],
  notes: { summary: 'Cut costs.', todos: '- [ ] policy', notes: ' ' },
} as unknown as MeetingDetail;

describe('MeetingPdfDialogComponent', () => {
  let fixture: ComponentFixture<MeetingPdfDialogComponent>;
  let api: { folders: ReturnType<typeof vi.fn>; savePdf: ReturnType<typeof vi.fn> };
  let host: {
    notes(): readonly string[];
    empty(): boolean;
    toggleNote(key: string, checked: boolean): void;
    overview: { set(value: boolean): void };
    speakers: { set(value: boolean): void };
    save(): Promise<void>;
  };

  beforeEach(async () => {
    api = {
      folders: vi.fn().mockResolvedValue({ folders: ['meetings'], default: 'meetings' }),
      savePdf: vi.fn().mockResolvedValue({ path: '/shared/2026-03-02/meetings/Budget.pdf' }),
    };
    TestBed.configureTestingModule({
      imports: [MeetingPdfDialogComponent],
      providers: [
        { provide: MeetingsApi, useValue: api },
        { provide: NotifyService, useValue: { error: vi.fn() } },
      ],
    });
    fixture = TestBed.createComponent(MeetingPdfDialogComponent);
    fixture.componentRef.setInput('meeting', MEETING);
    fixture.componentRef.setInput('visible', true);
    fixture.detectChanges();
    await fixture.whenStable();
    host = fixture.componentInstance as unknown as typeof host;
  });

  it('chooses every written note when opened', () => {
    expect(host.notes()).toEqual(['summary', 'todos']);
  });

  it('toggles notes and knows when nothing is chosen', () => {
    host.toggleNote('summary', false);
    host.toggleNote('todos', false);
    host.overview.set(false);
    host.speakers.set(false);
    expect(host.empty()).toBe(true);
    host.toggleNote('todos', true);
    expect(host.empty()).toBe(false);
  });

  it('saves to the meeting day and default folder', async () => {
    const saved: string[] = [];
    fixture.componentInstance.saved.subscribe((path) => saved.push(path));
    await host.save();
    const parts = api.savePdf.mock.calls[0]?.[1] as MeetingPdfParts & {
      date: string;
      folder: string;
    };
    expect(parts).toMatchObject({
      date: '2026-03-02',
      folder: 'meetings',
      notes: ['summary', 'todos'],
    });
    expect(saved).toEqual(['/shared/2026-03-02/meetings/Budget.pdf']);
  });
});
