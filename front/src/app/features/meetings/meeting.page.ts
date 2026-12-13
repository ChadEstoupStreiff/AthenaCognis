import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  type ElementRef,
  inject,
  input,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { DatePipe, NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ConfirmationService, type MenuItem } from 'primeng/api';
import { TooltipModule } from 'primeng/tooltip';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { MessageModule } from 'primeng/message';
import { SplitButtonModule } from 'primeng/splitbutton';
import { TabsModule } from 'primeng/tabs';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TagModule } from 'primeng/tag';
import { ChatDock } from '../../core/chat/chat-dock';
import { type CaptureMode } from '../../core/meetings/audio-capture';
import { deviceAudioUnsupported, tabAudioUnsupported } from '../../core/meetings/browser-support';
import { ChunkSender } from '../../core/meetings/chunk-sender';
import { MeetingRecorder } from '../../core/meetings/meeting-recorder';
import { type MeetingDetail, MeetingsApi } from '../../core/meetings/meetings.api';
import { NotifyService } from '../../core/notify/notify.service';
import { DataSync } from '../../core/state/data-sync.service';
import { ContactsApi } from '../../core/people/contacts.api';
import { viewerCommands } from '../../shared/files/file-row';
import { meetingAttachment } from '../assistant/context-kinds';
import { writtenKinds } from './note-kinds';
import { NoteViewComponent } from './note-view.component';
import { PassProgressComponent } from './pass-progress.component';
import { ProcessDialogComponent } from './process-dialog.component';
import { PROCESS_STEPS, type ProcessStep } from './process-steps';
import { AudioDeviceDialogComponent } from './audio-device-dialog.component';
import { MeetingVideoComponent } from './meeting-video.component';
import { RecorderBarComponent } from './recorder-bar.component';
import { MeetingPdfDialogComponent } from './pdf-dialog.component';
import { SaveMeetingDialogComponent } from './save-dialog.component';
import { type SpeakerPerson, SpeakerPersonComponent } from './speaker-person.component';
import {
  type Clip,
  TRANSCRIPT_MODES,
  type TranscriptMode,
  TranscriptViewComponent,
} from './transcript-view.component';
import {
  colorSlot,
  displayNames,
  formatClock,
  highlightRefs,
  resolveRefs,
  speakerLabels,
  speakerName,
  STATUS_LOOK,
} from './meeting-view';
import { readPref, writePref } from '../../core/device/device-prefs';

const LIVE_POLL_MS = 2000;
const MODE_STORAGE_KEY = 'meetings.transcript-mode';

/**
 * Transcript view picked last time.
 *
 * @returns Mode, Lines by default.
 */
function storedMode(): TranscriptMode {
  const value = readPref(MODE_STORAGE_KEY);
  return TRANSCRIPT_MODES.find((mode) => mode.value === value)?.value ?? 'lines';
}
const IDLE_POLL_MS = 10000;

