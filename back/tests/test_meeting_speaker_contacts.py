import io
from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.meetings import speaker_contacts, store
from controllers.meetings.speaker_refs import NameGuess
from controllers.meetings.transcript import Segment
from db import Contact

LINES = [Segment(0.0, 2.0, "Hi.", "SPEAKER_00"), Segment(2.0, 4.0, "Hello.", "SPEAKER_01")]


@pytest.fixture
def meeting_id(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """
    Create a meeting with two speakers

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        str: meeting id
    """
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path)
    meeting = store.create_upload("call.mp3", io.BytesIO(b"x"))
    store.store_result(meeting, LINES, "en", 4.0)
    return meeting


def add_contact(session_factory: SessionFactory, name: str) -> str:
    """
    Add a person

    Args:
        session_factory (SessionFactory): test database
        name (str): name
    Returns:
        str: contact id
    """
    with session_factory() as db:
        contact = Contact(name=name, notes="")
        db.add(contact)
        db.commit()
        return str(contact.id)


def rename_contact(session_factory: SessionFactory, contact_id: str, name: str) -> None:
    """
    Rename a person

    Args:
        session_factory (SessionFactory): test database
        contact_id (str): contact id
        name (str): new name
    Returns:
        None
    """
    with session_factory() as db:
        contact = db.get(Contact, contact_id)
        assert contact is not None
        contact.name = name
        db.commit()


def test_picked_person_names_the_speaker_and_follows_renames(
    meeting_id: str, session_factory: SessionFactory
) -> None:
    ada = add_contact(session_factory, "Ada")
    store.save_guesses(meeting_id, {"SPEAKER_00": NameGuess("Eve", "")})
    speaker_contacts.link_speaker(meeting_id, "SPEAKER_00", ada, "")
    view = store.get_view(meeting_id)
    assert view.speakers == {"SPEAKER_00": "Ada"}
    assert view.speaker_contacts == {"SPEAKER_00": ada}
    assert view.speaker_guesses == {}
    rename_contact(session_factory, ada, "Ada Lovelace")
    assert store.get_view(meeting_id).speakers == {"SPEAKER_00": "Ada Lovelace"}
    assert store.speaker_names(store.get_meeting(meeting_id)) == {"SPEAKER_00": "Ada Lovelace"}


def test_typed_name_links_a_person_case_ignored_else_stays_plain(
    meeting_id: str, session_factory: SessionFactory
) -> None:
    ada = add_contact(session_factory, "Ada")
    speaker_contacts.link_speaker(meeting_id, "SPEAKER_00", None, " ada ")
    speaker_contacts.link_speaker(meeting_id, "SPEAKER_01", None, "Bob")
    view = store.get_view(meeting_id)
    assert view.speaker_contacts == {"SPEAKER_00": ada}
    assert view.speakers == {"SPEAKER_00": "Ada", "SPEAKER_01": "Bob"}
    with session_factory() as db:
        assert db.query(Contact).count() == 1


def test_empty_choice_unlinks_and_deleted_people_keep_their_last_name(
    meeting_id: str, session_factory: SessionFactory
) -> None:
    ada = add_contact(session_factory, "Ada")
    speaker_contacts.link_speaker(meeting_id, "SPEAKER_00", ada, "")
    speaker_contacts.link_speaker(meeting_id, "SPEAKER_01", ada, "")
    speaker_contacts.link_speaker(meeting_id, "SPEAKER_01", None, "")
    with session_factory() as db:
        contact = db.get(Contact, ada)
        db.delete(contact)
        db.commit()
    view = store.get_view(meeting_id)
    assert view.speakers == {"SPEAKER_00": "Ada"}
    assert view.speaker_contacts == {"SPEAKER_00": ada}


def test_unknown_person_is_refused(meeting_id: str) -> None:
    with pytest.raises(LookupError):
        speaker_contacts.link_speaker(meeting_id, "SPEAKER_00", "nobody", "")


def test_new_or_renamed_person_links_speakers_named_like_them(
    meeting_id: str, session_factory: SessionFactory
) -> None:
    store.rename_speakers(meeting_id, {"SPEAKER_00": "GRACE", "SPEAKER_01": "Alan"})
    grace = add_contact(session_factory, "Grace")
    assert speaker_contacts.auto_link(grace) == 1
    assert speaker_contacts.auto_link(grace) == 0
    other = add_contact(session_factory, "Someone")
    rename_contact(session_factory, other, "alan")
    assert speaker_contacts.auto_link(other) == 1
    view = store.get_view(meeting_id)
    assert view.speaker_contacts == {"SPEAKER_00": grace, "SPEAKER_01": other}
    assert view.speakers == {"SPEAKER_00": "Grace", "SPEAKER_01": "alan"}


def test_typing_a_name_by_hand_unlinks_the_person(meeting_id: str, session_factory: SessionFactory) -> None:
    ada = add_contact(session_factory, "Ada")
    speaker_contacts.link_speaker(meeting_id, "SPEAKER_00", ada, "")
    store.rename_speakers(meeting_id, {"SPEAKER_00": "Someone else"})
    view = store.get_view(meeting_id)
    assert view.speaker_contacts == {}
    assert view.speakers == {"SPEAKER_00": "Someone else"}
