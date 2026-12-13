import io
from pathlib import Path
from typing import Callable, Dict, List

import pytest
from conftest import SessionFactory

from controllers.meetings import speaker_contacts, store, voice_store
from controllers.meetings.transcript import Segment
from db import Contact, VoicePrint

LINES = [Segment(0.0, 2.0, "Hi.", "SPEAKER_00"), Segment(2.0, 4.0, "Hello.", "SPEAKER_01")]
ADA_VOICE = [1.0, 0.0, 0.0]
BOB_VOICE = [0.0, 1.0, 0.0]
MakeMeeting = Callable[[Dict[str, List[float]]], str]
# Close to Ada (similarity ~0.66): suggested, not linked.
ADA_LIKE = [0.66, 0.0, 0.75]


@pytest.fixture
def new_meeting(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> MakeMeeting:
    """
    Make meetings whose two speakers have given voices

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        MakeMeeting: voices → meeting id
    """
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path)

    def make(voices: Dict[str, List[float]]) -> str:
        """
        Create a meeting with voices

        Args:
            voices (Dict[str, List[float]]): voice per label
        Returns:
            str: meeting id
        """
        meeting = store.create_upload("call.mp3", io.BytesIO(b"x"))
        store.store_result(meeting, LINES, "en", 4.0, voices)
        return meeting

    return make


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


def prints_of(session_factory: SessionFactory, contact_id: str) -> int:
    """
    Count a person's voice samples

    Args:
        session_factory (SessionFactory): test database
        contact_id (str): contact id
    Returns:
        int: samples
    """
    with session_factory() as db:
        return voice_store.count_prints(db, contact_id)


def test_linking_learns_and_unlinking_forgets(new_meeting: MakeMeeting, session_factory: SessionFactory) -> None:
    ada = add_contact(session_factory, "Ada")
    meeting = new_meeting({"SPEAKER_00": ADA_VOICE})
    speaker_contacts.link_speaker(meeting, "SPEAKER_00", ada, "")
    speaker_contacts.link_speaker(meeting, "SPEAKER_00", ada, "")
    assert prints_of(session_factory, ada) == 1
    speaker_contacts.link_speaker(meeting, "SPEAKER_00", None, "")
    assert prints_of(session_factory, ada) == 0


def test_speaker_without_voice_teaches_nothing(new_meeting: MakeMeeting, session_factory: SessionFactory) -> None:
    ada = add_contact(session_factory, "Ada")
    meeting = new_meeting({})
    speaker_contacts.link_speaker(meeting, "SPEAKER_00", ada, "")
    assert prints_of(session_factory, ada) == 0


def test_known_voices_link_or_suggest_in_next_meeting(new_meeting: MakeMeeting, session_factory: SessionFactory) -> None:
    ada = add_contact(session_factory, "Ada")
    bob = add_contact(session_factory, "Bob")
    first = new_meeting({"SPEAKER_00": ADA_VOICE, "SPEAKER_01": BOB_VOICE})
    speaker_contacts.link_speaker(first, "SPEAKER_00", ada, "")
    speaker_contacts.link_speaker(first, "SPEAKER_01", bob, "")
    second = new_meeting({"SPEAKER_00": BOB_VOICE, "SPEAKER_01": ADA_LIKE})
    matches = speaker_contacts.link_by_voice(second)
    assert set(matches) == {"SPEAKER_00", "SPEAKER_01"}
    view = store.get_view(second)
    assert view.speaker_contacts == {"SPEAKER_00": bob}
    assert view.speaker_matches == {"SPEAKER_00": 1.0}
    assert view.speaker_guesses["SPEAKER_01"]["name"] == "Ada"
    assert view.speaker_guesses["SPEAKER_01"]["evidence"].startswith("Voice match")
    assert prints_of(session_factory, bob) == 1


def test_confirming_a_voice_match_learns(new_meeting: MakeMeeting, session_factory: SessionFactory) -> None:
    bob = add_contact(session_factory, "Bob")
    first = new_meeting({"SPEAKER_00": BOB_VOICE})
    speaker_contacts.link_speaker(first, "SPEAKER_00", bob, "")
    second = new_meeting({"SPEAKER_01": BOB_VOICE})
    speaker_contacts.link_by_voice(second)
    speaker_contacts.link_speaker(second, "SPEAKER_01", bob, "")
    assert store.get_view(second).speaker_matches == {}
    assert prints_of(session_factory, bob) == 2


def test_redetected_speakers_reset_links_and_keep_samples(new_meeting: MakeMeeting, session_factory: SessionFactory) -> None:
    ada = add_contact(session_factory, "Ada")
    meeting = new_meeting({"SPEAKER_00": ADA_VOICE})
    speaker_contacts.link_speaker(meeting, "SPEAKER_00", ada, "")
    store.store_result(meeting, LINES, "en", 4.0, {"SPEAKER_01": ADA_VOICE})
    view = store.get_view(meeting)
    assert view.speaker_contacts == {}
    assert view.speakers == {}
    speaker_contacts.link_by_voice(meeting)
    assert store.get_view(meeting).speaker_contacts == {"SPEAKER_01": ada}
    with session_factory() as db:
        assert db.query(VoicePrint).filter(VoicePrint.meeting_id.is_(None)).count() == 1


def test_named_speakers_are_not_matched(new_meeting: MakeMeeting, session_factory: SessionFactory) -> None:
    ada = add_contact(session_factory, "Ada")
    first = new_meeting({"SPEAKER_00": ADA_VOICE})
    speaker_contacts.link_speaker(first, "SPEAKER_00", ada, "")
    second = new_meeting({"SPEAKER_00": ADA_VOICE})
    store.rename_speakers(second, {"SPEAKER_00": "Someone"})
    assert speaker_contacts.link_by_voice(second) == {}


def test_samples_are_capped_per_person(session_factory: SessionFactory) -> None:
    ada = add_contact(session_factory, "Ada")
    with session_factory() as db:
        for index in range(voice_store.MAX_PRINTS_PER_CONTACT + 3):
            voice_store.save_print(db, ada, f"m{index}", "SPEAKER_00", ADA_VOICE)
        db.commit()
        assert voice_store.count_prints(db, ada) == voice_store.MAX_PRINTS_PER_CONTACT
        assert voice_store.forget_contacts(db, [ada]) == voice_store.MAX_PRINTS_PER_CONTACT
