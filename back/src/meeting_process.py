"""Final pass of a meeting, run in a subprocess: full transcription, diarization, JSON on stdout.

Usage: meeting_process.py <audio> <whisper model> <language or ""> <pyannote pipeline or "">
An empty pipeline skips speaker detection. The Hugging Face token comes from the HF_TOKEN
environment variable (empty: no speakers).
"""

import json
import logging
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Optional

from tqdm import tqdm

from controllers.meetings import models
from controllers.meetings.audio_store import SAMPLE_RATE
from controllers.meetings.progress import ProgressFile
from controllers.meetings.transcript import Turn, Word, build_segments
from controllers.meetings.voiceprints import Vector, speaker_voices

logger = logging.getLogger(__name__)

TOKEN_ENV = "HF_TOKEN"
EXPECTED_ARGUMENTS = 5
NO_TOKEN_WARNING = "No Hugging Face token: speakers were not detected."
SECONDS_FORMAT = "{l_bar}{bar}| {n:.0f}/{total:.0f} s [{elapsed}<{remaining}]"
READING = "Reading the audio"
LOADING_SPEECH = "Loading the speech model"
TRANSCRIBING = "Transcribing"
LOADING_SPEAKERS = "Loading the speaker model"
VOICES = "Learning voices"
SAVING = "Saving"
# pyannote steps, as shown on the meeting page.
STEP_LABELS: Dict[str, str] = {
    "segmentation": "finding speech",
    "speaker_counting": "counting speakers",
    "embeddings": "comparing voices",
    "discrete_diarization": "assigning turns",
}


def speaker_stage(step_name: str) -> str:
    """
    Label a pyannote step

    Args:
        step_name (str): pyannote step
    Returns:
        str: "Detecting speakers: <step>"
    """
    return f"Detecting speakers: {STEP_LABELS.get(step_name, step_name.replace('_', ' '))}"


def plan_of(with_speakers: bool, with_transcription: bool = True) -> List[str]:
    """
    List the stages of a pass, to number them "step X of Y"

    Args:
        with_speakers (bool): speaker detection runs
        with_transcription (bool): transcription runs (False: speakers only)
    Returns:
        List[str]: stage labels in order
    """
    speakers = [LOADING_SPEAKERS, *(speaker_stage(step) for step in STEP_LABELS), VOICES]
    transcription = [LOADING_SPEECH, TRANSCRIBING] if with_transcription else []
    return [READING, *transcription, *(speakers if with_speakers else []), SAVING]


class TranscriptionBar:
    """tqdm bar of the transcription, in audio seconds (stderr, shown in the backend logs)."""

    def __init__(self, name: str, progress: ProgressFile) -> None:
        """
        Prepare the bar; it opens at the first segment, once the audio length is known

        Args:
            name (str): file name shown in the bar
            progress (ProgressFile): progress shown on the meeting page
        """
        self.name = name
        self.progress = progress
        self.bar: Optional[tqdm] = None

    def __call__(self, done: float, total: float) -> None:
        """
        Move the bar to the end of the last segment

        Args:
            done (float): seconds transcribed
            total (float): audio length
        Returns:
            None
        """
        if self.bar is None:
            self.bar = tqdm(
                desc=f"Transcribing {self.name}",
                total=total,
                unit="s",
                bar_format=SECONDS_FORMAT,
                file=sys.stderr,
            )
        self.bar.update(max(0.0, min(done, total) - self.bar.n))
        self.progress.report(TRANSCRIBING, done, total)

    def close(self) -> None:
        """
        Fill and close the bar

        Returns:
            None
        """
        if self.bar is None:
            return
        self.bar.update(max(0.0, (self.bar.total or 0) - self.bar.n))
        self.bar.close()


class DiarizationBars:
    """pyannote hook drawing one tqdm bar per pipeline step (segmentation, embeddings...)."""

    def __init__(self, name: str, progress: ProgressFile) -> None:
        """
        Create the hook

        Args:
            name (str): file name shown in the bars
            progress (ProgressFile): progress shown on the meeting page
        """
        self.name = name
        self.progress = progress
        self.bars: Dict[str, tqdm] = {}

    def __call__(
        self,
        step_name: str,
        step_artifact: object,
        file: Optional[object] = None,
        total: Optional[int] = None,
        completed: Optional[int] = None,
    ) -> None:
        """
        Update the bar of a step

        Args:
            step_name (str): pipeline step
            step_artifact (object): step output (unused)
            file (Optional[object]): processed file (unused)
            total (Optional[int]): units of the step, None for a single-shot step
            completed (Optional[int]): units done
        Returns:
            None
        """
        bar = self.bars.get(step_name)
        if bar is None:
            bar = tqdm(desc=f"Speakers {self.name}: {step_name}", total=total or 1, file=sys.stderr)
            self.bars[step_name] = bar
        if total is not None:
            bar.total = total
        done = completed if completed is not None else bar.total
        bar.update(max(0, done - bar.n))
        stage = speaker_stage(step_name)
        self.progress.report(stage, done, bar.total)

    def close(self) -> None:
        """
        Close every bar

        Returns:
            None
        """
        for bar in self.bars.values():
            bar.close()