/** One meeting: transcript, speakers, player, actions. */
@Component({
  selector: 'ac-meeting-page',
  imports: [
    DatePipe,
    NgTemplateOutlet,
    FormsModule,
    RouterLink,
    ButtonModule,
    InputTextModule,
    MessageModule,
    TabsModule,
    SplitButtonModule,
    ProcessDialogComponent,
    NoteViewComponent,
    PassProgressComponent,
    SelectButtonModule,
    TagModule,
    TooltipModule,
    RecorderBarComponent,
    AudioDeviceDialogComponent,
    MeetingVideoComponent,
    MeetingPdfDialogComponent,
    SaveMeetingDialogComponent,
    SpeakerPersonComponent,
    TranscriptViewComponent,
  ],
  templateUrl: './meeting.page.html',
  styleUrl: './meeting.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MeetingPage {
  protected readonly api = inject(MeetingsApi);
  private readonly router = inject(Router);
  private readonly notify = inject(NotifyService);
  private readonly sync = inject(DataSync);
  private readonly contacts = inject(ContactsApi);
  private readonly confirm = inject(ConfirmationService);
  protected readonly recorder = inject(MeetingRecorder);
  private readonly sender = inject(ChunkSender);
  private readonly chatDock = inject(ChatDock);

  /** Route parameter. */
  readonly id = input.required<string>();

  protected readonly meeting = signal<MeetingDetail | null>(null);
  protected readonly missing = signal(false);
  protected readonly working = signal(false);
  protected readonly saveOpen = signal(false);
  /** PDF dialog shown. */
  protected readonly pdfOpen = signal(false);
  protected readonly position = signal(0);
  protected readonly paused = signal(true);
  /** Span started by a play button; playback stops at its end. */
  protected readonly clip = signal<Clip | null>(null);
  /** The clip whose button shows "pause". */
  protected readonly playingClip = computed(() => (this.paused() ? null : this.clip()));
  protected readonly modes = [...TRANSCRIPT_MODES];
  protected readonly mode = signal<TranscriptMode>(storedMode());
  protected readonly look = STATUS_LOOK;
  protected readonly clock = formatClock;
  protected readonly tabUnsupported = tabAudioUnsupported();
  protected readonly deviceUnsupported = deviceAudioUnsupported();
  protected readonly pickingDevice = signal(false);
  private readonly player = viewChild<ElementRef<HTMLAudioElement>>('player');
  private readonly videoPlayer = viewChild(MeetingVideoComponent);
  private readonly transcript = viewChild<ElementRef<HTMLElement>>('transcript');

  /** This tab records the meeting. */
  protected readonly recordingHere = computed(
    () => this.recorder.active() && this.recorder.meetingId() === this.id(),
  );
  protected readonly status = computed(() => {
    const status = this.meeting()?.status ?? 'processing';
    return status === 'interrupted' && this.recordingHere() ? 'recording' : status;
  });
  protected readonly segments = computed(() => this.meeting()?.segments ?? []);
  protected readonly labels = computed(() => speakerLabels(this.segments()));
  /** Shown speaker names: given by the user, else guessed ("Ada?"). */
  protected readonly names = computed(() => {
    const meeting = this.meeting();
    return meeting === null ? {} : displayNames(meeting.speakers, meeting.speaker_guesses);
  });
  /** AI notes shown: speaker references as bold names in their colors. */
  protected readonly shownNotes = computed(() => {
    const names = this.names();
    const labels = this.labels();
    return Object.fromEntries(
      Object.entries(this.meeting()?.notes ?? {}).map(([kind, text]) => [
        kind,
        highlightRefs(text, names, labels),
      ]),
    );
  });
  /** AI notes with the current speaker names in place of their references (copy, word count). */
  protected readonly notes = computed(() => {
    const names = this.names();
    return Object.fromEntries(
      Object.entries(this.meeting()?.notes ?? {}).map(([kind, text]) => [
        kind,
        resolveRefs(text, names),
      ]),
    );
  });
  /** The player shows once audio is complete on the server. */
  protected readonly playable = computed(() => {
    const meeting = this.meeting();
    const hasAudio = (meeting?.duration ?? 0) > 0 || !!meeting?.library_file;
    return this.status() !== 'recording' && hasAudio;
  });
  /** Already in the library: saved before, or a library file transcribed in place. */
  protected readonly inLibrary = computed(() => {
    const meeting = this.meeting();
    return meeting !== null && (meeting.saved_files.length > 0 || meeting.library_file !== null);
  });
  /** Library file of the meeting: the tagged file itself, else the saved audio. */
  protected readonly libraryPath = computed(() => {
    const meeting = this.meeting();
    return meeting?.library_file ?? meeting?.saved_files[0] ?? null;
  });
  /** Steps dialog shown. */
  protected readonly processOpen = signal(false);
  /** Split button menu: one step, every note, or a pick of several. */
  protected readonly processMenu: MenuItem[] = [
    ...PROCESS_STEPS.filter((step) => step.group === 'audio').map((step) => this.stepItem(step)),
    { separator: true },
    { label: 'All notes', icon: 'pi pi-sparkles', command: () => void this.runSteps(['notes']) },
    ...PROCESS_STEPS.filter((step) => step.group === 'notes').map((step) => this.stepItem(step)),
    { separator: true },
    {
      label: 'Choose steps…',
      icon: 'pi pi-list-check',
      command: (): void => {
        this.processOpen.set(true);
      },
    },
  ];
  /** Tabs of the written notes, in order. */
  protected readonly noteTabs = computed(() => writtenKinds(this.meeting()?.notes ?? {}));
  /** Tab picked by the user. */
  protected readonly tab = signal('transcript');
  /** Picked tab, back to the transcript when its note disappeared (notes rewritten). */
  protected readonly activeTab = computed(() =>
    this.noteTabs().some((kind) => kind.key === this.tab()) ? this.tab() : 'transcript',
  );
  /** Speaker names being edited. */

  /** Load the meeting and poll it while it changes. */
  constructor() {
    effect(() => {
      const id = this.id();
      untracked(() => void this.load(id));
    });
    let timer: ReturnType<typeof setTimeout> | null = null;
    const tick = async (): Promise<void> => {
      await this.load(this.id(), true);
      timer = setTimeout(() => void tick(), this.pollDelay());
    };
    timer = setTimeout(() => void tick(), LIVE_POLL_MS);
    inject(DestroyRef).onDestroy(() => {
      if (timer !== null) {
        clearTimeout(timer);
      }
    });
  }

  /**
   * Delay before the next refresh: fast while live or processing.
   *
   * @returns Milliseconds.
   */
  private pollDelay(): number {
    const status = this.status();
    const busy =
      status === 'recording' || status === 'processing' || !!this.meeting()?.notes_running;
    return busy ? LIVE_POLL_MS : IDLE_POLL_MS;
  }

  /**
   * Load the meeting.
   *
   * @param id - Meeting id.
   * @param quiet - Polling: no toast on failure.
   */
  private async load(id: string, quiet = false): Promise<void> {
    try {
      const meeting = await this.api.get(id, quiet);
      const grew = meeting.segments.length !== this.segments().length;
      this.meeting.set(meeting);
      this.missing.set(false);
      if (grew && this.status() === 'recording') {
        this.scrollToEnd();
      }
    } catch {
      this.missing.set(this.meeting() === null);
    }
  }

  /** Keep the newest live line in view. */
  private scrollToEnd(): void {
    requestAnimationFrame(() => {
      const element = this.transcript()?.nativeElement;
      element?.lastElementChild?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
  }

  /**
   * Display name of a speaker.
   *
   * @param label - Speaker label.
   * @returns Name.
   */
  protected name(label: string | null): string {
    return speakerName(label, this.names());
  }

  /**
   * Color slot of a speaker.
   *
   * @param label - Speaker label.
   * @returns Slot 0–7, -1 when unknown.
   */
  protected colorOf(label: string | null): number {
    return colorSlot(label, this.labels());
  }

  /**
   * Jump the player to a line.
   *
   * @param seconds - Position.
   */
  protected seek(seconds: number): void {
    const audio = this.media();
    if (audio === undefined) {
      return;
    }
    this.clip.set(null);
    audio.currentTime = seconds;
    void audio.play();
  }

  /**
   * Play one line or speaker turn and stop at its end (pause when it already plays).
   *
   * @param span - Span to play.
   */
  protected playClip(span: Clip): void {
    const audio = this.media();
    if (audio === undefined) {
      return;
    }
    const current = this.playingClip();
    if (current !== null && current.start === span.start && current.end === span.end) {
      audio.pause();
      return;
    }
    this.clip.set(span);
    audio.currentTime = span.start;
    void audio.play();
  }

  /**
   * Remember the transcript view.
   *
   * @param mode - View mode.
   */
  protected setMode(mode: TranscriptMode): void {
    this.mode.set(mode);
    writePref(MODE_STORAGE_KEY, mode);
  }

  /**
   * Player of the meeting: the audio element, or the video one.
   *
   * @returns Element, undefined before the player shows.
   */
  private media(): HTMLMediaElement | undefined {
    return this.player()?.nativeElement ?? this.videoPlayer()?.element();
  }

  /**
   * Track the player position.
   *
   * @param event - timeupdate event.
   */
  protected onTime(event: Event): void {
    const audio = event.target as HTMLMediaElement;
    this.position.set(audio.currentTime);
    const clip = this.clip();
    if (clip !== null && audio.currentTime >= clip.end) {
      audio.pause();
      this.clip.set(null);
    }
  }

  /**
   * Rename the meeting.
   *
   * @param title - New title.
   */
  protected async rename(title: string): Promise<void> {
    const meeting = this.meeting();
    if (meeting === null || !title.trim() || title.trim() === meeting.title) {
      return;
    }
    this.meeting.set(await this.api.rename(meeting.id, title.trim()));
  }

  /**
   * Link a speaker to a person (picked or found by name), else name it plainly; empty unnames.
   *
   * @param label - Speaker label.
   * @param person - Choice of the picker.
   */
  protected async linkPerson(label: string, person: SpeakerPerson): Promise<void> {
    const meeting = this.meeting();
    if (meeting === null) {
      return;
    }
    try {
      this.meeting.set(await this.api.linkPerson(meeting.id, label, person));
      this.sync.invalidate('contacts');
    } catch (error) {
      this.notify.error('Cannot name the speaker', error instanceof Error ? error.message : '');
    }
  }

  /**
   * Confirm a person recognized by voice: the link stays and their voice is learned.
   *
   * @param label - Speaker label.
   */
  protected async confirmVoice(label: string): Promise<void> {
    const meeting = this.meeting();
    const contactId = meeting?.speaker_contacts[label];
    if (contactId === undefined) {
      return;
    }
    await this.linkPerson(label, { contact_id: contactId, name: meeting?.speakers[label] ?? '' });
  }

  /**
   * Add a speaker's plain name to People: the server links every speaker of that name to them.
   *
   * @param name - Speaker name.
   */
  protected async createPerson(name: string): Promise<void> {
    try {
      await this.contacts.create({
        name,
        emails: [],
        phone: null,
        company: null,
        role: null,
        description: null,
        notes: '',
        projects: [],
        tags: [],
        files: [],
      });
      await this.load(this.id(), true);
      this.notify.success(`${name} added to People`);
    } catch (error) {
      this.notify.error('Cannot add the person', error instanceof Error ? error.message : '');
    }
  }

  /**
   * Accept a guessed name (linked to the person of that name, if any), or reject it.
   *
   * @param label - Speaker label.
   * @param accept - Keep the guess as the speaker's name.
   */
  protected async answerGuess(label: string, accept: boolean): Promise<void> {
    const guess = this.meeting()?.speaker_guesses[label];
    if (guess === undefined) {
      return;
    }
    await this.linkPerson(label, { contact_id: null, name: accept ? guess.name : '' });
  }

  /**
   * Menu item running one step.
   *
   * @param step - Step.
   * @returns Menu item.
   */
  private stepItem(step: ProcessStep): MenuItem {
    return { label: step.label, icon: step.icon, command: () => void this.runSteps([step.key]) };
  }

  /**
   * Open the library file in the viewer.
   *
   * @param path - Library path.
   */
  protected openFile(path: string): void {
    void this.router.navigate(viewerCommands(path));
  }

  /**
   * Open the assistant on a new conversation with this meeting attached.
   *
   * @param meeting - Shown meeting.
   */
  protected chatAbout(meeting: MeetingDetail): void {
    this.chatDock.chatAbout({
      files: [],
      attachments: [meetingAttachment(meeting.id, meeting.title)],
    });
  }

  /**
   * Continue an interrupted recording.
   *
   * @param mode - Sources.
   * @param deviceId - Input carrying the computer audio ('mic-device' only).
   */
  protected async resume(mode: CaptureMode, deviceId: string | null = null): Promise<void> {
    await this.run(async () => {
      await this.recorder.resume(this.id(), mode, deviceId);
    }, 'Cannot resume recording');
  }

  /** Upload what is left and queue the final pass of an interrupted recording. */
  protected async finish(): Promise<void> {
    await this.run(() => this.recorder.finish(this.id()), 'Cannot stop the meeting');
  }

  /** Run every step again (transcription, speakers, then the notes of Settings). */
  protected async reprocess(): Promise<void> {
    await this.runSteps([]);
  }

  /**
   * Run some steps again.
   *
   * @param steps - Step keys, none for everything.
   */
  protected async runSteps(steps: readonly string[]): Promise<void> {
    this.processOpen.set(false);
    await this.run(async () => {
      this.meeting.set(await this.api.process(this.id(), steps));
    }, 'Cannot process the meeting');
  }

  /** Ask, then delete the meeting. */
  protected remove(): void {
    this.confirm.confirm({
      header: 'Delete meeting',
      message: this.meeting()?.library_file
        ? 'Remove the transcript? The library file is kept, and stays listed while it carries the linked tag.'
        : 'Delete this meeting and its recording? Files saved to the library are kept.',
      icon: 'pi pi-exclamation-triangle',
      acceptButtonProps: { label: 'Delete', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => void this.deleteNow(),
    });
  }

  /** Delete the meeting and its unsent audio. */
  private async deleteNow(): Promise<void> {
    await this.api.delete(this.id());
    await this.sender.discard(this.id());
    await this.router.navigate(['/meetings']);
  }

  /**
   * Report the PDF written to the library.
   *
   * @param path - Library path.
   */
  protected pdfSaved(path: string): void {
    this.pdfOpen.set(false);
    this.notify.success('PDF saved to the library', path.split('/').pop() ?? path);
  }

  /**
   * Refresh after the library save.
   *
   * @param files - Saved paths.
   */
  protected async saved(files: readonly string[]): Promise<void> {
    this.saveOpen.set(false);
    this.notify.success(
      'Saved to the library',
      files.map((file) => file.split('/').pop()).join(', '),
    );
    await this.load(this.id(), true);
  }

  /**
   * Run an action with a busy flag and a toast on failure.
   *
   * @param action - Action.
   * @param failure - Toast title.
   */
  private async run(action: () => Promise<void>, failure: string): Promise<void> {
    this.working.set(true);
    try {
      await action();
      await this.load(this.id(), true);
    } catch (error) {
      this.notify.error(failure, error instanceof Error ? error.message : '');
    } finally {
      this.working.set(false);
    }
  }
}
