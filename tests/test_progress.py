import io
import json
import sqlite3
import time
from contextlib import nullcontext

import pytest
from rich.console import Console

from tutor import progress, services, ui
from tutor.categories import BATCH, CATEGORIES, category_request, parse_categories
from tutor.languages import LANGUAGES
from tutor.session import Session
from tutor.store import Message, Store
from tutor.vocabulary import Gloss, Word, was_used_well


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "history.db")


@pytest.fixture
def anna(store):
    return store.create_profile("Anna", "es", "pl", "A1")


def talk(store, profile_id, learning="es"):
    conversation = store.create_conversation(learning, "pl", "", "A1", "", profile_id)
    store.add_message(conversation, Message("tutor", "x"))
    return conversation


def results(store, profile):
    words = store.learned_words(profile.id, profile.learning)
    return {word.term: (word.correct, word.failed) for word in words}


@pytest.mark.parametrize(
    "term, said, corrected, result",
    [
        ("la cuenta", "La cuenta, por favor", "", True),
        ("la cuenta", "Quiero una cuenta", "", True),
        ("la cuenta", "El cuenta, por favor", "La cuenta, por favor", False),
        ("fui", "Ayer voy al cine", "Ayer fui al cine", False),
        ("cine", "Ayer voy al cine", "Ayer fui al cine", True),
        ("voy", "Ayer voy al cine", "Ayer fui al cine", None),
        ("gato", "Tengo dos gatos", "", None),
        ("ir a", "Llamo a Ana", "", None),
        ("...", "Hola", "", None),
        ("de nada", "No quiero nada", "", None),
        ("la cuenta", "Quiero un cuenta", "Quiero una cuenta", False),
        ("la cuenta", "Quiero cuenta", "Quiero una cuenta", False),
        ("la cuenta", "Yo querer una cuenta", "Quiero una cuenta", True),
        ("la cuenta", "Pago mi cuenta", "", True),
        ("el banco, la orilla", "Voy al banco", "", True),
        ("el banco, la orilla", "Estoy en el orilla", "Estoy en la orilla", False),
        ("el banco, la orilla", "Voy al cine", "", None),
        ("bueno, -a", "Voy a casa", "", None),
        ("bueno, la", "La casa", "", None),
    ],
)
def test_was_used_well(term, said, corrected, result):
    assert was_used_well(term, said, corrected, "es") is result


def test_was_used_well_with_an_elided_article():
    assert was_used_well("l'eau", "Je bois de l'eau", "", "fr") is True
    assert was_used_well("l'eau", "Je bois la eau", "Je bois l'eau", "fr") is False


def test_words_are_learned_once_per_profile(store, anna):
    ola = store.create_profile("Ola", "es", "pl", "A1")
    store.add_words(talk(store, anna.id), [Word("la cuenta", "rachunek", "asked")])
    store.add_words(
        talk(store, anna.id),
        [Word("cuenta", "rachunek", "corrected"), Word("fui", "poszedłem", "corrected")],
    )
    store.add_words(talk(store, anna.id, "en"), [Word("bill", "rachunek", "asked")])
    assert results(store, anna) == {"la cuenta": (0, 0), "fui": (0, 1)}
    assert results(store, ola) == {}


def test_deleting_a_profile_deletes_its_words(store, anna):
    store.add_words(talk(store, anna.id), [Word("fui", "poszedłem", "corrected")])
    store.delete_profile(anna)
    ola = store.create_profile("Ola", "es", "pl", "A1")
    assert results(store, ola) == {}


def test_words_from_before_the_vocabulary_are_learned_once(tmp_path):
    path = tmp_path / "history.db"
    store = Store(path)
    anna = store.create_profile("Anna", "es", "pl", "A1")
    store.add_words(talk(store, anna.id), [Word("fui", "poszedłem", "corrected")])
    db = sqlite3.connect(path)
    db.execute("DROP TABLE vocabulary")
    db.close()
    for _ in range(2):
        assert results(Store(path), anna) == {"fui": (0, 1)}


