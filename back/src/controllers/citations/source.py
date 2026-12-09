"""Source text of a file, split into citable sentences."""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from controllers.citations.pdf_layout import PdfText, read_pdf
from controllers.citations.sentences import Sentence, split_sentences
from utils import guess_mime, read_text

PDF_MIME = "application/pdf"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SourceText:
    """Citable text of a file; layout set for PDFs (character positions on pages)."""

    text: str
    sentences: List[Sentence]
    layout: Optional[PdfText] = None

    @property
    def is_paged(self) -> bool:
        """
        Tell whether citations can be drawn on document pages

        Returns:
            bool: True for PDFs with a text layer
        """
        return self.layout is not None


def text_source(text: str) -> SourceText:
    """
    Build the source of a plain text

    Args:
        text (str): text
    Returns:
        SourceText: sentences without layout
    """
    return SourceText(text, split_sentences(text))


def pdf_source(file: str) -> Optional[SourceText]:
    """
    Build the source of a PDF from its text layer

    Args:
        file (str): PDF path
    Returns:
        Optional[SourceText]: sentences with layout, None when unreadable or without text layer
    """
    try:
        pdf_text = read_pdf(file)
    except RuntimeError as error:
        logger.warning(f"Cannot read PDF layout of {file}: {error}")
        return None
    text = pdf_text.text
    sentences = split_sentences(text, pdf_text.page_starts)
    return SourceText(text, sentences, pdf_text) if sentences else None


def load_source(file: str) -> SourceText:
    """
    Load the citable text of a file (PDF text layer, else extracted text, OCR or transcription)

    Args:
        file (str): file path
    Returns:
        SourceText: source, without sentences when the file has no readable text
    """
    if guess_mime(file) == PDF_MIME:
        source = pdf_source(file)
        if source is not None:
            return source
    return text_source(read_text(file) or "")


def source_stamp(file: str) -> Optional[str]:
    """
    Fingerprint a file version (modification time and size)

    Args:
        file (str): file path
    Returns:
        Optional[str]: "mtime_ns:size", None when the file is missing
    """
    try:
        stat = Path(file).stat()
    except OSError:
        return None
    return f"{stat.st_mtime_ns}:{stat.st_size}"
