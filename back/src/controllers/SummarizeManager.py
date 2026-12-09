import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Type, TypedDict

from sqlalchemy.orm import Session

from controllers.citations.resolve import CitedSummary, cite_summary
from controllers.citations.sentences import number_sentences
from controllers.citations.source import SourceText, load_source, source_stamp
from controllers.JobManager import JobManager
from controllers.OCRManager import OCRManager
from controllers.TranscriptionManager import TranscriptionManager
from db import Summary, SummaryTask, TaskStateEnum, get_db
from tools.ai import request_llm
from tools.prompts import get_prompt
from utils import guess_mime, read_content

SETTING_PREFIX = "summarization"
CODE_FENCE = "```"
MISSING_TEXT_REASONS: Dict[Optional[TaskStateEnum], str] = {
    None: "run {job} first",
    TaskStateEnum.COMPLETED: "{job} found no text",
    TaskStateEnum.FAILED: "last {job} run failed",
}
UNFINISHED_REASON = "{job} not finished"
FILE_NAME_LINE = "File name: {name}\n\n"


class CitationRecord(TypedDict):
    """Citation of a summary, as stored and served (see citations.resolve.Citation)."""

    number: int
    first_sentence: int
    last_sentence: int
    start: int
    end: int
    status: str
    text: str
    before: str
    after: str
    page: Optional[int]
    rects: List[Dict[str, float]]


class SummaryRecord(TypedDict):
    """Stored summary and keywords of a file; cited_summary holds [cN] markers."""

    file: str
    date: datetime
    summary: str
    keywords: List[str]
    cited_summary: Optional[str]
    citations: List[CitationRecord]
    citations_stale: bool


class JobInputError(Exception):
    """Raised when a file has no text to summarize."""


def parse_keywords(raw: str) -> List[str]:
    """
    Parse the keywords answered by the LLM (JSON list or comma-separated)

    Args:
        raw (str): LLM answer
    Returns:
        List[str]: keywords
    """
    if raw.startswith("[") and raw.endswith("]"):
        return [str(keyword) for keyword in json.loads(raw)]
    return [keyword.strip() for keyword in raw.split(",")]


def strip_code_fence(text: str) -> str:
    """
    Remove a markdown code fence wrapping a whole text

    Args:
        text (str): LLM answer
    Returns:
        str: unwrapped, stripped text
    """
    text = text.strip()
    if text.startswith(CODE_FENCE) and text.endswith(CODE_FENCE):
        return text[len(CODE_FENCE) : -len(CODE_FENCE)].strip()
    return text


