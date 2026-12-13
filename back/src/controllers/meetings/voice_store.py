"""Stored voice samples of people (VoicePrint rows), learned from linked meeting speakers."""

import json
from datetime import datetime
from typing import Collection, Dict, List

from sqlalchemy.orm import Session

from controllers.meetings.voiceprints import MAX_PRINTS_PER_CONTACT, Vector, load_vector
from db import VoicePrint


def drop_print(db: Session, meeting_id: str, label: str) -> None:
    """
    Forget the sample learned from a meeting speaker

    Args:
        db (Session): session (committed by the caller)
        meeting_id (str): meeting id
        label (str): speaker label
    Returns:
        None
    """
    db.query(VoicePrint).filter(VoicePrint.meeting_id == meeting_id, VoicePrint.label == label).delete()


def trim_prints(db: Session, contact_id: str) -> None:
    """
    Keep the newest MAX_PRINTS_PER_CONTACT samples of a person

    Args:
        db (Session): session (committed by the caller)
        contact_id (str): person id
    Returns:
        None
    """
    rows = (
        db.query(VoicePrint)
        .filter(VoicePrint.contact_id == contact_id)
        .order_by(VoicePrint.created.desc(), VoicePrint.id.desc())
        .all()
    )
    for row in rows[MAX_PRINTS_PER_CONTACT:]:
        db.delete(row)


def save_print(db: Session, contact_id: str, meeting_id: str, label: str, vector: Vector) -> None:
    """
    Learn a person's voice from a meeting speaker (replaces what that speaker taught before)

    Args:
        db (Session): session (committed by the caller)
        contact_id (str): person id
        meeting_id (str): meeting id
        label (str): speaker label
        vector (Vector): speaker voice
    Returns:
        None
    """
    drop_print(db, meeting_id, label)
    db.add(
        VoicePrint(
            contact_id=contact_id,
            meeting_id=meeting_id,
            label=label,
            vector=json.dumps(vector),
            created=datetime.now(),
        )
    )
    db.flush()
    trim_prints(db, contact_id)


def detach_prints(db: Session, meeting_id: str) -> None:
    """
    Keep the samples of a meeting whose speakers are detected again, no longer tied to a label

    Args:
        db (Session): session (committed by the caller)
        meeting_id (str): meeting id
    Returns:
        None
    """
    db.query(VoicePrint).filter(VoicePrint.meeting_id == meeting_id).update(
        {VoicePrint.meeting_id: None, VoicePrint.label: None}
    )


def prints_by_contact(db: Session, exclude_meeting: str = "") -> Dict[str, List[Vector]]:
    """
    Get every known voice sample, per person

    Args:
        db (Session): session
        exclude_meeting (str): meeting whose own samples are left out
    Returns:
        Dict[str, List[Vector]]: samples per contact id
    """
    query = db.query(VoicePrint.contact_id, VoicePrint.meeting_id, VoicePrint.vector)
    prints: Dict[str, List[Vector]] = {}
    for contact_id, meeting_id, raw in query.all():
        if exclude_meeting and meeting_id == exclude_meeting:
            continue
        vector = load_vector(json.loads(raw))
        if vector is not None:
            prints.setdefault(str(contact_id), []).append(vector)
    return prints


def count_prints(db: Session, contact_id: str) -> int:
    """
    Count the voice samples of a person

    Args:
        db (Session): session
        contact_id (str): person id
    Returns:
        int: samples
    """
    return db.query(VoicePrint).filter(VoicePrint.contact_id == contact_id).count()


def forget_contacts(db: Session, contact_ids: Collection[str]) -> int:
    """
    Delete every voice sample of some people

    Args:
        db (Session): session (committed by the caller)
        contact_ids (Collection[str]): person ids
    Returns:
        int: samples deleted
    """
    return (
        db.query(VoicePrint)
        .filter(VoicePrint.contact_id.in_(list(contact_ids)))
        .delete(synchronize_session=False)
    )
