import logging
import os
import shutil
import time
import traceback

import uvicorn
from controllers.FileManager import FileManager
from controllers.OCRManager import OCRManager
from controllers.PreviewManager import PreviewManager
from controllers.SummarizeManager import SummarizeManager
from controllers.MailManager import MailManager
from controllers.mail.outbox import OutboxSender
from controllers.mail.auto_fetch import MailAutoFetcher
from controllers.mail.idle_watch import MailIdleWatch
from controllers.mail import service as mail_service
from controllers.DocumentTreeManager import DocumentTreeManager
from controllers.ActivityGenerationManager import (
    ActivityGenerationManager,
    setup_activity_project,
    start_scheduler,
)
from controllers.TranscriptionManager import TranscriptionManager
from controllers.MeetingManager import MeetingManager
from controllers.MeetingNotesManager import MeetingNotesManager
from controllers.meetings.live import LiveTranscriber
from controllers.notifications.dispatcher import NotificationDispatcher
from controllers.notifications.scheduler import NotificationScheduler
from controllers.InsightStats import collect_insights
from dataclasses import asdict
from db import DB, ProjectFile, TagFile, Link, create_default_values, get_db
from db.migrate import (
    add_missing_columns,
    add_missing_indexes,
    enlarge_text_columns,
    widen_string_columns,
    backfill_thread_roots,
    migrate_activity_flags,
    migrate_calendar_projects,
    migrate_contact_emails,
)
from db.models import Base, CalendarRecord, Summary, Contact, Task, KanbanBoard
from fastapi import FastAPI
from pillow_heif import register_heif_opener
from sqlalchemy import func
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from utils import walk_files

app = FastAPI()
# Requests slower than this are logged.
SLOW_REQUEST_MS = 100


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start_time = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start_time) * 1000
        if duration_ms > SLOW_REQUEST_MS:
            logging.warning(
                f"Slow request: {request.method} {request.url.path} {response.status_code} - {duration_ms:.0f} ms"
            )
        return response


app.add_middleware(LoggingMiddleware)

import views.auth

# Added last = outermost: no other code runs for a refused request.
app.add_middleware(views.auth.AuthMiddleware)
app.include_router(views.auth.router)

import views.passkeys

app.include_router(views.passkeys.router)

import views.duplicates

app.include_router(views.duplicates.router)

import views.files

app.include_router(views.files.router)

import views.calendar

app.include_router(views.calendar.router)

import views.ocr

app.include_router(views.ocr.router)

import views.transcription

app.include_router(views.transcription.router)

import views.meetings

app.include_router(views.meetings.router)

import views.summarize

app.include_router(views.summarize.router)

import views.tree

app.include_router(views.tree.router)

import views.notes

app.include_router(views.notes.router)

import views.note_list

app.include_router(views.note_list.router)

import views.note_history

app.include_router(views.note_history.router)

import views.note_assets

app.include_router(views.note_assets.router)

import views.ollama

app.include_router(views.ollama.router)

import views.projects

app.include_router(views.projects.router)

import views.tags

app.include_router(views.tags.router)

import views.stockpile

app.include_router(views.stockpile.router)

import views.chat

app.include_router(views.chat.router)

import views.link

app.include_router(views.link.router)

import views.tasks

app.include_router(views.tasks.router)

import views.utils

app.include_router(views.utils.router)

import views.settings

app.include_router(views.settings.router)

import views.devices

app.include_router(views.devices.router)

import views.contacts

app.include_router(views.contacts.router)

import views.preview

app.include_router(views.preview.router)

import views.pinned

app.include_router(views.pinned.router)

import views.research

app.include_router(views.research.router)

import views.usage

app.include_router(views.usage.router)

import views.ai_models

app.include_router(views.ai_models.router)

import views.ai_usage

app.include_router(views.ai_usage.router)

import views.mail

app.include_router(views.mail.router)

import views.mail_preview

app.include_router(views.mail_preview.router)

import views.activity

app.include_router(views.activity.router)

import views.manual_activity

app.include_router(views.manual_activity.router)

import views.activity_generation

app.include_router(views.activity_generation.router)

import views.daily_text

app.include_router(views.daily_text.router)

import views.update

app.include_router(views.update.router)

import views.timeline

app.include_router(views.timeline.router)

import views.notifications

app.include_router(views.notifications.router)

import views.remote_access

app.include_router(views.remote_access.router)


def du_size(path: str) -> int:
    """Approximate `du -sb path` (sum of file sizes, no symlink following)."""
    total = 0
    stack = [path]
    while stack:
        p = stack.pop()
        try:
            with os.scandir(p) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except Exception:
                        pass
        except NotADirectoryError:
            try:
                total += os.lstat(p).st_size
            except Exception:
                pass
        except FileNotFoundError:
            pass
        except PermissionError:
            pass
    return total