class SummarizeManager(JobManager):
    """Summarize files; images and media wait for their OCR or transcription."""

    name = "SUMMARY"
    task_model = SummaryTask

    @classmethod
    def prerequisite_of(cls, file: str) -> Optional[Type[JobManager]]:
        """
        Get the job producing the text a file summary needs

        Args:
            file (str): file path
        Returns:
            Optional[Type[JobManager]]: OCR for images, transcription for media, None otherwise
        """
        mime = guess_mime(file)
        if mime.startswith("image/"):
            return OCRManager
        if mime.startswith(("audio/", "video/")):
            return TranscriptionManager
        return None

    @classmethod
    def is_waiting(cls, file: str) -> bool:
        """
        Tell whether the OCR or transcription of a file is still queued or running

        Args:
            file (str): file path
        Returns:
            bool: True to wait (re-queued by requeue_waiting when it finishes)
        """
        prerequisite = cls.prerequisite_of(file)
        return prerequisite is not None and prerequisite.has_open_task(file)

    @classmethod
    def requeue_waiting(cls, file: str) -> None:
        """
        Queue the summary of a file waiting for its OCR or transcription

        Args:
            file (str): file path
        Returns:
            None
        """
        if cls.has_open_task(file):
            cls.queue.put(file)

    @classmethod
    def process(cls, file: str, db: Session) -> str:
        """
        Summarize a file with citations and add the summary row

        Args:
            file (str): file path
            db (Session): session committed with the task completion
        Returns:
            str: keywords and summary, stored as the task result
        Raises:
            JobInputError: when the file has no readable text
        """
        content = read_content(file)
        if content is None:
            raise JobInputError(cls.missing_input_reason(file))
        keywords = cls.make_keywords(content)
        summary = cls.make_cited_summary(file, content)
        db.query(Summary).filter(Summary.file == file).delete()
        db.add(
            Summary(
                file=file,
                date=datetime.now(),
                summary=summary.plain,
                keywords=json.dumps(keywords),
                cited_summary=summary.text if summary.citations else None,
                citations=json.dumps([asdict(citation) for citation in summary.citations]),
                source_stamp=source_stamp(file),
            )
        )
        return f"{keywords} - {summary.plain}"

    @classmethod
    def missing_input_reason(cls, file: str) -> str:
        """
        Explain why a file has no text to summarize

        Args:
            file (str): file path
        Returns:
            str: error message
        """
        prerequisite = cls.prerequisite_of(file)
        if prerequisite is None:
            return f"Can't summarize this type of file: {file}"
        state = prerequisite.latest_state(file)
        reason = MISSING_TEXT_REASONS.get(state, UNFINISHED_REASON)
        return f"Nothing to summarize: {reason.format(job=prerequisite.name)}."

    @classmethod
    def make_keywords(cls, content: str) -> List[str]:
        """
        Ask the LLM for the keywords of a text

        Args:
            content (str): text with its metadata header
        Returns:
            List[str]: keywords
        """
        _, _, keywords = request_llm(
            setting_prefix=SETTING_PREFIX, prompt=get_prompt("summarize.keywords"), input_text=content
        )
        return parse_keywords(keywords)

    @classmethod
    def make_plain_summary(cls, content: str) -> str:
        """
        Ask the LLM for a summary without citations

        Args:
            content (str): text to summarize
        Returns:
            str: markdown summary
        """
        _, _, summary = request_llm(
            setting_prefix=SETTING_PREFIX, prompt=get_prompt("summarize.summary"), input_text=content
        )
        return strip_code_fence(summary)

    @classmethod
    def make_cited_summary(cls, file: str, content: str) -> CitedSummary:
        """
        Summarize a file citing its sentences; plain summary when it has no citable text

        Args:
            file (str): file path
            content (str): text with its metadata header (fallback input)
        Returns:
            CitedSummary: summary with markers, plain summary and citations
        """
        source = load_source(file)
        if not source.sentences:
            plain = cls.make_plain_summary(content)
            return CitedSummary(plain, plain, [])
        return cite_summary(cls.ask_cited_summary(file, source), source)

    @classmethod
    def ask_cited_summary(cls, file: str, source: SourceText) -> str:
        """
        Ask the LLM for a summary citing the numbered sentences of a source

        Args:
            file (str): file path (its name gives context)
            source (SourceText): numbered source
        Returns:
            str: markdown summary with raw citations
        """
        name = FILE_NAME_LINE.format(name=Path(file).name)
        numbered = name + number_sentences(source.text, source.sentences)
        _, _, summary = request_llm(
            setting_prefix=SETTING_PREFIX, prompt=get_prompt("summarize.cited_summary"), input_text=numbered
        )
        return strip_code_fence(summary)

    @classmethod
    def make_summary(cls, content: str) -> Tuple[List[str], str]:
        """
        Ask the LLM for the keywords and a summary without citations of a text

        Args:
            content (str): text to summarize
        Returns:
            Tuple[List[str], str]: keywords and markdown summary
        """
        return cls.make_keywords(content), cls.make_plain_summary(content)

    @classmethod
    def delete_results(cls, db: Session, file: str) -> None:
        """
        Delete the summary row of a file

        Args:
            db (Session): session
            file (str): file path
        Returns:
            None
        """
        db.query(Summary).filter(Summary.file == file).delete()

    @classmethod
    def move_results(cls, db: Session, file: str, new_file: str) -> None:
        """
        Re-point the summary row of a file to its new path

        Args:
            db (Session): session
            file (str): old file path
            new_file (str): new file path
        Returns:
            None
        """
        db.query(Summary).filter(Summary.file == file).update({Summary.file: new_file})

    @classmethod
    def get(cls, file: str) -> Optional[SummaryRecord]:
        """
        Get the summary of a file

        Args:
            file (str): file path
        Returns:
            Optional[SummaryRecord]: summary, None when absent
        """
        with get_db() as db:
            row = db.query(Summary).filter(Summary.file == file).first()
            if row is None:
                return None
            citations: List[CitationRecord] = json.loads(row.citations) if row.citations else []
            return SummaryRecord(
                file=row.file,
                date=row.date,
                summary=row.summary,
                keywords=json.loads(row.keywords),
                cited_summary=row.cited_summary,
                citations=citations,
                citations_stale=bool(citations) and row.source_stamp != source_stamp(row.file),
            )


OCRManager.listeners.append(SummarizeManager.requeue_waiting)
TranscriptionManager.listeners.append(SummarizeManager.requeue_waiting)