def test_words_are_learned_after_an_interrupted_first_start(tmp_path, monkeypatch):
    path = tmp_path / "history.db"
    store = Store(path)
    anna = store.create_profile("Anna", "es", "pl", "A1")
    store.add_words(talk(store, anna.id), [Word("fui", "poszedłem", "corrected")])
    db = sqlite3.connect(path)
    db.execute("DROP TABLE vocabulary")
    db.close()

    def interrupt(*_):
        raise KeyboardInterrupt

    for step in ("_allow_shared_names", "_learn_from_history"):
        with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
            patch.setattr(Store, step, interrupt)
            Store(path)
    assert results(Store(path), anna) == {"fui": (0, 1)}


def test_first_profile_learns_only_words_in_its_fluent_language(store):
    english = store.create_conversation("es", "en", "")
    store.add_message(english, Message("tutor", "x"))
    store.add_words(english, [Word("la cuenta", "bill", "asked")])
    store.add_words(talk(store, None), [Word("el gato", "kot", "asked")])
    anna = store.create_profile("Anna", "es", "pl", "A1")
    assert len(store.conversations(anna.id)) == 2
    store.add_words(english, [Word("la casa", "house", "asked")])  # It is continued
    store.learn_words(english, [Word("la mesa", "table")])
    assert results(store, anna) == {"el gato": (0, 0)}
    assert [word.term for word in store.words(english)] == ["la cuenta", "la casa"]


def test_first_profile_learns_the_words_of_older_conversations(store):
    store.add_words(talk(store, None), [Word("la cuenta", "rachunek", "asked")])
    anna = store.create_profile("Anna", "es", "pl", "A1")
    assert results(store, anna) == {"la cuenta": (0, 0)}


def test_only_real_uses_are_exercises(store, anna):
    conversation = talk(store, anna.id)
    store.add_words(conversation, [Word("la cuenta", "rachunek", "asked")])
    session = Session(store, conversation, "")

    def say(text, language="es", note="", corrected="", asked=False):
        session.record_exercises(
            Message("student", text, language=language),
            Message("tutor", "x", note, corrected=corrected, asked=asked),
        )

    say("La cuenta, por favor")
    say("El cuenta", note="*la cuenta*", corrected="La cuenta")
    say("¿Qué es la cuenta?", note="To rachunek.")
    say("Qué significar la cuenta", note="x", corrected="¿Qué significa la cuenta?", asked=True)
    say("la cuenta", language="pl")
    assert results(store, anna) == {"la cuenta": (1, 1)}


def test_statistics(store, anna):
    assert dict(progress.statistics(store, anna))["Word exercises"] == "0"
    conversation = talk(store, anna.id)
    store.add_message(conversation, Message("student", "Hola", language="es"))
    store.add_words(conversation, [Word("fui", "poszedłem", "corrected")])
    word, = store.learned_words(anna.id, "es")
    for _ in range(3):
        store.record_exercise(word, True)
    assert progress.statistics(store, anna) == [
        ("Conversations", "1"),
        ("Times you spoke", "1"),
        ("Words learned", "1"),
        ("Word exercises", "4 · 3 correct · 1 failed · 75%"),
    ]


def test_category_request_and_answer(store, anna):
    store.add_words(talk(store, anna.id), [Word("el gato", "kot", "asked")])
    words = store.learned_words(anna.id, "es")
    messages, schema = category_request(words, LANGUAGES["es"], LANGUAGES["pl"])
    assert messages[-1]["content"] == "1. el gato = kot"
    assert schema["properties"]["categories"]["maxItems"] == 1
    assert parse_categories('{"categories": ["Home"]}', 1) == ["Home"]
    for bad in (["Home", "Home"], ["Unknown"], [["Home"]], None):
        with pytest.raises(ValueError):
            parse_categories(json.dumps({"categories": bad}), 1)


