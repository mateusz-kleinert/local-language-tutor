import json
import time

import pytest

from tutor import services
from tutor.cli import describe
from tutor.languages import LANGUAGES
from tutor.session import Session, TitleMaker
from tutor.store import Conversation, Message, Store
from tutor.titles import EDGE_MESSAGES, MAX_LENGTH, parse_title, title_request

ES, PL = LANGUAGES["es"], LANGUAGES["pl"]


def talk(store, *roles):
    conversation = store.create_conversation("es", "pl", "")
    for role in roles:
        store.add_message(conversation, Message(role, "x"))
    return conversation


def titles(store):
    return {c.id: c.title for c, _ in store.conversations()}


def poll_until_done(maker):
    maker.poll()
    while maker._worker:
        time.sleep(0.01)
        maker.poll()


def test_request_has_topic_and_both_ends_of_a_long_conversation():
    history = [Message("student", f"<{i}>") for i in range(100)]
    messages, _ = title_request(
        Conversation(1, "es", "pl", "Bees", "now"), history, ES, PL
    )
    assert "in Polish" in messages[0]["content"]
    content = messages[1]["content"]
    assert "Bees" in content and "<0>" in content and "<99>" in content
    assert content.count("Learner:") == 2 * EDGE_MESSAGES


def test_title_is_cleaned_and_short():
    assert parse_title(json.dumps({"title": ' "Wakacje\nw Grecji." '})) == "Wakacje w Grecji"
    assert len(parse_title(json.dumps({"title": "słowo " * 50}))) <= MAX_LENGTH


@pytest.mark.parametrize("content", ["", "[]", "{}", '{"title": " . "}'])
def test_unusable_title(content):
    with pytest.raises(ValueError):
        parse_title(content)


def test_title_replaces_the_topic_in_lists():
    conversation = Conversation(1, "es", "pl", "a long topic", "now", "B1", "", "Zupa")
    assert describe(conversation) == "Zupa · Spanish (from Polish) · B1"


def test_missing_titles_are_made(tmp_path, monkeypatch):
    store = Store(tmp_path / "history.db")
    named, unnamed, silent = (
        talk(store, "tutor", "student"),
        talk(store, "tutor", "student"),
        talk(store, "tutor"),
    )
    store.save_title(named, "Old")
    monkeypatch.setattr(services, "make_title", lambda *_: "New")
    poll_until_done(TitleMaker(store, [c for c, _ in store.conversations()]))
    assert titles(store) == {named.id: "Old", unnamed.id: "New", silent.id: ""}


def test_history_works_without_the_llm(tmp_path, monkeypatch):
    store = Store(tmp_path / "history.db")
    calls = []

    def fail(*_):
        calls.append(1)
        raise services.ServiceError("down")

    for _ in range(3):
        talk(store, "tutor", "student")
    monkeypatch.setattr(services, "make_title", fail)
    poll_until_done(TitleMaker(store, [c for c, _ in store.conversations()]))
    assert len(calls) == 1
    assert set(titles(store).values()) == {""}


def test_conversation_that_cannot_be_named_does_not_stop_the_rest(tmp_path, monkeypatch):
    store = Store(tmp_path / "history.db")
    first, second, newest = (talk(store, "tutor", "student") for _ in range(3))

    def make_title(conversation, *_):
        if conversation.id == newest.id:
            raise services.UnusableAnswer("x")
        return "New"

    monkeypatch.setattr(services, "make_title", make_title)
    poll_until_done(TitleMaker(store, [c for c, _ in store.conversations()]))
    assert titles(store) == {first.id: "New", second.id: "New", newest.id: ""}


def test_title_is_made_on_leaving_only_if_the_learner_spoke(tmp_path, monkeypatch):
    store = Store(tmp_path / "history.db")
    session = Session(store, talk(store, "tutor", "student", "tutor"), "")
    session.request_title()
    assert not session._jobs
    session.messages += [Message("student", "x")]
    session.request_title()
    assert not session._jobs  # The tutor did not answer
    session.messages += [Message("tutor", "x")]
    session.request_title()
    assert len(session._jobs) == 1
