import { HttpClient, HttpContext } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClient, backendUrl } from '../api/api-client';
import { SILENT_ERRORS } from '../api/api-error';

/** Parts of a meeting put in its PDF. */
export interface MeetingPdfParts {
  /** Title, date, length, people. */
  readonly overview: boolean;
  /** Speaking time table. */
  readonly speakers: boolean;
  /** AI note kinds. */
  readonly notes: readonly string[];
  readonly transcript: boolean;
  /** Times in the transcript. */
  readonly timestamps: boolean;
}

/** Meeting state as stored or derived by the backend. */
export type MeetingStatus = 'new' | 'recording' | 'interrupted' | 'processing' | 'ready' | 'failed';

/** Where the audio came from (`library`: a library file carrying the linked tag). */
export type MeetingSource = 'live' | 'upload' | 'library';

/** One transcript line. */
export interface MeetingSegment {
  readonly start: number;
  readonly end: number;
  readonly text: string;
  readonly speaker: string | null;
}

/** Speaker name guessed from what was said. */
export interface SpeakerGuess {
  readonly name: string;
  /** Quote proving it. */
  readonly evidence: string;
}

/** Meeting as listed. */
export interface MeetingSummary {
  readonly id: string;
  readonly title: string;
  readonly created: string;
  readonly source: MeetingSource;
  readonly status: MeetingStatus;
  readonly duration: number;
  readonly saved: boolean;
  /** Library file of a `library` meeting. */
  readonly library_file: string | null;
}

/** Meeting as shown on its page. */
export interface MeetingDetail extends Omit<MeetingSummary, 'saved'> {
  readonly language: string | null;
  readonly original_name: string | null;
  /** `video` when the uploaded or library file carries a picture. */
  readonly media: 'audio' | 'video';
  readonly next_chunk: number;
  /** Lines come from live transcription (final pass not done yet). */
  readonly live: boolean;
  readonly segments: readonly MeetingSegment[];
  /** Words heard but not confirmed yet. */
  readonly tentative: string;
  readonly speakers: Readonly<Record<string, string>>;
  /** Names guessed from the transcript, shown "Ada?" until the user names the speaker. */
  readonly speaker_guesses: Readonly<Record<string, SpeakerGuess>>;
  /** People linked to speakers (`speakers` then holds their current names). */
  readonly speaker_contacts: Readonly<Record<string, string>>;
  /** People linked because the voice matched, not confirmed yet: similarity per label. */
  readonly speaker_matches: Readonly<Record<string, number>>;
  readonly saved_files: readonly string[];
  readonly error: string | null;
  readonly task_running: boolean;
  /** Final pass progress, `null` when not running or not started yet. */
  readonly progress: PassProgress | null;
  /** AI notes by kind (`summary`, `notes`, `speakers`, `todos`, `decisions`, `questions`). */
  readonly notes: Readonly<Record<string, string>>;
  readonly notes_running: boolean;
  readonly notes_progress: PassProgress | null;
  /** Why the last notes run failed, `null` when it did not. */
  readonly notes_error: string | null;
}

/** Where a running final pass stands. */
export interface PassProgress {
  readonly stage: string;
  /** 0–1, `null` while the stage has no measurable size. */
  readonly fraction: number | null;
  /** Seconds left in this stage, `null` until it can be estimated. */
  readonly eta_seconds: number | null;
  /** Stage number (from 1) and stage count, `null` when unplanned. */
  readonly step: number | null;
  readonly steps: number | null;
  /** Every stage label in order, `null` when unplanned. */
  readonly plan: readonly string[] | null;
}

/** Answer to an uploaded chunk. */
export interface ChunkAck {
  readonly sequence: number;
  readonly duplicate: boolean;
  readonly next_chunk: number;
}

/** Library save request. */
export interface MeetingSaveRequest {
  readonly title: string;
  /** `YYYY-MM-DD`. */
  readonly date: string;
  readonly folder: string;
  readonly projects: readonly string[];
  readonly tags: readonly string[];
}

/** Model stored in the Hugging Face cache. */
export interface CachedModel {
  readonly repo: string;
  readonly size: number;
  readonly files: number;
  readonly last_modified: number;
}

/** Progress of the last model download. */
export interface FetchState {
  readonly running: boolean;
  readonly step: string;
  readonly error: string | null;
  readonly finished: string | null;
}

