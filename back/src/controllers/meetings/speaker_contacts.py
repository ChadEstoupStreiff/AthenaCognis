"""People (contacts) linked to meeting speakers: pick, match by name or voice, auto-link by name."""

import json
import logging
from typing import Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from controllers.meetings import store, voice_store
from controllers.meetings.speaker_refs import NameGuess
from controllers.meetings.voiceprints import (
    MATCH_SURE,
    VoiceMatch,
    assign,
    dump_json,
    load_scores,
    load_voices,
    voice_evidence,
)
from db import Contact, Meeting, get_db

logger = logging.getLogger(__name__)


def find_contact(db: Session, name: str) -> Optional[Contact]:
    """
    Find a person by name, case ignored

    Args:
        db (Session): session
        name (str): name
    Returns:
        Optional[Contact]: first match, None when nobody has that name
    """
    return db.query(Contact).filter(func.lower(Contact.name) == name.strip().lower()).first()


def contact_for(db: Session, contact_id: Optional[str], name: str) -> Optional[Contact]:
    """
    Get the person to link: the one picked, else the one with that name (never created)

    Args:
        db (Session): session
        contact_id (Optional[str]): person picked in the list
        name (str): name typed
    Returns:
        Optional[Contact]: person, None when nobody has that name
    Raises:
        LookupError: when the picked person does not exist
    """
    if not contact_id:
        return find_contact(db, name) if name.strip() else None
    contact = db.get(Contact, contact_id)
    if contact is None:
        raise LookupError(f"Person {contact_id} not found.")
    return contact


def learn_voice(db: Session, meeting: Meeting, label: str, contact: Optional[Contact]) -> None:
    """
    Learn the person's voice from a speaker the user linked, or forget it when unlinked

    Args:
        db (Session): session (committed by the caller)
        meeting (Meeting): meeting row
        label (str): speaker label
        contact (Optional[Contact]): person, None when unlinked
    Returns:
        None
    """
    voice = load_voices(meeting.speaker_voices).get(label)
    if contact is None or voice is None:
        voice_store.drop_print(db, meeting.id, label)
        return
    voice_store.save_print(db, str(contact.id), meeting.id, label, voice)


def set_link(
    db: Session,
    meeting: Meeting,
    label: str,
    contact: Optional[Contact],
    name: str = "",
    learn: bool = True,
) -> None:
    """
    Link a speaker to a person (their name kept as a fallback), or give it a plain name

    Args:
        db (Session): session (committed by the caller)
        meeting (Meeting): meeting row
        label (str): speaker label
        contact (Optional[Contact]): person, None for a plain name
        name (str): plain name without a person, empty to unname
        learn (bool): the user chose it: learn (or forget) the voice; False for a voice match
    Returns:
        None
    """
    names = store.load_names(meeting.speakers)
    links = store.load_names(meeting.speaker_contacts)
    guesses = store.load_guesses(meeting.speaker_guesses)
    scores = load_scores(meeting.speaker_matches)
    guesses.pop(label, None)
    scores.pop(label, None)
    plain = name.strip()[: store.MAX_SPEAKER_NAME_LENGTH]
    if contact is None:
        links.pop(label, None)
        if plain:
            names[label] = plain
        else:
            names.pop(label, None)
    else:
        names[label] = str(contact.name)
        links[label] = str(contact.id)
    meeting.speakers = json.dumps(names)
    meeting.speaker_contacts = json.dumps(links)
    meeting.speaker_guesses = store.dump_guesses(guesses)
    meeting.speaker_matches = dump_json(scores)
    if learn:
        learn_voice(db, meeting, label, contact)


def link_speaker(meeting_id: str, label: str, contact_id: Optional[str], name: str) -> None:
    """
    Name a speaker: a person picked or found by name (case ignored), else a plain name; empty unnames

    Args:
        meeting_id (str): meeting id
        label (str): speaker label
        contact_id (Optional[str]): person picked in the list
        name (str): name typed
    Returns:
        None
    Raises:
        store.MeetingNotFoundError: when the meeting is missing
        LookupError: when the picked person does not exist
    """
    with get_db() as db:
        meeting = store.require(db, meeting_id)
        set_link(db, meeting, label, contact_for(db, contact_id, name), name)
        db.commit()


def auto_link(contact_id: str) -> int:
    """
    Link a person to the unlinked speakers already named like them, case ignored

    Args:
        contact_id (str): person created or renamed
    Returns:
        int: speakers linked
    """
    linked = 0
    with get_db() as db:
        contact = db.get(Contact, contact_id)
        if contact is None or not str(contact.name or "").strip():
            return 0
        wanted = str(contact.name).strip().lower()
        meetings = db.query(Meeting).filter(Meeting.speakers.isnot(None)).all()
        for meeting in meetings:
            links = store.load_names(meeting.speaker_contacts)
            for label, name in store.load_names(meeting.speakers).items():
                if label not in links and name.strip().lower() == wanted:
                    set_link(db, meeting, label, contact)
                    links[label] = contact_id
                    linked += 1
        db.commit()
    if linked:
        logger.info("Meetings >> person %s linked to %d speaker(s)", contact_id, linked)
    return linked


def apply_match(db: Session, meeting: Meeting, label: str, match: VoiceMatch) -> bool:
    """
    Link a speaker to the person they sound like (sure match), else suggest them ("Ada?")

    Args:
        db (Session): session (committed by the caller)
        meeting (Meeting): meeting row
        label (str): speaker label
        match (VoiceMatch): best person
    Returns:
        bool: True when linked, False when only suggested or the person is gone
    """
    contact = db.get(Contact, match.contact_id)
    if contact is None:
        return False
    if match.score < MATCH_SURE:
        guesses = store.load_guesses(meeting.speaker_guesses)
        guesses[label] = NameGuess(str(contact.name), voice_evidence(match.score))
        meeting.speaker_guesses = store.dump_guesses(guesses)
        return False
    set_link(db, meeting, label, contact, learn=False)
    scores = load_scores(meeting.speaker_matches)
    scores[label] = match.score
    meeting.speaker_matches = dump_json(scores)
    return True


def link_by_voice(meeting_id: str) -> Dict[str, VoiceMatch]:
    """
    Recognize the unnamed speakers of a meeting from the voices of known people

    Args:
        meeting_id (str): meeting id
    Returns:
        Dict[str, VoiceMatch]: match per label (linked or suggested)
    Raises:
        store.MeetingNotFoundError: when the meeting is missing
    """
    with get_db() as db:
        meeting = store.require(db, meeting_id)
        named = store.load_names(meeting.speakers)
        voices = {
            label: voice
            for label, voice in load_voices(meeting.speaker_voices).items()
            if not named.get(label, "").strip()
        }
        if not voices:
            return {}
        matches = assign(voices, voice_store.prints_by_contact(db, exclude_meeting=meeting_id))
        linked = sum(apply_match(db, meeting, label, match) for label, match in matches.items())
        db.commit()
    if matches:
        logger.info("Meetings >> %s: %d speaker(s) recognized, %d linked", meeting_id, len(matches), linked)
    return matches
