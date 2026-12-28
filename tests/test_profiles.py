import sqlite3
from types import SimpleNamespace

import pytest

from tutor import cli, profiles, ui
from tutor.store import Message, Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "history.db")


@pytest.fixture
def answers(monkeypatch):
    """Answers for the menus and questions, in order. Menus record what they showed."""
    waiting, shown = [], []

    def menu(title, options, selected=0, notice="", refresh=None, details=()):
        shown.append((title, options, selected, notice))
        return waiting.pop(0)

    def ask(question, notice=""):
        shown.append((question, [], 0, notice))
        return waiting.pop(0)

    monkeypatch.setattr(ui, "menu", menu)
    monkeypatch.setattr(ui, "ask_centred", ask)
    return SimpleNamespace(give=waiting.extend, shown=shown, left=waiting)


def talk(store, profile_id=None):
    conversation = store.create_conversation("es", "pl", "", "A1", "", profile_id)
    store.add_message(conversation, Message("tutor", "x"))
    return conversation


def test_first_start_creates_a_profile_and_the_next_does_not_ask(store, answers):
    answers.give([0, "  Anna  ", 2, 1, 3])  # New profile, name, Spanish, Polish, B2
    assert profiles.choose_profile(store)
    active = store.active_profile()
    assert (active.name, active.learning, active.fluent, active.level) == (
        "Anna", "es", "pl", "B2",
    )


def test_main_opens_with_the_remembered_profile(tmp_path, answers, monkeypatch):
    monkeypatch.setattr(cli.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True, raising=False)
    store = Store(tmp_path / "history.db")
    store.set_active_profile(store.create_profile("Anna", "es", "pl", "A1"))
    answers.give([None])
    cli.main()
    assert [title for title, *_ in answers.shown] == [
        "Local language tutor · Anna · Spanish (from Polish)"
    ]


def test_going_back_creates_nothing(store, answers):
    answers.give([0, "Anna", 2, None, None])
    assert not profiles.choose_profile(store)
    assert store.profiles() == []


@pytest.mark.parametrize("name", ["Łukasz", "łUKASZ", "Łukasz ", "ŁUKASZ"])
def test_same_name_and_languages_are_refused(store, answers, name):
    store.create_profile("Łukasz", "es", "pl", "A1")
    # Spanish from Polish exists; then Spanish from English, A1
    answers.give([name, 2, 1, 2, 0, 0])
    created = profiles.create_profile(store)
    assert (created.learning, created.fluent) == ("es", "en")
    assert "already exists" in answers.shown[3][3]
    assert answers.shown[3][2] == 2  # Spanish is still selected
    assert len(store.profiles()) == 2


def test_same_name_with_another_language_to_learn(store, answers):
    spanish = store.create_profile("Anna", "es", "pl", "B1")
    answers.give(["Anna", 0, 0, 0])  # English from Polish, A1
    english = profiles.create_profile(store)
    assert store.profiles() == [spanish, english]
    assert (english.name, english.learning) == ("Anna", "en")


def test_changing_the_fluent_language_cannot_make_a_duplicate(store, answers):
    store.create_profile("Anna", "es", "en", "A1")
    anna = store.create_profile("Anna", "es", "pl", "A1")
    answers.give([3, 0, None, None])  # English is refused; back; back
    profiles.profile_page(store, anna)
    assert "already exists" in answers.shown[2][3]
    assert store.profiles()[1] == anna


def test_unique_names_of_an_earlier_version_are_lifted(tmp_path):
    path = tmp_path / "history.db"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE profiles (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,"
        " learning TEXT NOT NULL, fluent TEXT NOT NULL, level TEXT NOT NULL);"
        "INSERT INTO profiles VALUES (7, 'Anna', 'es', 'pl', 'A1');"
    )
    old.close()
    store = Store(path)
    (anna,) = store.profiles()
    assert anna.id == 7
    conversation = talk(store, anna.id)
    german = store.create_profile("Anna", "de", "pl", "A1")
    store = Store(path)  # Opening it again changes nothing
    assert store.profiles() == [anna, german]
    assert store.conversations(anna.id) == [(conversation, 1)]
    with pytest.raises(sqlite3.IntegrityError):
        store.create_profile("Anna", "de", "pl", "B1")


def test_accents_can_be_encoded_in_two_ways(store):
    store.create_profile("Zoe\u0301", "es", "pl", "A1")
    assert store.profile_exists("zo\u00c9", "es", "pl")


def test_edit(store, answers):
    store.create_profile("Ola", "es", "pl", "A1")
    anna = store.create_profile("Anna", "es", "pl", "A1")
    # A used name, then the own one in other letters; B1; English; back
    answers.give([1, "ola", "ANNA", 2, 2, 3, 0, None])
    profiles.profile_page(store, anna)
    assert answers.left == []
    edited = store.profiles()[1]
    assert (edited.name, edited.level, edited.fluent) == ("ANNA", "B1", "en")
    assert store.profiles()[0].name == "Ola"


def test_fluent_language_is_fixed_once_there_are_words(store, answers):
    anna = store.create_profile("Anna", "es", "pl", "A1")
    talk(store, anna.id)
    answers.give([3, None])  # Refused at once, without choosing a language
    profiles.profile_page(store, anna)
    assert answers.left == []
    assert "already uses Polish" in answers.shown[1][3]
    assert store.profiles() == [anna]


@pytest.mark.parametrize("answer", [0, None])
def test_delete_needs_confirmation(store, answers, answer):
    anna = store.create_profile("Anna", "es", "pl", "A1")
    talk(store, anna.id)
    answers.give([4, answer, None])
    profiles.profile_page(store, anna)
    assert store.profiles() == [anna]
    assert answers.shown[1][2] == 0  # "No" is selected at first
    assert "1 conversation)" in answers.shown[1][3]


def test_delete_removes_only_that_profile(store, answers):
    anna = store.create_profile("Anna", "es", "pl", "A1")
    ola = store.create_profile("Ola", "es", "pl", "A1")
    gone, kept = talk(store, anna.id), talk(store, ola.id)
    store.set_active_profile(anna)
    answers.give([4, 1])
    profiles.profile_page(store, anna)
    assert store.profiles() == [ola]
    assert store.active_profile() is None
    assert store.messages(gone) == []
    assert store.conversations(ola.id) == [(kept, 1)]


def test_a_new_profile_is_not_active_through_a_reused_id(store):
    anna = store.create_profile("Anna", "es", "pl", "A1")
    store.set_active_profile(anna)
    store.delete_profile(anna)
    store.create_profile("Ola", "es", "pl", "A1")
    assert store.active_profile() is None


def test_first_profile_takes_over_older_conversations(store):
    old = talk(store)
    anna = store.create_profile("Anna", "es", "pl", "A1")
    ola = store.create_profile("Ola", "es", "pl", "A1")
    assert store.conversations(anna.id) == [(old, 1)]
    assert store.conversations(ola.id) == []


def test_new_conversation_uses_the_profile(store, answers, monkeypatch):
    anna = store.create_profile("Anna", "es", "pl", "B1")
    started = []

    class FakeSession:
        def __init__(self, store, conversation, title):
            started.append(conversation)

        def run(self):
            pass

    monkeypatch.setattr(cli, "Session", FakeSession)
    answers.give([0])
    cli.new_conversation(store, anna)
    assert [(c.learning, c.fluent, c.level) for c in started] == [("es", "pl", "B1")]
    assert len(answers.shown) == 1  # Only the subject is asked