/** Model admin state of Settings › Meetings. */
export interface MeetingModels {
  readonly whisper_models: readonly string[];
  readonly pyannote_models: readonly string[];
  readonly terms_pages: readonly string[];
  readonly cached: readonly CachedModel[];
  readonly fetch: FetchState;
  readonly gpu: boolean;
}

/** Access of the token to one gated repository. */
export interface RepoAccess {
  readonly repo: string;
  readonly url: string;
  readonly ok: boolean;
  readonly message: string;
}

/** Token check result (`user` null: token refused). */
export interface TokenCheck {
  readonly user: string | null;
  readonly access: readonly RepoAccess[];
}

/**
 * URL of a meeting endpoint.
 *
 * @param id - Meeting id.
 * @param rest - Path after the id.
 * @returns Proxied URL.
 */
function meetingUrl(id: string, rest = ''): string {
  return backendUrl(`/meetings/${encodeURIComponent(id)}${rest}`);
}

/** Meetings backend: recordings, uploads, transcripts, library save, models. */
@Injectable({ providedIn: 'root' })
export class MeetingsApi {
  private readonly api = inject(ApiClient);
  private readonly http = inject(HttpClient);

  /**
   * List meetings, newest first.
   *
   * @returns Meetings.
   */
  list(): Promise<MeetingSummary[]> {
    return this.api.get<MeetingSummary[]>(backendUrl('/meetings'));
  }

  /**
   * Meeting of a library file carrying the meeting tag (created when missing).
   *
   * @param path - Library path.
   * @returns Meeting id, null when the file lacks the tag or is no audio or video.
   */
  async forFile(path: string): Promise<string | null> {
    const url = `${backendUrl('/meetings/by-file')}?path=${encodeURIComponent(path)}`;
    const answer = await this.api.get<{ id: string | null }>(url, { silent: true });
    return answer.id;
  }

  /**
   * Get a meeting.
   *
   * @param id - Meeting id.
   * @param silent - Skip the error toast (polling).
   * @returns Meeting.
   */
  get(id: string, silent = false): Promise<MeetingDetail> {
    return this.api.get<MeetingDetail>(meetingUrl(id), { silent });
  }

  /**
   * Start a live meeting.
   *
   * @returns New meeting.
   */
  create(): Promise<MeetingDetail> {
    return this.api.post<MeetingDetail>(backendUrl('/meetings'), {});
  }

  /**
   * Create a meeting from an audio or video file.
   *
   * @param file - File.
   * @returns New meeting.
   */
  upload(file: File): Promise<MeetingDetail> {
    const form = new FormData();
    form.append('file', file, file.name);
    return this.api.post<MeetingDetail>(backendUrl('/meetings/upload'), form);
  }

  /**
   * Send one chunk of 16 kHz mono 16-bit PCM (no toast: the sender retries).
   *
   * @param id - Meeting id.
   * @param sequence - Chunk number.
   * @param data - PCM bytes.
   * @returns Acknowledgement.
   */
  sendChunk(id: string, sequence: number, data: ArrayBuffer): Promise<ChunkAck> {
    return firstValueFrom(
      this.http.put<ChunkAck>(meetingUrl(id, `/chunks/${sequence}`), new Blob([data]), {
        headers: { 'Content-Type': 'application/octet-stream' },
        context: new HttpContext().set(SILENT_ERRORS, true),
      }),
    );
  }

  /**
   * End a recording and queue its final pass.
   *
   * @param id - Meeting id.
   * @returns Meeting.
   */
  stop(id: string): Promise<MeetingDetail> {
    return this.api.post<MeetingDetail>(meetingUrl(id, '/stop'));
  }

  /**
   * Continue an interrupted recording.
   *
   * @param id - Meeting id.
   * @returns Meeting (`next_chunk` = where to continue).
   */
  resume(id: string): Promise<MeetingDetail> {
    return this.api.post<MeetingDetail>(meetingUrl(id, '/resume'));
  }

  /**
   * Transcribe every tagged library file not transcribed yet.
   *
   * @returns Number of meetings queued.
   */
  async processNew(): Promise<number> {
    const result = await this.api.post<{ queued: number }>(backendUrl('/meetings/process-new'));
    return result.queued;
  }

