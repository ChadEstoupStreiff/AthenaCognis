import uuid
from datetime import UTC, datetime
from enum import Enum

from sqlalchemy import (
    TEXT,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base of every table."""


def utc_now() -> datetime:
    """
    Give the current moment as naive UTC (how task moments are stored)

    Returns:
        datetime: now, naive UTC, whole seconds
    """
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


class StockPile(Base):
    __tablename__ = "StockPile"

    key = Column(String(512), primary_key=True, index=True)
    value = Column(TEXT, nullable=False)


class Setting(Base):
    __tablename__ = "Setting"

    key = Column(String(64), primary_key=True, index=True)
    value = Column(TEXT, nullable=False)


class Note(Base):
    __tablename__ = "Note"

    file = Column(String(512), primary_key=True, index=True)
    date = Column(DateTime, nullable=False)
    note = Column(TEXT, nullable=False)


class TaskStateEnum(Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class JobTask(Base):
    """Run of a background job on one file (one table per job kind)."""

    __abstract__ = True

    file: Mapped[str] = mapped_column(String(512), primary_key=True, index=True)
    state: Mapped[TaskStateEnum] = mapped_column(
        SQLEnum(TaskStateEnum), nullable=False, default=TaskStateEnum.PENDING
    )
    added: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    completed: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    result: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class OCR(Base):
    __tablename__ = "OCR"

    file: Mapped[str] = mapped_column(String(512), primary_key=True, index=True)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ocr: Mapped[str] = mapped_column(TEXT, nullable=False)
    blip: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class OCRTask(JobTask):
    __tablename__ = "OCRTask"


class Embedding(Base):
    __tablename__ = "Embedding"

    file = Column(String(512), primary_key=True, index=True)
    date = Column(DateTime, nullable=False)
    vector = Column(TEXT, nullable=False)  # JSON array of 384 floats


class Summary(Base):
    __tablename__ = "Summary"

    file: Mapped[str] = mapped_column(String(512), primary_key=True, index=True)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    summary: Mapped[str] = mapped_column(TEXT, nullable=False)
    keywords: Mapped[str] = mapped_column(TEXT, nullable=False)
    # Summary with [cN] markers and their citations (JSON); None for summaries without citations.
    cited_summary: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    citations: Mapped[str | None] = mapped_column(
        TEXT().with_variant(MEDIUMTEXT(), "mysql"), nullable=True
    )
    # File version ("mtime_ns:size") the citations point into.
    source_stamp: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SummaryTask(JobTask):
    __tablename__ = "SummaryTask"


class DocumentTree(Base):
    """Hierarchical section tree of a document (JSON, block ranges only)."""

    # Lowercase: mixed-case names + lower_case_table_names=2 on a macOS bind mount
    # make MariaDB read a stale lowercase .frm at creation (error 1033).
    __tablename__ = "document_tree"

    file: Mapped[str] = mapped_column(String(512), primary_key=True, index=True)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    params: Mapped[str] = mapped_column(TEXT, nullable=False)
    block_count: Mapped[int] = mapped_column(Integer, nullable=False)
    tree: Mapped[str] = mapped_column(TEXT, nullable=False)


class DocumentTreeTask(JobTask):
    """Tree generation run; keeps the requested parameters."""

    __tablename__ = "document_tree_task"

    params: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class Transcription(Base):
    __tablename__ = "Transcription"

    file: Mapped[str] = mapped_column(String(512), primary_key=True, index=True)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    transcription: Mapped[str] = mapped_column(TEXT, nullable=False)


class TranscriptionTask(JobTask):
    __tablename__ = "TranscriptionTask"


class Meeting(Base):
    """Recorded or uploaded meeting: audio, live and final transcripts, speaker names."""

    __tablename__ = "meeting"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # "live" (recorded in the browser), "upload" (audio or video file) or "library"
    # (library file carrying the linked tag, transcribed in place).
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    # Library file of a "library" meeting.
    library_file: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    # new | recording | processing | ready | failed ("interrupted" derives from last_chunk_at).
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # Audio file name inside the meeting folder.
    audio_name: Mapped[str] = mapped_column(String(255), nullable=False)
    original_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Live audio: next chunk expected and PCM bytes written (WAV data size).
    next_chunk: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    audio_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_chunk_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # JSON lists of {start, end, text, speaker}.
    live_segments: Mapped[str | None] = mapped_column(
        TEXT().with_variant(MEDIUMTEXT(), "mysql"), nullable=True
    )
    segments: Mapped[str | None] = mapped_column(
        TEXT().with_variant(MEDIUMTEXT(), "mysql"), nullable=True
    )
    # JSON {speaker label: name}.
    speakers: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # JSON {speaker label: {name, evidence}} guessed from the transcript, shown "Ada?".
    speaker_guesses: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # JSON {speaker label: contact id}: the speaker shows the contact's current name.
    speaker_contacts: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # JSON {speaker label: [floats]}: voice vector of each speaker, from the final pass.
    speaker_voices: Mapped[str | None] = mapped_column(
        TEXT().with_variant(MEDIUMTEXT(), "mysql"), nullable=True
    )
    # JSON {speaker label: score}: people linked because the voice matched (not confirmed yet).
    speaker_matches: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # JSON {kind: markdown} of the AI notes (summary, notes, todos...).
    notes: Mapped[str | None] = mapped_column(
        TEXT().with_variant(MEDIUMTEXT(), "mysql"), nullable=True
    )
    # JSON list of library paths written by "Save to library".
    saved_files: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    error: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class MeetingTask(JobTask):
    """Final pass (full transcription + diarization) of a meeting; file = meeting id."""

    __tablename__ = "meeting_task"

    # JSON {"mode": "full" | "speakers", "notes": null | [kinds]}.
    params: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class MeetingNotesTask(JobTask):
    """AI notes (summary, notes, to-dos...) of a meeting; file = meeting id."""

    __tablename__ = "meeting_notes_task"

    # JSON {"kinds": [kinds]}, null = the kinds picked in Settings.
    params: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class Tag(Base):
    __tablename__ = "Tag"

    name = Column(String(20), primary_key=True, index=True)
    color = Column(String(32), nullable=False)


class TagFile(Base):
    __tablename__ = "TagFile"

    file = Column(String(512), primary_key=True, index=True)
    tag = mapped_column(
        ForeignKey("Tag.name", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class Project(Base):
    __tablename__ = "Project"

    name = Column(String(50), primary_key=True, nullable=False)
    description = Column(TEXT, nullable=True)
    color = Column(String(32), nullable=False)
    notes = Column(TEXT, default="")
    todo = Column(TEXT, default="[]")


class ProjectFile(Base):
    __tablename__ = "ProjectFile"

    project = mapped_column(
        ForeignKey("Project.name", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    file = Column(String(512), primary_key=True, index=True)


class CalendarRecord(Base):
    __tablename__ = "CalendarRecord"

    id = Column(
        String(255), primary_key=True, default=lambda: str(uuid.uuid4()), index=True
    )
    project = mapped_column(
        ForeignKey("Project.name", ondelete="CASCADE", onupdate="CASCADE")
    )
    date = Column(DateTime, nullable=False)
    start_time = Column(DateTime, nullable=True)
    time_spent = Column(Float, nullable=False)
    title = Column(String(512), nullable=False)
    description = Column(TEXT, nullable=True)
    location = Column(String(512), nullable=True)
    attendees = Column(TEXT, nullable=True)


class CalendarProject(Base):
    """Project of a time entry (an entry may belong to several)."""

    # Lowercase: see DocumentTree.
    __tablename__ = "calendar_project"

    calendar_id = mapped_column(
        ForeignKey("CalendarRecord.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    project = mapped_column(
        ForeignKey("Project.name", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class CalendarTag(Base):
    """Tag of a time entry."""

    __tablename__ = "calendar_tag"

    calendar_id = mapped_column(
        ForeignKey("CalendarRecord.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    tag = mapped_column(
        ForeignKey("Tag.name", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


# Chat texts that outgrow MySQL TEXT (64 KB): long answers, tool traces of long runs, reasoning.
CHAT_TEXT = TEXT().with_variant(MEDIUMTEXT(), "mysql", "mariadb")


class ChatSession(Base):
    __tablename__ = "ChatSession"

    id = Column(
        String(255), primary_key=True, default=lambda: str(uuid.uuid4()), index=True
    )
    title = Column(String(512), nullable=False)
    description = Column(TEXT, nullable=True)
    date = Column(DateTime, nullable=False)
    # False once the user renames the conversation: the AI stops choosing its title.
    auto_title = Column(Boolean, nullable=False, default=True, server_default=true())
    # Kept on top of the conversation list.
    pinned = Column(Boolean, nullable=False, default=False, server_default=false())
    # Provider and model of this conversation; None = the Assistant routing of the settings.
    ai_type = Column(String(255), nullable=True)
    model = Column(String(255), nullable=True)
    # Running summary of the older messages that no longer fit the model's context.
    history_summary = Column(TEXT, nullable=True)
    # Id of the last message the summary covers.
    summary_until = Column(String(255), nullable=True)


class ChatMessage(Base):
    __tablename__ = "ChatMessage"

    id = Column(
        String(255), primary_key=True, default=lambda: str(uuid.uuid4()), index=True
    )
    session_id = mapped_column(
        ForeignKey("ChatSession.id", ondelete="CASCADE", onupdate="CASCADE")
    )
    date = Column(DateTime, nullable=False)
    user = Column(String(255), nullable=False)  # 'user', 'system-error', or '<provider> - <model>'

    files = Column(TEXT, nullable=True)
    calendar = Column(TEXT, nullable=True)
    content = Column(CHAT_TEXT, nullable=False)
    # Tool calls made for this answer: JSON [{name, arguments, ok, result}], None when no tool ran.
    tools = Column(CHAT_TEXT, nullable=True)
    # Tasks, mail, people and projects attached by the user: JSON [{kind, ref, title}].
    attachments = Column(TEXT, nullable=True)
    # Answer speed: tokens written, seconds spent writing them, seconds from question to answer.
    output_tokens = Column(Integer, nullable=True)
    generation_seconds = Column(Float, nullable=True)
    total_seconds = Column(Float, nullable=True)
    # Token use of an answer over its model rounds: prompt, output split by kind, output total.
    input_tokens = Column(Integer, nullable=True)
    thinking_tokens = Column(Integer, nullable=True)
    action_tokens = Column(Integer, nullable=True)
    text_tokens = Column(Integer, nullable=True)
    generated_tokens = Column(Integer, nullable=True)
    # True when the tool round limit stopped the answer before it was complete (the user can continue).
    rounds_exhausted = Column(Boolean, nullable=True)
    # Plan of an answer made in plan mode: JSON [{text, status, note}], None otherwise.
    plan = Column(CHAT_TEXT, nullable=True)
    # What the model said between tool calls and its reasoning (the Thinking box), None when nothing.
    thinking = Column(CHAT_TEXT, nullable=True)


class Link(Base):
    __tablename__ = "Link"

    fileA = Column(String(256), primary_key=True, index=True)
    fileB = Column(String(256), primary_key=True, index=True)
    force = Column(Float, nullable=False, default=1.0)
    comment = Column(TEXT, nullable=True)


class Task(Base):
    __tablename__ = "Task"

    id = Column(
        String(255), primary_key=True, default=lambda: str(uuid.uuid4()), index=True
    )
    title = Column(String(255), nullable=False)
    description = Column(TEXT, nullable=True)
    start_date = Column(DateTime, nullable=True)
    end_date = Column(DateTime, nullable=True)
    completed = Column(DateTime, nullable=True)
    priority = Column(Float, nullable=False, default=0.0)
    # NULL on tasks stored before tracking existed.
    created_at = Column(DateTime, nullable=True, default=utc_now)


class TaskHistory(Base):
    """One edit or column move of a task (every occurrence kept)."""

    __tablename__ = "TaskHistory"

    id = Column(
        String(255), primary_key=True, default=lambda: str(uuid.uuid4()), index=True
    )
    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    # "modified" or "moved".
    kind = Column(String(32), nullable=False)
    occurred_at = Column(DateTime, nullable=False, default=utc_now, index=True)
    # Changed fields ("title, tags") or columns ("Todo → Done").
    detail = Column(String(512), nullable=True)


class TaskTag(Base):
    __tablename__ = "TaskTag"

    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    tag = mapped_column(
        ForeignKey("Tag.name", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class TaskProject(Base):
    __tablename__ = "TaskProject"

    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    project_name = mapped_column(
        ForeignKey("Project.name", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class TaskFile(Base):
    __tablename__ = "TaskFile"

    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    file = Column(String(512), primary_key=True, index=True)


class TaskCalendar(Base):
    __tablename__ = "TaskCalendar"

    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    calendar_id = mapped_column(
        ForeignKey("CalendarRecord.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class TaskDependency(Base):
    __tablename__ = "TaskDependency"

    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    depends_on_task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class KanbanBoard(Base):
    __tablename__ = "KanbanBoard"

    id = Column(
        String(255), primary_key=True, default=lambda: str(uuid.uuid4()), index=True
    )
    name = Column(String(255), nullable=False)
    description = Column(TEXT, nullable=True)


class KanbanColumn(Base):
    __tablename__ = "KanbanColumn"

    id = Column(
        String(255), primary_key=True, default=lambda: str(uuid.uuid4()), index=True
    )
    board_id = mapped_column(
        ForeignKey("KanbanBoard.id", ondelete="CASCADE", onupdate="CASCADE"),
        index=True,
    )
    name = Column(String(255), nullable=False)
    color = Column(String(32), nullable=False)
    position = Column(Float, nullable=False)


class KanbanColumnTask(Base):
    __tablename__ = "KanbanColumnTask"

    column_id = mapped_column(
        ForeignKey("KanbanColumn.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class PreviewTask(JobTask):
    __tablename__ = "PreviewTask"


class Contact(Base):
    __tablename__ = "Contact"

    id = Column(
        String(255), primary_key=True, default=lambda: str(uuid.uuid4()), index=True
    )
    name = Column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone = Column(String(64), nullable=True)
    company = Column(String(255), nullable=True)
    role = Column(String(255), nullable=True)
    description = Column(TEXT, nullable=True)
    notes = Column(TEXT, default="")


class VoicePrint(Base):
    """Voice sample of a person, learned when a meeting speaker is linked to them."""

    __tablename__ = "VoicePrint"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contact_id: Mapped[str] = mapped_column(
        ForeignKey("Contact.id", ondelete="CASCADE", onupdate="CASCADE"), index=True
    )
    # Meeting and speaker it was learned from (None once the meeting's speakers were redetected).
    meeting_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # JSON list of floats.
    vector: Mapped[str] = mapped_column(TEXT, nullable=False)
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ContactEmail(Base):
    """Extra email address of a contact (Contact.email stays the primary one)"""

    __tablename__ = "ContactEmail"

    contact_id = mapped_column(
        ForeignKey("Contact.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), primary_key=True, index=True)


class ContactFile(Base):
    __tablename__ = "ContactFile"

    contact_id = mapped_column(
        ForeignKey("Contact.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    file = Column(String(512), primary_key=True, index=True)


class ContactTag(Base):
    __tablename__ = "ContactTag"

    contact_id = mapped_column(
        ForeignKey("Contact.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    tag = mapped_column(
        ForeignKey("Tag.name", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class ContactProject(Base):
    __tablename__ = "ContactProject"

    contact_id = mapped_column(
        ForeignKey("Contact.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    project_name = mapped_column(
        ForeignKey("Project.name", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class TaskContact(Base):
    __tablename__ = "TaskContact"

    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    contact_id = mapped_column(
        ForeignKey("Contact.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class TaskAttachment(Base):
    """Task, mail or meeting attached to a task (files, people and time entries have their own tables)."""

    __tablename__ = "TaskAttachment"

    task_id = mapped_column(
        ForeignKey("Task.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    # "task", "mail" or "meeting".
    kind = Column(String(16), primary_key=True)
    ref = Column(String(255), primary_key=True)
    # Title when attached (shown even if the item is gone).
    title = Column(String(512), nullable=False)


class CalendarContact(Base):
    __tablename__ = "CalendarContact"

    calendar_id = mapped_column(
        ForeignKey("CalendarRecord.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )
    contact_id = mapped_column(
        ForeignKey("Contact.id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
        index=True,
    )


class PinnedFile(Base):
    __tablename__ = "PinnedFile"

    file = Column(String(512), primary_key=True, index=True)


# Lowercase table names: see DocumentTree (MariaDB + macOS bind mount, error 1033).
LONG_TEXT = TEXT().with_variant(MEDIUMTEXT(), "mysql")


class MailAccount(Base):
    """Mailbox the mail client reads and sends with (IMAP/SMTP or Exchange EWS)."""

    __tablename__ = "mail_account"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    protocol: Mapped[str] = mapped_column(
        String(8), nullable=False, default="imap", server_default="imap"
    )
    color: Mapped[str] = mapped_column(
        String(7), nullable=False, default="#3b82f6", server_default="#3b82f6"
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    password: Mapped[str] = mapped_column(TEXT, nullable=False)
    imap_host: Mapped[str] = mapped_column(String(255), nullable=False)
    imap_port: Mapped[int] = mapped_column(Integer, nullable=False)
    smtp_host: Mapped[str] = mapped_column(String(255), nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False)
    last_sync: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    signature: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class MailMessage(Base):
    """One message fetched from an account folder."""

    __tablename__ = "mail_message"
    __table_args__ = (UniqueConstraint("account_id", "folder", "uid"),)

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    account_id: Mapped[str] = mapped_column(
        ForeignKey("mail_account.id", ondelete="CASCADE", onupdate="CASCADE"),
        index=True,
    )
    folder: Mapped[str] = mapped_column(String(255), nullable=False)
    uid: Mapped[int] = mapped_column(Integer, nullable=False)
    remote_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    message_id: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    thread_refs: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # First Message-ID of the conversation (References root, else own Message-ID).
    thread_root: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    sender_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    sender_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    recipients: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    cc: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    subject: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    snippet: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    body_text: Mapped[str] = mapped_column(LONG_TEXT, nullable=False, default="")
    body_html: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    attachments: Mapped[str] = mapped_column(TEXT, nullable=False, default="[]")
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="person")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_pinned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Last time flagged for the Activity feed (kept in AthenaCognis only); counts
    # as flagged until the next "Activity reset time".
    activity_flagged_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    # Logical mailbox: "inbox" (received) or "sent"; folder is the server name.
    mailbox: Mapped[str] = mapped_column(
        String(8), nullable=False, default="inbox", server_default="inbox", index=True
    )
    summary: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    needs_reply: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    suggested_action: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # Mail Preview: AI title and short summary (MailManager).
    preview_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    preview_text: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # Trash: set when deleted (hidden from every view, restorable); purged rows keep
    # only a tombstone so the sync cursor does not fetch them again.
    trashed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )
    is_purged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Header name (lowercase) → value, JSON (folder rules); None for mail stored before.
    headers: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # Total attachment size in bytes; None for mail stored before.
    attachment_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Folder rule "trash after N days": moved to the Trash at this time (naive UTC).
    trash_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )


class MailFolder(Base):
    """Server folder of an account besides the inbox and Sent (refreshed at each sync)."""

    __tablename__ = "mail_folder"
    __table_args__ = (UniqueConstraint("account_id", "name"),)

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    account_id: Mapped[str] = mapped_column(
        ForeignKey("mail_account.id", ondelete="CASCADE", onupdate="CASCADE"),
        index=True,
    )
    # Server name (IMAP) or path below the mailbox root (Exchange), like mail_message.folder.
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Order the server listed it in.
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Separator of the hierarchy levels in `name` ("/", "."), None = flat.
    delimiter: Mapped[str | None] = mapped_column(String(8), nullable=True)


class MailRule(Base):
    """Folder rule: received mail whose field matches the regex moves to a folder."""

    __tablename__ = "mail_rule"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    account_id: Mapped[str] = mapped_column(
        ForeignKey("mail_account.id", ondelete="CASCADE", onupdate="CASCADE"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    # Text matched: from, to, subject, body or any.
    field: Mapped[str] = mapped_column(String(16), nullable=False, default="any")
    # regex: `pattern` is a Python regex on `field`; ai: it describes the mail in words.
    kind: Mapped[str] = mapped_column(
        String(8), nullable=False, default="regex", server_default="regex"
    )
    # Regex (searched case-insensitively) or AI description, per `kind`.
    pattern: Mapped[str] = mapped_column(TEXT, nullable=False)
    # Target folder (mail_folder.name of the account).
    folder: Mapped[str] = mapped_column(String(255), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # Rules run in this order; the first match wins.
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Accounts the rule runs on (JSON list); None = only `account_id` (first of the list).
    account_ids: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # Condition tree (JSON: all/any groups of conditions); None = legacy kind/field/pattern.
    conditions: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # Action list (JSON: move, ai_folder, reply, forward, trash_after); None = move to folder.
    actions: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class MailRuleLog(Base):
    """What a folder rule did to one mail (Rule activity, undo)."""

    __tablename__ = "mail_rule_log"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    account_id: Mapped[str] = mapped_column(
        ForeignKey("mail_account.id", ondelete="CASCADE", onupdate="CASCADE"),
        index=True,
    )
    # Rule (no foreign key: the log outlives deleted rules).
    rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    rule_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    # Mail acted on (no foreign key: moves may replace the row).
    message_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    sender_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    subject: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    # JSON list of {type, detail, undo} per action done.
    done: Mapped[str] = mapped_column(TEXT, nullable=False, default="[]")
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MailActivityFlag(Base):
    """One flag of a message for the Activity feed (history: one per activity day)."""

    __tablename__ = "mail_activity_flag"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    message_id: Mapped[str] = mapped_column(
        ForeignKey("mail_message.id", ondelete="CASCADE", onupdate="CASCADE"),
        index=True,
    )
    flagged_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class MailSender(Base):
    """How the mail client treats one sender (VIP, muted, blocked) and its contact."""

    __tablename__ = "mail_sender"

    email: Mapped[str] = mapped_column(String(255), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    flag: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    note: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    contact_id: Mapped[str | None] = mapped_column(
        ForeignKey("Contact.id", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )


class MailOutgoing(Base):
    """Message waiting in the Outbox until the server accepted it."""

    __tablename__ = "mail_outgoing"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    account_id: Mapped[str] = mapped_column(
        ForeignKey("mail_account.id", ondelete="CASCADE", onupdate="CASCADE"),
        index=True,
    )
    # JSON lists of bare addresses.
    recipients: Mapped[str] = mapped_column(TEXT, nullable=False, default="[]")
    cc: Mapped[str] = mapped_column(TEXT, nullable=False, default="[]")
    # Blind copies (JSON list, never in the message headers), None = none.
    bcc: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    subject: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    # Written text only; signature and quote are added when sending.
    body: Mapped[str] = mapped_column(LONG_TEXT, nullable=False, default="")
    # Formatted version of `body` (inline images as data URIs), None = plain text.
    body_html: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    # JSON list of attached MailUpload ids, None = no attachment.
    attachments: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    quote: Mapped[str] = mapped_column(LONG_TEXT, nullable=False, default="")
    # Replied message (no foreign key: the original may be deleted meanwhile).
    reply_to_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Forwarded message (no foreign key), threads the forward with it.
    forward_of_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    # "queued", "sending" or "failed".
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    error: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Scheduled send time (naive UTC), None = as soon as possible.
    send_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MailDraft(Base):
    """Message saved from the compose dialog, not sent yet (Drafts box)."""

    __tablename__ = "mail_draft"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    account_id: Mapped[str] = mapped_column(
        ForeignKey("mail_account.id", ondelete="CASCADE", onupdate="CASCADE"),
        index=True,
    )
    # "new", "reply" or "forward" (compose dialog title).
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="new")
    # JSON lists of addresses as typed (may still be incomplete).
    recipients: Mapped[str] = mapped_column(TEXT, nullable=False, default="[]")
    cc: Mapped[str] = mapped_column(TEXT, nullable=False, default="[]")
    # Blind copies (JSON list, never in the message headers), None = none.
    bcc: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    subject: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    # Written text only; signature and quote are added when sending.
    body: Mapped[str] = mapped_column(LONG_TEXT, nullable=False, default="")
    # Formatted version of `body` (inline images as data URIs), None = plain text.
    body_html: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    # JSON list of attached MailUpload ids, None = no attachment.
    attachments: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    quote: Mapped[str] = mapped_column(LONG_TEXT, nullable=False, default="")
    # Replied message (no foreign key: the original may be deleted meanwhile).
    reply_to_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Forwarded message (no foreign key), threads the forward with it.
    forward_of_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    # Trash: set when deleted, removed for good after the retention period.
    trashed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )


class MailUpload(Base):
    """File attached in the compose dialog (bytes stored on disk under its id)."""

    __tablename__ = "mail_upload"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(127), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class MailPreviewTask(JobTask):
    """Mail Preview generation of one message (`file` holds the message id)."""

    __tablename__ = "mail_preview_task"


class ActivityGenerationTask(JobTask):
    """Activity generation run (`file` = "daily/<date>"); keeps the request as JSON."""

    # Lowercase: see DocumentTree.
    __tablename__ = "activity_generation_task"

    params: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class ManualActivity(Base):
    """What the user wrote they did on one local day (Markdown), for the Manual source."""

    __tablename__ = "manual_activity"

    # Local day, "YYYY-MM-DD".
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    # Naive UTC moment the entry stands at in the feed (local noon of the day).
    occurred_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    content: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AiUsage(Base):
    """Tokens one AI request used, as the provider reported them or estimated."""

    __tablename__ = "ai_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Naive UTC moment the answer ended.
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    # Provider display name (custom providers by their name).
    provider: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    # AI routing setting prefix of the feature that asked (chat, summary...).
    feature: Mapped[str] = mapped_column(String(64), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    # True when the provider did not report a count and the local tokenizer estimated it.
    estimated: Mapped[bool] = mapped_column(Boolean, nullable=False)


class NotificationLog(Base):
    """One notification delivery attempt (route × endpoint), kept for the settings log."""

    __tablename__ = "notification_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Naive UTC moment the delivery ended.
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    event: Mapped[str] = mapped_column(String(128), nullable=False)
    route: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    endpoint: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # True when the endpoint accepted the message.
    delivered: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error: Mapped[str] = mapped_column(TEXT, nullable=False, default="")


class AppNotification(Base):
    """One message delivered to the in-app bell."""

    __tablename__ = "app_notification"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Naive UTC moment it was delivered.
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    event: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    # low, normal or high.
    priority: Mapped[str] = mapped_column(String(16), nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class PushSubscription(Base):
    """One browser or installed app subscribed to Web Push."""

    __tablename__ = "push_subscription"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # SHA-256 of the endpoint: endpoints are long URLs, too long for a unique index.
    endpoint_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    endpoint: Mapped[str] = mapped_column(TEXT, nullable=False)
    p256dh: Mapped[str] = mapped_column(String(255), nullable=False)
    auth: Mapped[str] = mapped_column(String(255), nullable=False)
    user_agent: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # Naive UTC moment it was first stored.
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AuthCredential(Base):
    """App password (one row at most): its presence turns authentication on."""

    __tablename__ = "auth_credential"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # scrypt$<n>$<r>$<p>$<salt b64>$<hash b64>, never the password itself.
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # Naive UTC moment the password was set.
    updated: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AuthSession(Base):
    """One signed-in device: the cookie holds a random token, the table its SHA-256."""

    __tablename__ = "auth_session"

    # Public id, safe to show and to revoke by.
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    # Naive UTC moments.
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    user_agent: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class Device(Base):
    """One browser of the user, with its look and layout preferences (theme, widths...)."""

    __tablename__ = "device"

    # Random id, also kept in the browser's ac_device cookie.
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    label: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    user_agent: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    # Naive UTC moments.
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    # JSON object of front storage keys → string values (as localStorage holds them).
    prefs: Mapped[str] = mapped_column(TEXT, nullable=False, default="{}")


class UiPrefSet(Base):
    """Preferences not tied to one device: defaults of new devices, shared ones."""

    __tablename__ = "ui_pref_set"

    # "default" (copied into each new device) or "shared" (every device reads them).
    scope: Mapped[str] = mapped_column(String(16), primary_key=True)
    # JSON object of front storage keys → string values.
    prefs: Mapped[str] = mapped_column(TEXT, nullable=False, default="{}")


class AuthPasskey(Base):
    """WebAuthn credential that signs in without the password (needs auth enabled)."""

    __tablename__ = "auth_passkey"

    # Credential id, base64url (as the browser reports it).
    id: Mapped[str] = mapped_column(String(512), primary_key=True)
    # COSE public key, base64url.
    public_key: Mapped[str] = mapped_column(TEXT, nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # Naive UTC moments.
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_used: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