def test_sorting_and_moving_a_word(store, anna, monkeypatch):
    store.add_words(talk(store, anna.id), [Word("el gato", "kot", "asked")])
    monkeypatch.setattr(services, "warm_up", lambda: None)
    monkeypatch.setattr(services, "categorise", lambda words, *_: ["Home"] * len(words))
    # Home, the word, its new category, then back
    answers, shown = [1, 0, list(CATEGORIES).index("Nature and weather"), None], []

    def menu(title, options, *args, **kwargs):
        shown.append(options)
        return answers.pop(0)

    monkeypatch.setattr(ui, "menu", menu)
    monkeypatch.setattr(ui, "show_centred", lambda text: None)
    progress.words_by_category(store, anna)
    assert shown[0][1] == "Home · 1 word · no exercises yet"
    assert shown[-1][1].startswith("Nature and weather")
    assert store.learned_words(anna.id, "es")[0].category == "Nature and weather"


def test_words_that_cannot_be_sorted_do_not_stop_the_rest(store, anna, monkeypatch):
    count = 2 * BATCH + 5
    store.add_words(talk(store, anna.id), [Word(f"w{i}", "x", "asked") for i in range(count)])

    def categorise(words, *_):
        if words[0].term == "w0":
            raise services.UnusableAnswer("unusable")
        return ["Home"] * len(words)

    monkeypatch.setattr(services, "warm_up", lambda: None)
    monkeypatch.setattr(services, "categorise", categorise)
    monkeypatch.setattr(ui, "show_centred", lambda text: None)
    assert "unusable" in progress.sort_words(store, anna)
    left = [w.term for w in store.learned_words(anna.id, "es") if not w.category]
    assert left == [f"w{i}" for i in range(BATCH)]


def test_words_stay_visible_when_sorting_fails(store, anna, monkeypatch):
    store.add_words(talk(store, anna.id), [Word("el gato", "kot", "asked")])

    def fail():
        raise services.ServiceError("not reachable")

    monkeypatch.setattr(services, "warm_up", fail)
    monkeypatch.setattr(ui, "show_centred", lambda text: None)
    shown = []
    monkeypatch.setattr(ui, "menu", lambda title, options, notice="": shown.append((options, notice)))
    progress.words_by_category(store, anna)
    assert shown[0][0][1].startswith(progress.UNSORTED)
    assert "not reachable" in shown[0][1]


def test_new_words_are_sorted_during_the_conversation(store, anna, monkeypatch):
    monkeypatch.setattr(services, "categorise", lambda words, *_: ["Home"] * len(words))
    session = Session(store, talk(store, anna.id), "")
    session.save_words([Word("la nevera", "lodówka", "asked"), Word("nevera", "lodówka")])
    deadline = time.monotonic() + 5
    while (session._job or session._jobs) and time.monotonic() < deadline:
        session.tick()
    (word,) = store.learned_words(anna.id, "es")
    assert (word.term, word.category) == ("la nevera", "Home")


def test_removed_words_are_forgotten_unless_listed_elsewhere(store, anna):
    ola = store.create_profile("Ola", "es", "pl", "A1")
    first, second = talk(store, anna.id), talk(store, anna.id)
    y_un, bill = Word("y un", "i jeden", "asked"), Word("la cuenta", "rachunek", "asked")
    store.add_words(first, [y_un, bill])
    store.add_words(second, [Word("cuenta", "rachunek", "asked")])
    store.add_words(talk(store, ola.id), [y_un])
    store.remove_words(first, [y_un, bill])
    assert store.words(first) == []
    assert list(results(store, anna)) == ["la cuenta"]
    assert list(results(store, ola)) == ["y un"]
    store.remove_words(second, store.words(second))
    assert results(store, anna) == {}


def test_expressions_with_a_known_word_are_words_of_their_own(store, anna):
    conversation = talk(store, anna.id)
    nada = Word("nada", "nic", "asked")
    store.learn_words(conversation, [Word("de nada", "nie ma za co")])
    store.add_words(conversation, [nada])
    assert list(results(store, anna)) == ["de nada", "nada"]
    store.remove_words(conversation, [nada])
    assert list(results(store, anna)) == ["de nada"]


