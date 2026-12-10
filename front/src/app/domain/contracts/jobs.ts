/** Background job services of the backend. */
export const JOB_SERVICES = [
  'ocr',
  'transcription',
  'summarize',
  'tree',
  'preview',
  'mail-preview',
  'activity-generation',
] as const;

/** Services whose tasks are mail messages (`file` = message id), not files. */
export const MAIL_JOB_SERVICES: ReadonlySet<string> = new Set(['mail-preview']);

/** Services whose tasks carry a display label instead of a file path. */
export const LABELLED_JOB_SERVICES: ReadonlySet<string> = new Set([
  'mail-preview',
  'activity-generation',
]);

/** One background job service. */
export type JobService = (typeof JOB_SERVICES)[number];

/** Human labels of job services. */
export const JOB_SERVICE_LABELS: Readonly<Record<JobService, string>> = {
  ocr: 'OCR & caption',
  transcription: 'Transcription & Diarization',
  summarize: 'Summary',
  tree: 'Section tree',
  preview: 'Preview',
  'mail-preview': 'Mail Preview',
  'activity-generation': 'Activity generation',
};

/** State of one job run. */
export type JobState = 'PENDING' | 'IN_PROGRESS' | 'COMPLETED' | 'FAILED';

/** One job run (`GET /{service}/tasks`). */
export interface JobTask {
  readonly file: string;
  readonly state: JobState;
  readonly added: string;
  readonly completed: string | null;
  readonly result: string | null;
  /** Display name when `file` is not a path (mail subject for Mail Preview). */
  readonly label?: string;
  /** `meeting`: final pass of a meeting in the transcription list (`file` = meeting id). */
  readonly kind?: 'meeting';
}

/** Daemon health. */
export type DaemonHealth = 'RUNNING' | 'DEAD' | 'UNKNOWN';

/** Summary of one job service. */
export interface JobServiceStatus {
  readonly service: JobService;
  readonly health: DaemonHealth;
  readonly running: string | null;
  readonly pending: number;
  readonly failed: number;
}

/** Summary of every job service. */
export interface JobsOverview {
  readonly services: readonly JobServiceStatus[];
  readonly activeCount: number;
}

/** AI operations that can be queued on files. */
export type AiOperation = 'summary' | 'ocr' | 'transcription' | 'preview';

/** Request to run AI operations on files (OCR/transcription run before summaries). */
export interface AiPipelineRequest {
  readonly paths: readonly string[];
  readonly operations: readonly AiOperation[];
}

/** Raw OCR record (`GET /ocr/get/{file}`). */
export interface OcrRecord {
  readonly file: string;
  readonly date: string;
  readonly ocr: string | null;
  readonly blip: string | null;
}

/** One OCR text box in image pixel (or normalized) coordinates. */
export interface OcrBox {
  readonly text: string;
  readonly score: number | null;
  readonly x1: number;
  readonly y1: number;
  readonly x2: number;
  readonly y2: number;
  /** `true` when coordinates are in [0, 1] (scale by image size). */
  readonly normalized: boolean;
}

/** OCR result normalized for display. */
export interface ParsedOcr {
  readonly text: string;
  readonly boxes: readonly OcrBox[];
}

/** How precisely a summary citation was located in its source. */
export type CitationStatus = 'exact' | 'fuzzy' | 'approximate';

/** Highlight rectangle on a PDF page, coordinates 0..1 of the page size. */
export interface CitationRect {
  readonly page: number;
  readonly x0: number;
  readonly y0: number;
  readonly x1: number;
  readonly y1: number;
}

/** Source passage a summary claim cites (`[cN]` marker in `cited_summary`). */
export interface SummaryCitation {
  readonly number: number;
  readonly first_sentence: number;
  readonly last_sentence: number;
  readonly status: CitationStatus;
  /** Cited words, with the text around them. */
  readonly text: string;
  readonly before: string;
  readonly after: string;
  /** 0-based PDF page, null for text sources. */
  readonly page: number | null;
  /** Empty for text sources. */
  readonly rects: readonly CitationRect[];
}

/** Summary record (`GET /summarize/get/{file}`), citations always set once mapped. */
export interface SummaryRecord {
  readonly file: string;
  readonly date: string;
  readonly summary: string;
  readonly keywords: readonly string[];
  /** Summary with `[cN]` citation markers, null when it has no citation. */
  readonly cited_summary: string | null;
  readonly citations: readonly SummaryCitation[];
  /** File changed since the summary: highlights may be off. */
  readonly citations_stale: boolean;
}

/** Summary as served: citation fields are absent on older backends. */
export type BackendSummaryRecord = Omit<
  SummaryRecord,
  'cited_summary' | 'citations' | 'citations_stale'
> &
  Partial<Pick<SummaryRecord, 'cited_summary' | 'citations' | 'citations_stale'>>;

/** Transcription record (`GET /transcription/get/{file}`). */
export interface TranscriptionRecord {
  readonly file: string;
  readonly date: string;
  readonly transcription: string;
}
