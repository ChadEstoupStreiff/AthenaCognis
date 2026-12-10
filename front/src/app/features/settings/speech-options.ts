/** Transcription languages (empty value: detect). */
export const SPEECH_LANGUAGES: readonly { value: string; label: string }[] = [
  { value: '', label: 'Detect automatically' },
  { value: 'en', label: 'English' },
  { value: 'fr', label: 'French' },
  { value: 'de', label: 'German' },
  { value: 'es', label: 'Spanish' },
  { value: 'it', label: 'Italian' },
  { value: 'pt', label: 'Portuguese' },
  { value: 'nl', label: 'Dutch' },
];

/** pyannote pipelines (mirror `back/src/controllers/meetings/models.py`). */
export const SPEAKER_PIPELINES: readonly string[] = [
  'pyannote/speaker-diarization-3.1',
  'pyannote/speaker-diarization-community-1',
];

/** Default pipeline. */
export const DEFAULT_SPEAKER_PIPELINE = 'pyannote/speaker-diarization-3.1';