def test_words_can_be_removed_without_a_profile(store):
    conversation = talk(store, None)
    store.add_words(conversation, [Word("Él", "on", "asked"), Word("fui", "x", "asked")])
    store.remove_words(conversation, [Word("Él", "on", "asked")])
    assert [word.term for word in store.words(conversation)] == ["fui"]


@pytest.mark.parametrize(
    "keys, removed",
    [
        (["enter"], []),
        (["x", None, "down", "delete", "q"], ["a", "b"]),
        (["x", "x", "up", "x", "enter"], ["c"]),
        (["pagedown", "x", "pageup", "x", "enter"], ["a", "c"]),
    ],
)
def test_marking_words_on_the_page(monkeypatch, keys, removed):
    monkeypatch.setattr(ui, "key_mode", nullcontext)
    monkeypatch.setattr(ui, "read_key", lambda timeout: keys.pop(0))
    monkeypatch.setattr(ui, "console", Console(theme=ui.THEME, file=io.StringIO()))
    words = [Word(term, "x", "asked") for term in "abc"]
    assert [word.term for word in ui.edit_words("Words", words)] == removed


def finish_jobs(session):
    deadline = time.monotonic() + 5
    session.tick()
    while (session._job or session._jobs) and time.monotonic() < deadline:
        session.tick()


def test_words_of_new_tutor_turns_are_learned(store, anna, monkeypatch):
    asked = []

    def gloss(text, *_):
        asked.append(text)
        return Gloss(["x"], [Word("gato", "kot"), Word("la casa", "dom")])

    monkeypatch.setattr(services, "gloss", gloss)
    monkeypatch.setattr(services, "categorise", lambda words, *_: ["Home"] * len(words))
    conversation = talk(store, anna.id)  # Has an old message, "x"
    store.add_words(conversation, [Word("el gato", "kot", "corrected")])
    session = Session(store, conversation, "")
    finish_jobs(session)
    assert asked == []
    for text in ("Uno.", "Dos."):
        session.add(Message("tutor", text))
    session.add(Message("student", "Hola", language="es"))
    finish_jobs(session)
    assert asked == ["Dos.", "Uno."]  # Though the panel and translations are off
    assert results(store, anna) == {"el gato": (0, 1), "la casa": (0, 0)}
    assert {word.category for word in store.learned_words(anna.id, "es")} == {"Home"}
    assert [word.term for word in store.words(conversation)] == ["el gato"]


def test_translations_stop_while_the_llm_is_down(store, anna, monkeypatch):
    asked, shown = [], []

    def fail(text, *_):
        asked.append(text)
        raise services.ServiceError("not reachable")

    monkeypatch.setattr(services, "gloss", fail)
    conversation = talk(store, anna.id)
    for number in range(15):
        store.add_message(conversation, Message("tutor", str(number)))
    store.set_setting("translate", "on")
    session = Session(store, conversation, "")
    session.display.say = lambda text, style: shown.append(text)

    def run():
        for _ in range(50):
            session.tick()
            time.sleep(0.002)

    run()
    assert (asked, len(shown)) == (["14"], 1)
    monkeypatch.setattr(ui, "read_key", lambda timeout: "t")
    session.key()  # Off
    session.key()  # On: try again
    run()
    assert (asked[1:], len(shown)) == (["14"], 2)
    session.add(Message("tutor", "new"))  # The LLM has answered
    run()
    assert asked[2:] == ["new"]


def test_learned_words_can_be_removed(store, anna, monkeypatch):
    store.learn_words(talk(store, anna.id), [Word("gato", "kot"), Word("casa", "dom")])
    answers = [0, len(CATEGORIES)]
    monkeypatch.setattr(ui, "menu", lambda *args, **kwargs: answers.pop(0))
    progress.browse_words(store, "All words", store.learned_words(anna.id, "es"))
    assert list(results(store, anna)) == ["casa"]


def test_words_of_a_conversation_without_a_profile_are_not_learned(store, anna):
    store.learn_words(talk(store, None), [Word("gato", "kot")])
    assert results(store, anna) == {}