def find_turns(
    audio: models.Samples, pipeline_name: str, token: str, name: str, progress: ProgressFile
) -> List[Turn]:
    """
    Diarize the audio, skipped without pipeline or token

    Args:
        audio (models.Samples): 16 kHz mono samples
        pipeline_name (str): pyannote pipeline, empty to skip
        token (str): Hugging Face token
        name (str): file name shown in the progress bars
        progress (ProgressFile): progress shown on the meeting page
    Returns:
        List[Turn]: speaker turns
    """
    if not pipeline_name or not token:
        return []
    progress.start(LOADING_SPEAKERS)
    pipeline = models.load_pipeline(pipeline_name, token)
    bars = DiarizationBars(name, progress)
    try:
        return models.diarize(pipeline, audio, bars)
    finally:
        bars.close()


def find_voices(
    audio: models.Samples, turns: List[Turn], token: str, progress: ProgressFile
) -> Dict[str, Vector]:
    """
    Compute the voice vector of each speaker (empty when the voice model is unavailable)

    Args:
        audio (models.Samples): 16 kHz mono samples
        turns (List[Turn]): speaker turns
        token (str): Hugging Face token
        progress (ProgressFile): progress shown on the meeting page
    Returns:
        Dict[str, Vector]: vector per label
    """
    if not turns:
        return {}
    progress.start(VOICES)
    try:
        embed = models.load_embedding(token)
        return speaker_voices(audio, turns, embed)
    except (models.ModelUnavailableError, OSError, RuntimeError, ImportError) as error:
        logger.warning("Voices not learned: %s", error)
        return {}


def transcribe(
    audio: models.Samples, whisper: str, language: Optional[str], name: str, progress: ProgressFile
) -> tuple[List[Word], str]:
    """
    Transcribe the audio with a tqdm bar and page progress

    Args:
        audio (models.Samples): 16 kHz mono samples
        whisper (str): Whisper model size
        language (Optional[str]): language code, None to detect
        name (str): file name shown in the bar
        progress (ProgressFile): progress shown on the meeting page
    Returns:
        tuple[List[Word], str]: words, detected language
    """
    progress.start(LOADING_SPEECH)
    model = models.load_whisper(whisper)
    progress.start(TRANSCRIBING)
    bar = TranscriptionBar(name, progress)
    try:
        return models.transcribe_words(model, audio, language, progress=bar)
    finally:
        bar.close()


def speakers_only(audio: models.Samples, pipeline: str, token: str, name: str, progress: ProgressFile) -> Dict[str, object]:
    """
    Detect speakers without transcribing (the backend keeps the old transcript)

    Args:
        audio (models.Samples): 16 kHz mono samples
        pipeline (str): pyannote pipeline
        token (str): Hugging Face token
        name (str): file name shown in the bars
        progress (ProgressFile): progress shown on the meeting page
    Returns:
        Dict[str, object]: {language, duration, segments (empty), turns, warnings}
    Raises:
        ValueError: without pipeline or token
    """
    if not pipeline or not token:
        raise ValueError("Speaker detection needs a speaker model and a Hugging Face token.")
    turns = find_turns(audio, pipeline, token, name, progress)
    voices = find_voices(audio, turns, token, progress)
    progress.start(SAVING)
    return {
        "language": None,
        "duration": len(audio) / SAMPLE_RATE,
        "segments": [],
        "turns": [asdict(turn) for turn in turns],
        "voices": voices,
        "warnings": [],
    }


def process(audio_path: str, whisper: str, language: Optional[str], pipeline: str) -> Dict[str, object]:
    """
    Transcribe and diarize a recording (empty whisper: speakers only)

    Args:
        audio_path (str): audio or video file
        whisper (str): Whisper model size, empty to only detect speakers
        language (Optional[str]): language code, None to detect
        pipeline (str): pyannote pipeline, empty to skip speakers
    Returns:
        Dict[str, object]: {language, duration, segments, warnings[, turns]}
    """
    from faster_whisper import decode_audio

    token = os.environ.get(TOKEN_ENV, "")
    progress = ProgressFile.from_environment(plan_of(bool(pipeline and token), bool(whisper)))
    progress.start(READING)
    audio = decode_audio(audio_path, sampling_rate=SAMPLE_RATE)
    name = Path(audio_path).name
    if not whisper:
        return speakers_only(audio, pipeline, token, name, progress)
    words, detected = transcribe(audio, whisper, language, name, progress)
    turns = find_turns(audio, pipeline, token, name, progress)
    voices = find_voices(audio, turns, token, progress)
    progress.start(SAVING)
    return {
        "language": detected,
        "duration": len(audio) / SAMPLE_RATE,
        "segments": [segment.to_dict() for segment in build_segments(words, turns)],
        "voices": voices,
        "warnings": [NO_TOKEN_WARNING] if pipeline and not token else [],
    }


def main(arguments: List[str]) -> int:
    """
    Run the final pass from command line arguments

    Args:
        arguments (List[str]): sys.argv
    Returns:
        int: exit code
    """
    if len(arguments) != EXPECTED_ARGUMENTS:
        logger.error(__doc__)
        return 2
    _, audio_path, whisper, language, pipeline = arguments
    try:
        result = process(audio_path, whisper, language or None, pipeline)
    except ValueError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    # Last line: libraries may print to stdout before it.
    sys.stdout.write("\n" + json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    sys.exit(main(sys.argv))