@app.get("/metrics")
def metrics():
    db = get_db()
    try:
        files = walk_files()
        nbr_calendars, nbr_hours = db.query(
            func.count(CalendarRecord.id), func.coalesce(func.sum(CalendarRecord.time_spent), 0)
        ).one()
        nbr_summaries = db.query(func.count(Summary.file)).scalar()
        nbr_links = db.query(func.count()).select_from(Link).scalar()
        nbr_contacts = db.query(func.count(Contact.id)).scalar()
        nbr_tasks = db.query(func.count(Task.id)).scalar()
        nbr_kanban_boards = db.query(func.count(KanbanBoard.id)).scalar()
        nbr_validated_tasks = db.query(func.count(Task.id)).filter(Task.completed.isnot(None)).scalar()
        insights = asdict(collect_insights(db))
        # Count files per project
        files_per_project = dict(
            db.query(ProjectFile.project, func.count(ProjectFile.file))
            .group_by(ProjectFile.project)
            .all()
        )
        files_per_project = sorted(
            files_per_project.items(), key=lambda x: x[1], reverse=True
        )

        file_type_counts = {}
        for file in files:
            ext = os.path.splitext(file)[1].lower()
            if ext not in file_type_counts:
                file_type_counts[ext] = 0
            file_type_counts[ext] += 1
        file_type_counts = sorted(
            file_type_counts.items(), key=lambda x: x[1], reverse=True
        )

        # Count files per tag
        files_per_tag = dict(
            db.query(TagFile.tag, func.count(TagFile.file)).group_by(TagFile.tag).all()
        )
        files_per_tag = sorted(files_per_tag.items(), key=lambda x: x[1], reverse=True)

        # Set of all file names
        all_files = set(files)

        # Files with tags
        tagged_files = set(row[0] for row in db.query(TagFile.file).distinct())

        # Files in projects
        project_files = set(row[0] for row in db.query(ProjectFile.file).distinct())

        # Files with no tag or no project
        no_tag = list(all_files - tagged_files)
        no_project = list(all_files - project_files)

        back_size = (
            du_size("/root/.cache")
            + du_size("/root/.paddle")
            + du_size("/root/.paddleocr")
        )
        ollama_size = du_size("/ollama")
        mysql_size = du_size("/mysql")
        files_size = du_size("/shared")

        # Mount size at /shared (total capacity, not free)
        total, used, free = shutil.disk_usage("/shared")

    except Exception as e:
        logging.error(f"Error retrieving metrics: {str(e)}")
        db.rollback()
        logging.error(traceback.format_exc())
        return {"error": str(e)}
    finally:
        db.close()

    return {
        "nbr_calendars": int(nbr_calendars),
        "nbr_hours": float(nbr_hours),
        "nbr_projects": len(files_per_project),
        "nbr_tags": len(files_per_tag),
        "nbr_files": len(all_files),
        "nbr_summaries": nbr_summaries,
        "nbr_links": nbr_links,
        "nbr_contacts": nbr_contacts,
        "nbr_tasks": nbr_tasks,
        "nbr_kanban_boards": nbr_kanban_boards,
        "nbr_validated_tasks": nbr_validated_tasks,
        "files_per_project": files_per_project,
        "files_per_tag": files_per_tag,
        "files_without_tag": len(no_tag),
        "files_without_project": len(no_project),
        "file_type_counts": file_type_counts,
        "insights": insights,
        "disk_usage": {  # bytes
            "total": total,  # total size of the /shared mount
            "available": free,  # available space in bytes
            "other": used - (back_size + ollama_size + mysql_size + files_size),
            "back": back_size,  # size of .cache + .paddle + .paddleocr
            "ollama": ollama_size,
            "mysql": mysql_size,
            "files": files_size,
        },
    }


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
    )
    Base.metadata.create_all(bind=DB().engine)
    add_missing_columns(DB().engine)
    add_missing_indexes(DB().engine)
    widen_string_columns(DB().engine)
    enlarge_text_columns(DB().engine)
    backfill_thread_roots(DB().engine)
    migrate_activity_flags(DB().engine)
    migrate_calendar_projects(DB().engine)
    migrate_contact_emails(DB().engine)
    create_default_values()
    setup_activity_project()

    FileManager.setup()

    register_heif_opener()
    for job_manager in (
        TranscriptionManager,
        MeetingManager,
        MeetingNotesManager,
        SummarizeManager,
        MailManager,
        DocumentTreeManager,
        OCRManager,
        PreviewManager,
        ActivityGenerationManager,
    ):
        job_manager.start()
    start_scheduler()
    LiveTranscriber.start(views.settings.get_setting)
    mail_service.NEW_MAIL_HOOK = MailManager.queue_new_mail
    OutboxSender.start()
    MailAutoFetcher.start(views.settings.get_setting)
    MailIdleWatch.start(views.settings.get_setting)
    NotificationDispatcher.start(views.settings.get_setting)
    NotificationScheduler.start(views.settings.get_setting)

    # if len(list_models()) == 0:
    #     pull_model(get_setting("summarization_model"))

    uvicorn.run(app, host="0.0.0.0", port=80)
