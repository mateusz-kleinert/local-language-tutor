import sqlite3

import pytest

from helpers import make_profile
from tutor.store import Message, Store
from tutor.vocabulary import Word


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "history.db")


def test_accents_and_case_do_not_make_another_name(store):
    store.create_profile("\u0141ukasz", "pl")
    assert store.name_taken("\u0142UKASZ")


def talk(store, profile_id=None, learning="es", fluent="pl", level="A1"):
    conversation = store.create_conversation(learning, fluent, "", level, "", profile_id)
    store.add_message(conversation, Message("tutor", "x"))
    return conversation


def test_accents_can_be_encoded_in_two_ways(store):
    store.create_profile("Zoe\u0301", "pl")
    assert store.name_taken("zo\u00c9")


def test_a_new_profile_is_not_the_last_one_through_a_reused_id(store):
    anna = make_profile(store, "Anna")
    store.set_last_profile(anna)
    store.delete_profile(anna)
    ola = store.create_profile("Ola", "pl")
    assert store.last_profile() is None
    assert store.levels(ola) == {}


SHARED_NAMES = "name TEXT NOT NULL, {}, UNIQUE (name, learning, fluent)"


UNIQUE_NAMES = "name TEXT NOT NULL UNIQUE, {}"


@pytest.fixture
def earlier(tmp_path):
    """Makes the history of an earlier version, with these profiles."""

    def make(*rows, last=None, columns=SHARED_NAMES):
        path = tmp_path / "history.db"
        Store(path)
        db = sqlite3.connect(path)
        others = "learning TEXT NOT NULL, fluent TEXT NOT NULL, level TEXT NOT NULL"
        db.execute("DROP TABLE profiles")
        db.execute("DROP TABLE profile_languages")
        db.execute(f"CREATE TABLE profiles (id INTEGER PRIMARY KEY, {columns.format(others)})")
        db.executemany("INSERT INTO profiles VALUES (?, ?, ?, ?, ?)", rows)
        if last:
            db.execute("INSERT INTO settings VALUES ('profile', ?)", (str(last),))
        db.commit()
        return path, db

    return make


def add_history(db, profile_id, learning, *words, fluent="pl", level="A1"):
    """A conversation with one message, and learned words with their results."""
    cursor = db.execute(
        "INSERT INTO conversations (learning, fluent, topic, created_at, level, profile_id)"
        " VALUES (?, ?, '', 'now', ?, ?)",
        (learning, fluent, level, profile_id),
    )
    db.execute(
        "INSERT INTO messages (conversation_id, role, text, created_at)"
        " VALUES (?, 'tutor', 'x', 'now')",
        (cursor.lastrowid,),
    )
    db.executemany(
        "INSERT INTO vocabulary (profile_id, learning, term, translation, category,"
        " correct, failed, created_at) VALUES (?, ?, ?, 'x', ?, ?, ?, 'now')",
        [(profile_id, learning, *word) for word in words],
    )
    db.commit()


def test_profiles_with_the_same_name_become_one(earlier):
    path, db = earlier(
        (1, "Anna", "es", "pl", "A1"),
        (2, "anna", "en", "pl", "B2"),
        (3, "Ola", "es", "pl", "A2"),
        (4, "Ola", "en", "pl", "C1"),
        last=2,
    )
    add_history(db, 1, "es", ("el gato", "", 1, 0))
    # English words of the Spanish profile, from a conversation it had taken over
    add_history(db, 1, "en", ("the bill", "", 1, 2))
    add_history(db, 2, "en", ("bill", "Home", 3, 0), ("cat", "", 0, 0))
    add_history(db, 4, "en", ("bill", "", 0, 1))
    store = Store(path)
    anna, ola = store.profiles()
    assert (anna.id, anna.name, anna.fluent) == (1, "Anna", "pl")
    assert (anna.learning, anna.level) == ("en", "B2")  # Used last
    assert (ola.id, ola.name, ola.learning, ola.level) == (3, "Ola", "es", "A2")
    assert store.last_profile() == anna
    assert store.levels(anna) == {"es": "A1", "en": "B2"}
    assert store.levels(ola) == {"es": "A2", "en": "C1"}
    assert len(store.conversations(anna.id, "es")) == 1
    assert len(store.conversations(anna.id, "en")) == 2
    assert len(store.conversations(ola.id)) == 1

    def words(profile, learning):
        return [
            (word.term, word.category, word.correct, word.failed)
            for word in store.learned_words(profile.id, learning)
        ]

    assert words(anna, "es") == [("el gato", "", 1, 0)]
    assert words(anna, "en") == [("the bill", "Home", 4, 2), ("cat", "", 0, 0)]
    assert words(ola, "en") == [("bill", "", 0, 1)]
    assert Store(path).profiles() == [anna, ola]  # Opening it again changes nothing


def test_the_same_name_with_another_native_language_stays_apart(earlier):
    path, db = earlier(
        (1, "Anna", "es", "pl", "A1"),
        (2, "Anna", "es", "en", "B1"),
        (3, "Anna (English)", "de", "en", "B2"),
        last=2,
    )
    add_history(db, 2, "es", ("el gato", "", 1, 0), fluent="en")
    store = Store(path)
    assert [(p.name, p.fluent, p.level) for p in store.profiles()] == [
        ("Anna", "pl", "A1"),
        ("Anna (English)", "en", "B1"),
        ("Anna (English) (English)", "en", "B2"),
    ]
    assert store.last_profile().id == 2
    assert len(store.learned_words(2, "es")) == len(store.conversations(2)) == 1


def test_languages_of_older_conversations_are_added(earlier):
    path, db = earlier((7, "Anna", "es", "pl", "A1"), columns=UNIQUE_NAMES)
    add_history(db, 7, "en", level="B1")
    add_history(db, 7, "en", level="")
    add_history(db, 7, "de", level="")
    store = Store(path)
    (anna,) = store.profiles()
    assert (anna.id, anna.learning) == (7, "es")
    assert store.levels(anna) == {"es": "A1", "en": "B1", "de": "A1"}


def test_an_interrupted_merge_is_done_at_the_next_start(earlier, monkeypatch):
    path, db = earlier((1, "Anna", "es", "pl", "A1"), (2, "Anna", "en", "pl", "B2"))
    add_history(db, 2, "en", ("bill", "", 0, 1))

    def interrupt(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Store, "_add_languages_from_history", interrupt)
        Store(path)
    assert db.execute("SELECT COUNT(*) FROM profiles").fetchone() == (2,)
    store = Store(path)
    (anna,) = store.profiles()
    assert store.levels(anna) == {"es": "A1", "en": "B2"}
    assert len(store.learned_words(1, "en")) == 1


def test_words_from_before_the_vocabulary_are_merged_too(earlier):
    path, db = earlier((1, "Anna", "es", "pl", "A1"), (2, "Anna", "en", "pl", "B2"))
    add_history(db, 2, "en")
    db.execute("INSERT INTO words VALUES (1, 1, 'bill', 'rachunek', 'asked')")
    db.execute("DROP TABLE vocabulary")
    db.commit()
    store = Store(path)
    assert [word.term for word in store.learned_words(1, "en")] == ["bill"]
    (conversation, _), = store.conversations(1, "en")
    store.add_words(conversation, [Word("cat", "kot", "asked")])
    assert len(store.learned_words(1, "en")) == 2
