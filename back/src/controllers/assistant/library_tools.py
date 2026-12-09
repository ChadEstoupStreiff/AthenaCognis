"""Files tools: save web pages into the library, get text out of images and media, tag files."""

import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from controllers.assistant.read_tools import SHARED_ROOT, shared_file
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from controllers.assistant.web_fetch import FetchedPage, fetch
from controllers.assistant.web_tools import PDF_TYPE, page_content
from controllers.JobManager import JobAlreadyQueuedError
from controllers.OCRManager import OCRManager
from controllers.TranscriptionManager import TranscriptionManager
from db import get_db
from db.models import Tag, TagFile
from utils import guess_mime

WEB_FOLDER = "web"
UNSAFE_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
MAX_NAME_CHARS = 120
MAX_TAG_CHARS = 20
DEFAULT_TAG_COLOR = "#64748b"
MAX_EXTRACT_CHARS = 7000
MARKDOWN_SUFFIX = ".md"
PDF_SUFFIX = ".pdf"

JsonRow = dict[str, object]


def safe_name(name: str) -> str:
    """
    Turn a title into a safe file name stem

    Args:
        name (str): wanted name
    Returns:
        str: cleaned name
    Raises:
        ToolError: when nothing usable is left
    """
    cleaned = UNSAFE_NAME_CHARS.sub("-", name).strip(" .-")[:MAX_NAME_CHARS]
    if not cleaned:
        raise ToolError("Give a name with letters or digits.")
    return cleaned


def page_file(page: FetchedPage, name: str | None) -> tuple[str, bytes]:
    """
    File name and bytes to store for a downloaded page

    Args:
        page (FetchedPage): downloaded page
        name (Optional[str]): wanted name (default: page title or URL)
    Returns:
        tuple[str, bytes]: file name and content (PDFs as is, pages as Markdown)
    """
    fallback = Path(urlsplit(page.url).path).stem or urlsplit(page.url).hostname or "page"
    if page.content_type == PDF_TYPE:
        return f"{safe_name(name or fallback)}{PDF_SUFFIX}", page.body
    content = page_content(page)
    title = content.title or fallback
    markdown = f"# {title}\n\nSource: {page.url}\n\n{content.text}\n"
    return f"{safe_name(name or title)}{MARKDOWN_SUFFIX}", markdown.encode()


def register_new_file(path: Path) -> None:
    """
    Treat a saved file like an upload: recent list, summary, OCR and preview jobs

    Args:
        path (Path): saved file
    Returns:
        None
    """
    from views.files import add_recent_added_file, queue_new_file_jobs

    add_recent_added_file(str(path))
    queue_new_file_jobs(str(path))


def save_web_page_to_library(args: ToolArgs) -> JsonRow:
    """
    Download a web page or PDF into today's library folder, so it gets summarized and indexed

    Args:
        args (ToolArgs): url, name
    Returns:
        JsonRow: saved path
    Raises:
        ToolError: when a file with this name already exists today
    """
    page = fetch(args.required_text("url"))
    file_name, body = page_file(page, args.text("name"))
    folder = SHARED_ROOT / date.today().isoformat() / WEB_FOLDER
    path = folder / file_name
    if path.exists():
        raise ToolError(f"'{path}' already exists; pick another name.")
    folder.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    register_new_file(path)
    return {"path": str(path), "bytes": len(body)}


def queue_job(manager: type[OCRManager] | type[TranscriptionManager], path: str, kind: str) -> str:
    """
    Queue an OCR or transcription job and say so

    Args:
        manager (type): OCRManager or TranscriptionManager
        path (str): file path
        kind (str): "OCR" or "transcription"
    Returns:
        str: message for the model
    """
    try:
        manager.add_file_to_queue(path)
    except JobAlreadyQueuedError:
        return f"{kind} of this file is already running; try again in a while."
    return f"{kind} started for this file; try again in a while (Jobs page shows progress)."


def extract_media_text(args: ToolArgs) -> str:
    """
    Return the OCR text of an image or the transcript of an audio/video file, starting the job when missing

    Args:
        args (ToolArgs): path
    Returns:
        str: text, or a message that the job was started
    Raises:
        ToolError: when the file is neither an image nor audio/video
    """
    path = str(shared_file(args.required_text("path")))
    mime = guess_mime(path) or ""
    if mime.startswith("image/"):
        record = OCRManager.get(path)
        if record is None:
            return queue_job(OCRManager, path, "OCR")
        caption = f"Caption: {record['blip']}\n\n" if record.get("blip") else ""
        return (caption + f"Text:\n{record['ocr'] or '(no text found)'}")[:MAX_EXTRACT_CHARS]
    if mime.startswith(("audio/", "video/")):
        transcript = TranscriptionManager.get(path)
        if transcript is None:
            return queue_job(TranscriptionManager, path, "Transcription")
        return transcript["transcription"][:MAX_EXTRACT_CHARS] or "(empty transcript)"
    raise ToolError("Only images (OCR) and audio/video (transcription) are supported; use read_file for documents.")


def tag_file(args: ToolArgs) -> JsonRow:
    """
    Add or remove tags on a library file (missing tags are created)

    Args:
        args (ToolArgs): path, add, remove
    Returns:
        JsonRow: path and its tags after the change
    Raises:
        ToolError: when no tag is given or a name is too long
    """
    path = str(shared_file(args.required_text("path")))
    added, removed = args.strings("add"), args.strings("remove")
    if not added and not removed:
        raise ToolError("Give tags to add or remove.")
    too_long = [name for name in added if len(name) > MAX_TAG_CHARS]
    if too_long:
        raise ToolError(f"Tag names have at most {MAX_TAG_CHARS} characters: {', '.join(too_long)}.")
    with get_db() as db:
        current = {row.tag for row in db.query(TagFile).filter(TagFile.file == path)}
        for name in added:
            if db.get(Tag, name) is None:
                db.add(Tag(name=name, color=DEFAULT_TAG_COLOR))
            if name not in current:
                db.add(TagFile(file=path, tag=name))
        db.query(TagFile).filter(TagFile.file == path, TagFile.tag.in_(removed)).delete(synchronize_session=False)
        db.commit()
        tags = sorted(row.tag for row in db.query(TagFile).filter(TagFile.file == path))
    return {"path": path, "tags": tags}


LIBRARY_TOOLS = (
    Tool(
        "save_web_page_to_library",
        "Save a web page (as Markdown) or an online PDF into the user's library, where it is summarized "
        "and becomes searchable. Use when the user wants to keep a source.",
        save_web_page_to_library,
        (
            ToolParam("url", "string", "full http(s) URL", required=True),
            ToolParam("name", "string", "file name without extension (default: page title)"),
        ),
        writes=True,
        group="files",
    ),
    Tool(
        "extract_media_text",
        "Get the text of an image (OCR + caption) or the transcript of an audio/video library file. "
        "Starts the job when it was never run; then ask again later.",
        extract_media_text,
        (ToolParam("path", "string", "file path from search_files", required=True),),
        group="files",
    ),
    Tool(
        "tag_file",
        "Add or remove tags on a library file. New tag names are created.",
        tag_file,
        (
            ToolParam("path", "string", "file path from search_files", required=True),
            ToolParam("add", "string[]", f"tags to add (at most {MAX_TAG_CHARS} characters each)"),
            ToolParam("remove", "string[]", "tags to remove"),
        ),
        writes=True,
        group="files",
    ),
)
