"""PDF text with the page position of every character, and page rendering."""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pymupdf

LINE_SEPARATOR = "\n"
BLOCK_SEPARATOR = "\n"
PAGE_SEPARATOR = "\n\n"
TEXT_BLOCK_TYPE = 0
PAGE_RENDER_WIDTH = 1400
NO_LINE = -1

Box = Tuple[float, float, float, float]


@dataclass(frozen=True)
class Rect:
    """Highlight rectangle on a page, coordinates normalized to 0..1 of the page size."""

    page: int
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class PdfText:
    """Text of a PDF; char_boxes[i] / char_lines[i] locate char i (None / NO_LINE on separators)."""

    text_parts: List[str] = field(default_factory=list)
    page_starts: List[int] = field(default_factory=list)
    char_boxes: List[Optional[Box]] = field(default_factory=list)
    char_lines: List[int] = field(default_factory=list)
    char_pages: List[int] = field(default_factory=list)
    line_count: int = 0

    @property
    def text(self) -> str:
        """
        Join the extracted characters

        Returns:
            str: full text
        """
        return "".join(self.text_parts)

    def add(self, char: str, box: Optional[Box], page: int, line: int) -> None:
        """
        Append one character and its location

        Args:
            char (str): character (one code point)
            box (Optional[Box]): normalized box, None for separators
            page (int): 0-based page
            line (int): global line id, NO_LINE for separators
        Returns:
            None
        """
        for code_point in char:
            self.text_parts.append(code_point)
            self.char_boxes.append(box)
            self.char_lines.append(line)
            self.char_pages.append(page)

    def separate(self, separator: str, page: int) -> None:
        """
        Append a separator without location

        Args:
            separator (str): separator text
            page (int): 0-based page
        Returns:
            None
        """
        self.add(separator, None, page, NO_LINE)


def normalized_box(bbox: Box, page: pymupdf.Page) -> Box:
    """
    Convert a text bbox to 0..1 coordinates of the displayed (rotated) page

    Args:
        bbox (Box): bbox from get_text (unrotated page space)
        page (pymupdf.Page): page
    Returns:
        Box: x0, y0, x1, y1 in 0..1
    """
    rect = pymupdf.Rect(bbox) * page.rotation_matrix
    width, height = page.rect.width or 1.0, page.rect.height or 1.0
    return (
        min(max(rect.x0 / width, 0.0), 1.0),
        min(max(rect.y0 / height, 0.0), 1.0),
        min(max(rect.x1 / width, 0.0), 1.0),
        min(max(rect.y1 / height, 0.0), 1.0),
    )


def add_page(pdf_text: PdfText, page: pymupdf.Page, page_index: int) -> None:
    """
    Append the characters of one page (lines end with a newline, blocks with a blank line)

    Args:
        pdf_text (PdfText): text being built
        page (pymupdf.Page): page
        page_index (int): 0-based page
    Returns:
        None
    """
    pdf_text.page_starts.append(len(pdf_text.text_parts))
    for block in page.get_text("rawdict")["blocks"]:
        if block.get("type") != TEXT_BLOCK_TYPE:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                for char in span["chars"]:
                    box = normalized_box(char["bbox"], page)
                    pdf_text.add(char["c"], box, page_index, pdf_text.line_count)
            pdf_text.line_count += 1
            pdf_text.separate(LINE_SEPARATOR, page_index)
        pdf_text.separate(BLOCK_SEPARATOR, page_index)
    pdf_text.separate(PAGE_SEPARATOR, page_index)


def read_pdf(file: str) -> PdfText:
    """
    Extract the text of a PDF with the position of every character

    Args:
        file (str): PDF path
    Returns:
        PdfText: text and layout
    Raises:
        RuntimeError: when PyMuPDF cannot open the file
    """
    pdf_text = PdfText()
    with pymupdf.open(file) as document:
        for page_index, page in enumerate(document):
            add_page(pdf_text, page, page_index)
    return pdf_text


def span_rects(pdf_text: PdfText, start: int, end: int) -> List[Rect]:
    """
    Merge the boxes of a character span into one rectangle per text line

    Args:
        pdf_text (PdfText): text and layout
        start (int): span start
        end (int): span end (exclusive)
    Returns:
        List[Rect]: rectangles in reading order
    """
    merged: Dict[int, Rect] = {}
    for index in range(start, min(end, len(pdf_text.char_boxes))):
        box = pdf_text.char_boxes[index]
        line = pdf_text.char_lines[index]
        if box is None or pdf_text.text_parts[index].isspace():
            continue
        current = merged.get(line)
        page = pdf_text.char_pages[index]
        if current is None:
            merged[line] = Rect(page, *box)
            continue
        merged[line] = Rect(
            page,
            min(current.x0, box[0]),
            min(current.y0, box[1]),
            max(current.x1, box[2]),
            max(current.y1, box[3]),
        )
    return list(merged.values())


def render_page_png(file: str, page_index: int) -> bytes:
    """
    Render one PDF page as a PNG PAGE_RENDER_WIDTH pixels wide

    Args:
        file (str): PDF path
        page_index (int): 0-based page
    Returns:
        bytes: PNG image
    Raises:
        IndexError: when the page does not exist
        RuntimeError: when PyMuPDF cannot open the file
    """
    with pymupdf.open(file) as document:
        if not 0 <= page_index < document.page_count:
            raise IndexError(f"Page {page_index + 1} out of range (1..{document.page_count}).")
        page = document[page_index]
        zoom = PAGE_RENDER_WIDTH / (page.rect.width or PAGE_RENDER_WIDTH)
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return bytes(pixmap.tobytes("png"))