  /**
   * Run steps again: `transcription`, `speakers`, `notes` or `notes:<kind>` (none: everything).
   *
   * @param id - Meeting id.
   * @param steps - Steps to run.
   * @returns Meeting.
   */
  process(id: string, steps: readonly string[] = []): Promise<MeetingDetail> {
    return this.api.post<MeetingDetail>(meetingUrl(id, '/process'), { steps });
  }

  /**
   * Rename a meeting.
   *
   * @param id - Meeting id.
   * @param title - New title.
   * @returns Meeting.
   */
  rename(id: string, title: string): Promise<MeetingDetail> {
    return this.api.patch<MeetingDetail>(meetingUrl(id), { title });
  }

  /**
   * Link a speaker to a person of People, or name it without one (a typed name nobody has).
   *
   * @param id - Meeting id.
   * @param label - Speaker label.
   * @param person - Person picked (`contact_id`) or name typed; both empty unlinks.
   * @param person.contact_id - Person picked.
   * @param person.name - Name typed.
   * @returns Meeting.
   */
  linkPerson(
    id: string,
    label: string,
    person: { readonly contact_id: string | null; readonly name: string },
  ): Promise<MeetingDetail> {
    return this.api.put<MeetingDetail>(
      meetingUrl(id, `/speakers/${encodeURIComponent(label)}/person`),
      person,
    );
  }

  /**
   * Delete a meeting (library copies stay).
   *
   * @param id - Meeting id.
   */
  async delete(id: string): Promise<void> {
    await this.api.delete(meetingUrl(id));
  }

  /**
   * Save the audio and the Markdown transcript to the library.
   *
   * @param id - Meeting id.
   * @param request - Title, date, folder, projects, tags.
   * @returns Library paths.
   */
  async save(id: string, request: MeetingSaveRequest): Promise<string[]> {
    const result = await this.api.post<{ files: string[] }>(meetingUrl(id, '/save'), request);
    return result.files;
  }

  /**
   * URL of the meeting audio (byte ranges supported).
   *
   * @param id - Meeting id.
   * @returns URL.
   */
  audioUrl(id: string): string {
    return meetingUrl(id, '/audio');
  }

  /**
   * Waveform of the meeting audio.
   *
   * @param id - Meeting id.
   * @returns Peaks in [0, 1] and how many per second.
   */
  peaks(id: string): Promise<{ per_second: number; peaks: number[] }> {
    return this.api.get<{ per_second: number; peaks: number[] }>(meetingUrl(id, '/peaks'), {
      silent: true,
    });
  }

  /**
   * PDF of a meeting with the parts chosen.
   *
   * @param id - Meeting id.
   * @param parts - Parts to include.
   * @returns PDF file.
   */
  pdf(id: string, parts: MeetingPdfParts): Promise<Blob> {
    return firstValueFrom(this.http.post(meetingUrl(id, '/pdf'), parts, { responseType: 'blob' }));
  }

  /**
   * Write the PDF of a meeting to the library.
   *
   * @param id - Meeting id.
   * @param parts - Parts to include, day and folder.
   * @returns Library path.
   */
  savePdf(
    id: string,
    parts: MeetingPdfParts & { readonly date: string; readonly folder: string },
  ): Promise<{ path: string }> {
    return this.api.post<{ path: string }>(meetingUrl(id, '/pdf/save'), parts);
  }

  /**
   * Library folders and the default folder of meetings.
   *
   * @returns Folders.
   */
  folders(): Promise<{ folders: string[]; default: string }> {
    return this.api.get<{ folders: string[]; default: string }>(backendUrl('/meetings/folders'));
  }

  /**
   * Model admin state.
   *
   * @returns State.
   */
  models(): Promise<MeetingModels> {
    return this.api.get<MeetingModels>(backendUrl('/meetings/models'));
  }

  /**
   * Check a Hugging Face token.
   *
   * @param token - Token (empty: the stored one).
   * @param pipeline - Pipeline to check.
   * @returns Result.
   */
  checkToken(token: string, pipeline: string): Promise<TokenCheck> {
    return this.api.post<TokenCheck>(backendUrl('/meetings/models/check'), {
      token: token || null,
      pipeline,
    });
  }

  /**
   * Download the configured models in the background.
   *
   * @returns Whether a download started.
   */
  refetch(): Promise<{ started: boolean }> {
    return this.api.post<{ started: boolean }>(backendUrl('/meetings/models/refetch'));
  }
}
