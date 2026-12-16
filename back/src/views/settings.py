import json
import logging
import traceback
from typing import Any

from controllers.notifications import defaults as notification_defaults
from db import Setting, get_db
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from tools.prompts import get_prompt

router = APIRouter(tags=["Settings"])

default_settings = {
    "auth_session_days": 30,  # lifetime of a sign-in (auth cookie), 1-365
    "auth_session_sliding": True,  # each visit restarts the lifetime
    "auth_cookie_secure": False,  # cookie sent over HTTPS only (enable behind TLS)
    # "summarization_model": "llama3.2:3b",
    # "summarization_model": "llama3.1:8b",
    "search_limit": 50,
    "search_default_timeframe_days": 30,
    "explorer_default_representation_mode": 1,  # 0: grid, 1: list, 2: table
    "projects_default_representation_mode": 1,  # 0: grid, 1: list, 2: table
    "chat_files_default_representation_mode": 0, # 0: grid, 1: list, 2: table
    "link_files_default_representation_mode": 0, # 0: grid, 1: list, 2: table
    "target_hourly_working_time": 7.5,
    "enable_auto_ocr": True,
    "enable_auto_transcription": True,
    "enable_auto_summary": True,
    "ollama_server": "http://ollama:11434",
    "blip_type": "local",
    "blip_model": "llava:7b",
    "ocr_type": "paddle",
    "ocr_model": "llava:7b",
    "transcription_type": "local",
    "transcription_model": "small",  # faster-whisper size of "local" (meetings pipeline)
    "transcription_language": "",  # language code, empty = detect
    "transcription_diarization": True,  # speaker names in library transcripts
    "transcription_pyannote_model": "pyannote/speaker-diarization-3.1",
    "meeting_hf_token": "",  # Hugging Face token (pyannote models are gated)
    "meeting_whisper_model": "small",  # faster-whisper size, live and final pass
    "meeting_language": "",  # language code, empty = detect
    "meeting_pyannote_model": "pyannote/speaker-diarization-3.1",
    "meeting_notes_outputs": ["summary", "notes", "speakers", "todos"],  # AI texts per meeting
    "meeting_notes_auto": True,  # write the AI notes after each final pass
    "meeting_tag": "",  # library audio and video carrying this tag are listed as meetings
    "summarization_type": "llama",
    "summarization_model": "llama3.2:1b",
    "chat_type": "llama",
    "chat_model": "llama3.2:1b",
    "refractor_type": "llama",
    "refractor_model": "llama3.2:1b",
    "auto_display_file_size_limit": 10,  # 10Mb
    "enable_auto_preview": True,
    "preview_quality": "medium",  # low=144p, medium=360p, high=720p
    "preview_text_chars": 300,
    "preview_zip_subfiles": 15,
    "link_type": "llama",
    "link_model": "llama3.2:1b",
    "mistral_api_key": "",
    "openai_api_key": "",
    "gemini_api_key": "",
    "groq_api_key": "",
    "anthropic_api_key": "",
    "deepseek_api_key": "",
    "custom_providers": [],
    "telemetry_enabled": None,
    "telemetry_uuid": "",
    "telemetry_last_sent": "",
    "chat_user_description": "",
    "chat_custom_instructions": "",  # added to the assistant system prompt
    "ai_style_instruction": get_prompt("style.default_instruction"),
    "research_subject": "",
    "research_type": "llama",
    "research_model": "llama3.2:1b",
    "mail_type": "llama",
    "mail_model": "llama3.2:1b",
    "mail_auto_preview": True,
    "mail_auto_preview_boxes": ["priority", "inbox"],
    "mail_auto_download_images": False,
    "mail_activity_reset_time": "04:00",
    "mail_auto_fetch": True,  # sync every account in the background
    "mail_auto_fetch_minutes": 5,  # minutes between two background syncs
    "mail_pinned_first": True,  # pinned mail heads every mailbox list (front-only)
    "mail_thread_newest_first": True,  # newest message on top of a conversation (front-only)
    "mail_collapse_signature": False,  # signatures behind the quote "•••" button (front-only)
    "mail_nav_badge": True,  # unread inbox count on the Mail rail entry (front-only)
    "mail_trash_retention_days": 30,  # deleted mail and drafts kept in the Trash  # flags before it count for the day before
    "work_max_visible_columns": 6,  # board columns sharing the width; more scroll (front-only)
    "work_card_inline": ["projects", "tags", "people"],  # rendered on cards, others in details (front-only)
    "home_daily_text_enabled": True,  # daily text at the top of Home (front-only)
    "home_daily_text_kind": "quote",  # greeting | motivation | quote | joke (front-only)
    "home_daily_text_language": "en",  # fr | en (front-only)
    "notes_default_layout": "rich",  # edit | split | preview | rich (front-only)
    "api_ninjas_api_key": "",  # optional, extra English quotes and motivation
    "blagues_api_token": "",  # optional, extra French jokes
    "nav_order": [],  # sidebar routes in display order (front-only)
    "nav_hidden": [],  # sidebar routes hidden from the rail (front-only)
    "research_default_scope": "library",  # library | recent | subject | custom
    "research_default_period": "1",  # months back, or "custom"
    "chat_max_concurrent_generations": 3,
    "chat_llm_timeout_seconds": 300,
    "chat_rag_enabled": True,  # master switch: off = no retrieval anywhere in the assistant
    "chat_rag_auto_index": True,  # index a file for retrieval when its summary finishes
    "chat_tools_enabled": True,  # master switch: off = the assistant never calls tools
    "chat_tools_allow_write": True,  # offer tools that create tasks, log time, link files
    "chat_answer_token_budget": 0,  # tokens the model may write in one answer (0: no limit)
    "chat_answer_minutes": 0,  # minutes one answer may take (0: no limit)
    "chat_self_check": False,  # review an answer that used tools before giving it
    "chat_thinking_effort": "default",  # default (provider's own), off, low, medium, high or max
    "chat_native_tools": True,  # declare tools through the provider's API (off: ```tool blocks in the text)
    # Approval per tool, "ask" | "auto" (front-only); unlisted tools ask first.
    "chat_tools_approval": {
        "get_chat_context": "auto",
        "read_item": "auto",
        "edit_chat_context": "auto",
        "create_temp_file": "auto",
    },
    # Tool names unticked in the composer Tools popup (front-only): edit actions start off.
    "chat_tools_disabled": ["create_task", "log_time", "link_file_to_project", "forward_mail", "send_mail_draft"],
    "chat_auto_title": True,  # the AI names and describes conversations, and renames them when the topic drifts
    "upload_duplicate_check": True,
    "notifications_enabled": True,  # master switch: off = no event is sent anywhere
    # Destinations and routing, see controllers/notifications/defaults.py
    "notification_endpoints": notification_defaults.DEFAULT_ENDPOINTS,
    "notification_routes": notification_defaults.DEFAULT_ROUTES,
    **notification_defaults.DEFAULT_SETTINGS,
    "chat_presets": [
        [
            "📄 Generate Academic Summary",
            "Summarize this document as a formal academic abstract of no more than 250 words. Focus on the research objectives, key methods, major findings, and main conclusions. Use precise scientific language and avoid generalities.",
        ],
        [
            "📝 Create Publication Draft",
            "Transform the content of this document into a structured scientific manuscript. Include the following labeled sections: Introduction (with background and research question), Methods (detailing experimental or analytical techniques), Results (highlighting key quantitative/qualitative findings), and Discussion (interpreting the results and situating them in the existing literature). Aim for clarity, scientific rigor, and logical flow.",
        ],
        [
            "📰 Generate Newsletter",
            "Write a clear and engaging newsletter article (max 300 words) summarizing the key takeaways of this document. Use accessible language for an educated but non-specialist audience. Highlight the problem addressed, the main result, and its implications or applications.",
        ],
        [
            "🎯 Write Conference Poster Text",
            "Extract the essential content needed for a scientific conference poster. Provide a concise and compelling version of the Title, Introduction (2–3 sentences), Methods (1–2 sentences), Key Results (bullet points), and Conclusion/Takeaway message (1–2 sentences). Prioritize clarity and visual-friendly formatting.",
        ],
        [
            "📊 Make Slide Outline",
            "Create a slide-by-slide outline for a scientific or technical presentation based on this document. Specify slide titles and bullet points per slide. Organize content logically: Introduction, Background, Objectives, Methods, Results, Discussion, and Conclusion. Include a final slide for future directions or questions.",
        ],
        [
            "📢 Create Social Media Post",
            "Generate a tweet (280 characters max) and a LinkedIn post (around 600 characters) that summarize the main findings or message of this document. Make them informative, engaging, and suitable for a scientific audience. Optionally include hashtags or a call to action.",
        ],
        [
            "💼 Draft Résumé Section",
            "Extract relevant experience, responsibilities, techniques used, and achievements from this document to write a CV/résumé section. Format as bullet points under a suitable heading. Tailor the phrasing for academic, scientific, or technical job applications.",
        ],
        [
            "✍️ Write Blog Article",
            "Turn this document into an accessible, well-structured blog article (around 500 words) aimed at a general science-literate audience. Explain the background, main question, key findings, and their broader significance. Use clear language and an engaging tone while preserving scientific accuracy.",
        ],
        [
            "📬 Summarize for Supervisor",
            "Write a short, professional update message to a PhD or project supervisor, summarizing the main progress, findings, or conclusions of this document. Focus on clarity, technical accuracy, and efficient communication. Limit to 150–200 words.",
        ],
        [
            "🗞️ Generate Press Release",
            "Write a press release (around 300 words) for a general audience based on this document. Start with a compelling headline and opening paragraph. Emphasize the problem addressed, what was discovered, and why it matters. Avoid jargon, and include a quote from a fictional spokesperson or lead researcher if appropriate.",
        ],
    ],
}


