import io
import sqlite3
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from rich.console import Console

from helpers import make_profile
from tutor import cli, profiles, ui
from tutor.languages import LANGUAGES
from tutor.store import Message, Store
from tutor.vocabulary import Word


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "history.db")


@pytest.fixture
def answers(monkeypatch):
    """Answers for the menus and questions, in order. Menus record what they showed."""
    waiting, shown = [], []

    def menu(title, options, selected=0, notice="", refresh=None, details=(), gaps=()):
        shown.append((title, options, selected, notice))
        answer = waiting.pop(0)
        return options.index(answer) if isinstance(answer, str) else answer

    def ask(question, notice=""):
        shown.append((question, [], 0, notice))
        return waiting.pop(0)

    monkeypatch.setattr(ui, "menu", menu)
    monkeypatch.setattr(ui, "ask_centred", ask)
    return SimpleNamespace(give=waiting.extend, shown=shown, left=waiting)


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Starts the app with the same history as the store."""
    monkeypatch.setattr(cli.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True, raising=False)
    return cli.main


def titles(answers):
    return [title for title, *_ in answers.shown]


def talk(store, profile_id=None, learning="es", fluent="pl", level="A1"):
    conversation = store.create_conversation(learning, fluent, "", level, "", profile_id)
    store.add_message(conversation, Message("tutor", "x"))
    return conversation


def test_a_new_profile_asks_only_for_name_and_native_language(store, answers):
    answers.give(["  Anna  ", "Polish"])
    anna = profiles.create_profile(store)
    assert answers.left == []
    assert (anna.name, anna.fluent, anna.learning, anna.level) == ("Anna", "pl", "", "")
    assert "cannot be changed" in answers.shown[1][0]
    assert store.profiles() == [anna]


def test_first_start_continues_with_the_first_language(store, answers):
    answers.give(["New profile", "Anna", "Polish", "Spanish", "B2 · Upper intermediate"])
    anna = profiles.choose_profile(store)
    assert (anna.fluent, anna.learning, anna.level) == ("pl", "es", "B2")
    assert "Polish" not in answers.shown[3][1]  # Not to be learned: it is the native one
    assert store.profiles() == [store.last_profile()] == [anna]


def test_every_start_asks_for_the_profile(store, answers, start):
    make_profile(store, "Anna")
    ola = make_profile(store, "Ola", "de")
    store.set_last_profile(ola)
    answers.give([2, None, None, None])
    start()
    start()
    assert titles(answers) == [
        "Who is learning?",
        "Local language tutor · Ola · German (from Polish)",
        "Who is learning?",  # Back from the menu
        "Who is learning?",  # The second start
    ]
    assert answers.shown[0][1] == ["New profile", "Anna", "Ola", "Exit"]
    # The last one used
    assert [shown[2] for shown in answers.shown if shown[0].startswith("Who")] == [2] * 3


def test_going_back_creates_nothing(store, answers):
    answers.give(["New profile", "Anna", None, "New profile", "", None])
    assert profiles.choose_profile(store) is None
    assert store.profiles() == []
    assert answers.shown[0][1:3] == (["New profile", "Exit"], 0)


def test_a_profile_without_a_language_is_asked_again(store, answers):
    answers.give(["New profile", "Anna", "Polish", None, None, None])
    assert profiles.choose_profile(store) is None
    assert store.last_profile() is None
    assert answers.shown[-1][1:3] == (["New profile", "Anna", "Exit"], 1)
    assert profiles.choose_profile(store) is None
    assert answers.shown[-1][2] == 1  # Also at the next start
    answers.give(["Anna", "Spanish", None, "German", "A1 · Beginner"])
    anna = profiles.choose_profile(store)
    assert store.levels(anna) == {"de": "A1"}


@pytest.mark.parametrize("name", ["Łukasz", "łUKASZ", "Łukasz ", "ŁUKASZ"])
def test_a_name_can_be_used_once(store, answers, name):
    make_profile(store, "Łukasz")
    answers.give([name, "Anna", "English"])
    assert profiles.create_profile(store).name == "Anna"
    assert "already exists" in answers.shown[1][3]
    assert len(store.profiles()) == 2


def test_accents_can_be_encoded_in_two_ways(store):
    store.create_profile("Zoe\u0301", "pl")
    assert store.name_taken("zo\u00c9")


def test_switching_and_adding_languages(store, answers):
    anna = make_profile(store, "Anna")
    answers.give(["Learn another language", "German", "B1 · Intermediate"])
    german = profiles.switch_language(store, anna)
    assert (german.id, german.learning, german.level) == (anna.id, "de", "B1")
    offered = answers.shown[1][1]
    assert len(offered) == len(LANGUAGES) - 2
    assert not {"Polish", "Spanish"} & set(offered)

    answers.give(["Spanish · A1"])
    assert profiles.switch_language(store, german) == anna
    assert answers.shown[-1][1:3] == (
        ["Spanish · A1", "German · B1", "Learn another language"], 1,
    )
    assert store.profiles() == [anna]


def test_going_back_does_not_switch(store, answers):
    anna = make_profile(store, "Anna")
    # Back from the level, from the languages, and from the menu
    answers.give(["Learn another language", "German", None, None, None])
    assert profiles.switch_language(store, anna) is None
    assert store.profiles() == [anna]
    assert store.levels(anna) == {"es": "A1"}


def test_all_languages_can_be_learned(store, answers):
    anna = make_profile(store, "Anna")
    for code in LANGUAGES:
        if code != "pl":
            store.set_level(anna, code, "A1")
    answers.give([None])
    profiles.switch_language(store, anna)
    assert "Learn another language" not in answers.shown[0][1]


def test_the_app_goes_on_with_the_new_language_and_profile(store, answers, start):
    anna = make_profile(store, "Anna")
    store.set_level(anna, "de", "B1")
    make_profile(store, "Ola", "en")
    answers.give(
        ["Anna", "Switch language", "German · B1", "Exit", "Ola", "Exit", "Exit"]
    )
    start()
    assert answers.left == []
    assert [title for title in titles(answers) if title.startswith("Local")] == [
        "Local language tutor · Anna · Spanish (from Polish)",
        "Local language tutor · Anna · German (from Polish)",
        "Local language tutor · Ola · English (from Polish)",
    ]


def test_the_menus_are_in_groups(store, start, monkeypatch):
    make_profile(store, "Anna")
    shown = []

    def menu(title, options, *args, gaps=(), **kwargs):
        shown.append([("" if i in gaps else "+") + name for i, name in enumerate(options)])
        return 1 if len(shown) == 1 else None

    monkeypatch.setattr(ui, "menu", menu)
    start()
    assert shown[0] == ["+New profile", "Anna", "Exit"]
    assert shown[1] == [
        "+New conversation", "+Conversation history",
        "Exercises",
        "Dictionary",
        "Profile", "+Switch language",
        "Exit",
    ]


@pytest.mark.parametrize("height, separated", [(24, True), (10, False)])
def test_gaps_between_options_need_room(monkeypatch, height, separated):
    console = Console(width=60, height=height, theme=ui.THEME, file=io.StringIO())
    drawn = []

    class Screen:
        def __init__(self, view, **kwargs):
            drawn.append(view)

        __enter__ = lambda self: self
        __exit__ = lambda self, *error: None

    monkeypatch.setattr(ui, "console", console)
    monkeypatch.setattr(ui, "Live", Screen)
    monkeypatch.setattr(ui, "key_mode", nullcontext)
    monkeypatch.setattr(ui, "read_key", lambda timeout: "enter")
    assert ui.menu("Title", ["One", "Two", "Three", "Four"], 2, gaps=[2]) == 2
    with console.capture() as capture:
        console.print(drawn[0])
    lines = [line.strip() for line in capture.get().splitlines()]
    between = lines[lines.index("Two") + 1 : lines.index("› Three")]
    assert between == ([""] if separated else [])


def test_each_language_has_its_own_history_and_statistics(store, answers):
    anna = make_profile(store, "Anna")
    spanish, german = talk(store, anna.id), talk(store, anna.id, "de")
    store.add_message(german, Message("student", "Hallo", language="de"))
    assert store.conversations(anna.id, "es") == [(spanish, 1)]
    assert store.conversations(anna.id, "de") == [(german, 2)]
    assert len(store.conversations(anna.id)) == 2
    assert store.count_student_turns(anna.id, "es") == 0
    assert store.count_student_turns(anna.id, "de") == 1

    store.set_level(anna, "en", "A1")
    answers.give([0])
    cli.history(store, store.switch_language(anna, "en"))
    assert titles(answers) == ["No conversations in English yet"]


def test_edit_name_and_the_level_of_each_language(store, answers):
    make_profile(store, "Ola")
    anna = make_profile(store, "Anna")
    store.set_level(anna, "de", "B1")
    # A used name, then the own one in other letters
    answers.give(["Name: Anna", "ola", "ANNA"])
    answers.give(["Level in German: B1 · Intermediate", "C1 · Advanced"])
    answers.give(["Level in Spanish: A1 · Beginner", "A2 · Elementary"])
    answers.give(["Level in Spanish: A2 · Elementary", None, "Back"])
    profiles.profile_page(store, anna)
    assert answers.left == []
    ola, edited = store.profiles()
    assert (ola.name, ola.level) == ("Ola", "A1")
    assert (edited.name, edited.learning, edited.level) == ("ANNA", "es", "A2")
    assert store.levels(edited) == {"es": "A2", "de": "C1"}
    assert not any("ative" in option for option in answers.shown[0][1])


@pytest.mark.parametrize("answer", [0, None])
def test_delete_needs_confirmation(store, answers, answer):
    anna = make_profile(store, "Anna")
    talk(store, anna.id)
    talk(store, anna.id, "de")
    answers.give(["Delete this profile", answer, None])
    profiles.profile_page(store, anna)
    assert store.profiles() == [anna]
    assert answers.shown[1][2] == 0  # "No" is selected at first
    assert "2 conversations)" in answers.shown[1][3]  # In all languages


def test_delete_removes_only_that_profile(store, answers):
    anna, ola = make_profile(store, "Anna"), make_profile(store, "Ola")
    gone, kept = talk(store, anna.id), talk(store, ola.id)
    store.set_last_profile(anna)
    answers.give(["Delete this profile", "Yes, delete it"])
    profiles.profile_page(store, anna)
    assert store.profiles() == [ola]
    assert store.last_profile() is None
    assert store.levels(anna) == {}
    assert store.messages(gone) == []
    assert store.conversations(ola.id) == [(kept, 1)]


def test_after_deleting_the_app_asks_for_a_profile(store, answers, start):
    make_profile(store, "Anna")
    answers.give(["Anna", "Profile", "Delete this profile", "Yes, delete it", None])
    start()
    assert titles(answers)[-1] == "Create a profile to start"


def test_a_new_profile_is_not_the_last_one_through_a_reused_id(store):
    anna = make_profile(store, "Anna")
    store.set_last_profile(anna)
    store.delete_profile(anna)
    ola = store.create_profile("Ola", "pl")
    assert store.last_profile() is None
    assert store.levels(ola) == {}


def test_first_profile_takes_over_older_conversations(store, answers):
    old = talk(store)
    english = [talk(store, None, "en", level="B2"), talk(store, None, "en", level="")]
    native = talk(store, None, "pl", "en")
    anna, ola = store.create_profile("Anna", "pl"), store.create_profile("Ola", "pl")
    assert store.conversations(anna.id, "es") == [(old, 1)]
    assert store.conversations(anna.id, "en") == [(c, 1) for c in reversed(english)]
    assert store.levels(anna) == {"en": "B2", "es": "A1"}
    assert store.conversations(ola.id) == []
    assert store.conversations() == [(native, 1)]  # Anna cannot learn Polish
    answers.give(["Anna", "Spanish · A1"])  # Languages to choose from, but none chosen
    assert profiles.choose_profile(store).learning == "es"


def test_new_conversation_uses_the_profile(store, answers, monkeypatch):
    anna = make_profile(store, "Anna", level="B1")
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


# Profiles of earlier versions, with one language each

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
