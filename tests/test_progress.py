import json
import sqlite3

import pytest

from helpers import make_profile
from tutor import progress, services
from tutor.categories import BATCH, category_request, parse_categories
from tutor.languages import LANGUAGES
from tutor.store import Message, Store
from tutor.vocabulary import Word, was_used_well


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "history.db")


@pytest.fixture
def anna(store):
    return make_profile(store, "Anna")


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
    ola = make_profile(store, "Ola")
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
    ola = make_profile(store, "Ola")
    assert results(store, ola) == {}


def test_words_from_before_the_vocabulary_are_learned_once(tmp_path):
    path = tmp_path / "history.db"
    store = Store(path)
    anna = make_profile(store, "Anna")
    store.add_words(talk(store, anna.id), [Word("fui", "poszedłem", "corrected")])
    db = sqlite3.connect(path)
    db.execute("DROP TABLE vocabulary")
    db.close()
    for _ in range(2):
        assert results(Store(path), anna) == {"fui": (0, 1)}


def test_words_are_learned_after_an_interrupted_first_start(tmp_path, monkeypatch):
    path = tmp_path / "history.db"
    store = Store(path)
    anna = make_profile(store, "Anna")
    store.add_words(talk(store, anna.id), [Word("fui", "poszedłem", "corrected")])
    db = sqlite3.connect(path)
    db.execute("DROP TABLE vocabulary")
    db.close()

    def interrupt(*_):
        raise KeyboardInterrupt

    for step in ("_add_missing_columns", "_learn_from_history"):
        with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
            patch.setattr(Store, step, interrupt)
            Store(path)
    assert results(Store(path), anna) == {"fui": (0, 1)}


def test_first_profile_learns_only_words_in_its_fluent_language(store):
    english = store.create_conversation("es", "en", "")
    store.add_message(english, Message("tutor", "x"))
    store.add_words(english, [Word("la cuenta", "bill", "asked")])
    store.add_words(talk(store, None), [Word("el gato", "kot", "asked")])
    anna = make_profile(store, "Anna")
    assert len(store.conversations(anna.id)) == 2
    store.add_words(english, [Word("la casa", "house", "asked")])  # It is continued
    store.learn_words(english, [Word("la mesa", "table")])
    assert results(store, anna) == {"el gato": (0, 0)}
    assert [word.term for word in store.words(english)] == ["la cuenta", "la casa"]


def test_first_profile_learns_the_words_of_older_conversations(store):
    store.add_words(talk(store, None), [Word("la cuenta", "rachunek", "asked")])
    anna = make_profile(store, "Anna")
    assert results(store, anna) == {"la cuenta": (0, 0)}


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


def test_words_that_cannot_be_sorted_do_not_stop_the_rest(store, anna, monkeypatch):
    count = 2 * BATCH + 5
    store.add_words(talk(store, anna.id), [Word(f"w{i}", "x", "asked") for i in range(count)])

    def categorise(words, *_):
        if words[0].term == "w0":
            raise services.UnusableAnswer("unusable")
        return ["Home"] * len(words)

    monkeypatch.setattr(services, "warm_up", lambda: None)
    monkeypatch.setattr(services, "categorise", categorise)
    assert "unusable" in progress.sort_words(store, anna)
    left = [w.term for w in store.learned_words(anna.id, "es") if not w.category]
    assert left == [f"w{i}" for i in range(BATCH)]


def test_removed_words_are_forgotten_unless_listed_elsewhere(store, anna):
    ola = make_profile(store, "Ola")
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


def test_words_of_a_conversation_without_a_profile_are_not_learned(store, anna):
    store.learn_words(talk(store, None), [Word("gato", "kot")])
    assert results(store, anna) == {}


def test_words_stay_visible_when_sorting_fails(store, anna, monkeypatch):
    store.add_words(talk(store, anna.id), [Word("el gato", "kot", "asked")])

    def fail():
        raise services.ServiceError("not reachable")

    monkeypatch.setattr(services, "warm_up", fail)
    assert "not reachable" in progress.sort_words(store, anna)
    assert [name for name, _ in progress.groups(store, anna)] == [
        progress.ALL, progress.UNSORTED,
    ]