def format_value(value: Any) -> str:
    """
    Format the value based on its type.
    """
    if isinstance(value, bool):
        return f"bool:{str(value).lower()}"
    elif isinstance(value, int):
        return f"int:{value}"
    elif isinstance(value, str):
        if value.startswith("{") or value.startswith("["):
            return f"json:{value}"
        return f"str:{value.strip()}"
    return f"json:{json.dumps(value)}"  # Default to JSON format for other types


def parse_value(value: str) -> Any:
    """
    Parse the value from the database to its appropriate type.
    """
    if value.startswith("bool:"):
        return value[5:].lower() in ("true", "1", "yes")
    elif value.startswith("int:"):
        return int(value[4:])
    elif value.startswith("str:"):
        return value[4:].strip()
    return json.loads(value[5:])  # Default to JSON parsing for other types


def get_setting(key: str, default=None):
    """
    Get a setting value by key, returning the default if not found.
    """
    db = get_db()
    try:
        setting = db.query(Setting).filter(Setting.key == key).first()
        return (
            parse_value(setting.value)
            if setting
            else default_settings.get(key, default)
        )
    except Exception as e:
        logging.error(f"Error retrieving setting {key}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500, detail=f"Error retrieving setting {key}: {str(e)}"
        )
    finally:
        db.close()


