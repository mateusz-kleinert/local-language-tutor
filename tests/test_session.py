import threading
import time
from types import SimpleNamespace

import pytest

from tutor import audio, services, ui
from tutor import session as sessions
from tutor.languages import LANGUAGES
from tutor.session import Session
from tutor.store import Conversation, Message, Store


def test_only_the_reply_is_read_aloud():
    session = Session.__new__(Session)
    session.learning = LANGUAGES["es"]
    spoken = []
    session.speak = spoken.extend
    session.say_message(Message("tutor", "¿Vas al cine?", "Mówimy *voy al cine*."))
    assert spoken == [("¿Vas al cine?", LANGUAGES["es"].voice)]


def test_skipping_does_not_wait_for_the_speech_service(monkeypatch):
    release, played = threading.Event(), []
    monkeypatch.setattr(services, "synthesise", lambda *_: release.wait(5))
    monkeypatch.setattr(audio, "play", lambda *_: played.append(True))
    monkeypatch.setattr(ui, "discard_keys", lambda: None)
    session = Session.__new__(Session)
    session.display = SimpleNamespace(status=lambda *_: None)
    session.key = lambda: " "
    started = time.monotonic()
    session.speak([("Hola", "voice")])
    assert time.monotonic() - started < 2
    release.set()
    assert played == []


@pytest.mark.parametrize("key, limit", [(" ", 60), ("q", 60), (None, 0.2)])
def test_leaving_does_not_wait_for_a_stuck_llm(tmp_path, monkeypatch, key, limit):
    release = threading.Event()
    monkeypatch.setattr(ui, "discard_keys", lambda: None)
    monkeypatch.setattr(ui, "read_key", lambda timeout: time.sleep(0.01) or key)
    monkeypatch.setattr(sessions, "LEAVING_LIMIT", limit)
    store = Store(tmp_path / "history.db")
    session = Session(store, store.create_conversation("es", "pl", ""), "")
    session._jobs.append((lambda: release.wait(5), lambda result: None))
    session.tick()
    started = time.monotonic()
    session.finish_work()
    assert time.monotonic() - started < 2
    release.set()


def test_room_for_the_answer_grows_with_the_message(monkeypatch):
    limits = []
    monkeypatch.setattr(services, "_chat", lambda *_, limit: limits.append(limit))
    conversation = Conversation(1, "es", "pl", "", "now")
    for history in ([], [Message("student", "a" * 1500, language="es")]):
        services.ask_tutor(LANGUAGES["es"], LANGUAGES["pl"], conversation, history)
    assert limits == [services.ANSWER_LIMIT, services.ANSWER_LIMIT + 1500]
