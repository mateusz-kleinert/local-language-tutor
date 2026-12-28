import sqlite3

from tutor.store import Message, Store
from tutor.vocabulary import Gloss, Word


def test_messages_survive_reopening(tmp_path):
    path = tmp_path / "data" / "history.db"
    store = Store(path)
    conversation = store.create_conversation("es", "pl", "jedzenie")
    store.add_message(conversation, Message("tutor", "¿Qué tal?", "Uwaga"))
    store.add_message(conversation, Message("student", "Muy bien", language="es"))

    reopened = Store(path)
    assert reopened.conversations() == [(conversation, 2)]
    assert reopened.messages(conversation) == [
        Message("tutor", "¿Qué tal?", "Uwaga"),
        Message("student", "Muy bien", language="es"),
    ]


def test_most_recently_used_first_and_empty_hidden(tmp_path):
    store = Store(tmp_path / "history.db")
    first = store.create_conversation("es", "pl", "")
    second = store.create_conversation("en", "pl", "")
    store.create_conversation("pl", "en", "never started")
    for conversation in (first, second, first):
        store.add_message(conversation, Message("tutor", "x"))
    assert [c.id for c, _ in store.conversations()] == [first.id, second.id]


def test_level_and_article_are_kept(tmp_path):
    store = Store(tmp_path / "history.db")
    conversation = store.create_conversation("es", "pl", "Bees", "B1", "Bees like flowers.")
    store.add_message(conversation, Message("tutor", "x"))
    (kept, _), = Store(tmp_path / "history.db").conversations()
    assert kept == conversation
    assert (kept.level, kept.article) == ("B1", "Bees like flowers.")


def test_title_is_kept(tmp_path):
    store = Store(tmp_path / "history.db")
    conversation = store.create_conversation("es", "pl", "")
    store.add_message(conversation, Message("tutor", "x"))
    store.save_title(conversation, "Wakacje w Grecji")
    (kept, _), = Store(tmp_path / "history.db").conversations()
    assert kept.title == "Wakacje w Grecji"


def test_settings(tmp_path):
    store = Store(tmp_path / "history.db")
    assert store.get_setting("learning") is None
    store.set_setting("learning", "es")
    store.set_setting("learning", "pl")
    assert store.get_setting("learning") == "pl"


def test_words_and_gloss_are_kept(tmp_path):
    store = Store(tmp_path / "history.db")
    conversation = store.create_conversation("es", "pl", "")
    message = Message("tutor", "¡Hola!")
    store.add_message(conversation, message)
    message.gloss = Gloss(["Cześć!"], [Word("hola", "cześć")])
    store.save_gloss(message)
    assert store.messages(conversation)[0].gloss == message.gloss

    store.add_words(conversation, [Word("la cuenta", "rachunek", "asked")])
    store.add_words(conversation, [Word("La cuenta", "konto", "looked up")])
    assert store.words(conversation) == [Word("la cuenta", "rachunek", "asked")]


def test_history_from_the_first_version_still_opens(tmp_path):
    path = tmp_path / "history.db"
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE conversations (id INTEGER PRIMARY KEY, learning TEXT NOT NULL,
            fluent TEXT NOT NULL, topic TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE messages (id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL,
            role TEXT NOT NULL, text TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        INSERT INTO conversations VALUES (1, 'es', 'pl', '', '2026-12-22 20:00:00');
        INSERT INTO messages VALUES (1, 1, 'tutor', '¡Hola!', '', '', 'now');
        """
    )
    db.close()
    store = Store(path)
    (conversation, count), = store.conversations()
    assert count == 1
    assert (conversation.level, conversation.article, conversation.title) == ("", "", "")
    assert store.messages(conversation) == [Message("tutor", "¡Hola!")]
    store.add_message(conversation, Message("student", "Hola"))