# MARK: SETTINGS


@router.get("/settings/{key}")
def get_setting_value(key: str):
    """
    Get a specific setting value by key.
    """
    try:
        value = get_setting(key)
        if value is None:
            raise HTTPException(status_code=404, detail=f"Setting {key} not found.")
        return value
    except HTTPException as e:
        raise e
    except Exception as e:
        logging.error(f"Error retrieving setting {key}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500, detail=f"Error retrieving setting {key}: {str(e)}"
        )


class SettingValue(BaseModel):
    value: Any


@router.post("/settings/{key}")
def set_setting_value(key: str, body: SettingValue):
    """
    Set a specific setting value by key.
    """
    db = get_db()
    try:
        setting = db.query(Setting).filter(Setting.key == key).first()
        if setting:
            setting.value = format_value(body.value)
        else:
            new_setting = Setting(key=key, value=format_value(body.value))
            db.add(new_setting)
        db.commit()
        return {"message": "Setting updated successfully."}
    except Exception as e:
        db.rollback()
        logging.error(f"Error updating setting {key}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500, detail=f"Error updating setting {key}: {str(e)}"
        )
    finally:
        db.close()


@router.get("/settings")
def get_settings():
    """
    Get the current settings.
    """
    db = get_db()
    try:
        result = {
            setting.key: parse_value(setting.value)
            for setting in db.query(Setting).all()
        }
        for key, value in default_settings.items():
            if key not in result:
                result[key] = value
        return result
    except Exception as e:
        logging.error(f"Error retrieving settings: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500, detail=f"Error retrieving settings: {str(e)}"
        )
    finally:
        db.close()


@router.post("/settings")
def set_settings(settings: dict):
    """
    Set the current settings.
    """
    db = get_db()
    try:
        for key, value in settings.items():
            setting = db.query(Setting).filter(Setting.key == key).first()
            if setting:
                setting.value = format_value(value)
            else:
                new_setting = Setting(key=key, value=format_value(value))
                db.add(new_setting)
        db.commit()
        return {"message": "Settings updated successfully."}
    except Exception as e:
        db.rollback()
        logging.error(f"Error updating settings: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500, detail=f"Error updating settings: {str(e)}"
        )
    finally:
        db.close()
