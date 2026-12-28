import json

import pytest

from tutor.vocabulary import (
    Gloss,
    Word,
    changed_words,
    is_same_word,
    parse_gloss,
    parse_issues,
    split_sentences,
)


def words(*pairs):
    return [{"word": word, "meaning": meaning} for word, meaning in pairs]


def test_split_sentences():
    text = "¡Hola! ¿Qué tal? Bien… Cuesta 3.50 euros."
    assert split_sentences(text) == ["¡Hola!", "¿Qué tal?", "Bien…", "Cuesta 3.50 euros."]


def test_gloss_matches_sentences_and_survives_storage():
    content = json.dumps(
        {
            "translations": ["1. Cześć!", "Jak leci?"],
            "words": words(("Hola", "cześć"), ("hola", "hej"), ("", "x")),
        }
    )
    gloss = parse_gloss(content, "¡Hola! ¿Qué tal?")
    assert gloss == Gloss(["Cześć!", "Jak leci?"], [Word("Hola", "cześć")])
    assert Gloss.from_json(gloss.to_json()) == gloss


def test_gloss_with_a_missing_translation_is_refused():
    with pytest.raises(ValueError):
        parse_gloss('{"translations": ["Cześć!"], "words": []}', "¡Hola! ¿Qué tal?")


def test_changed_words():
    said = "Yo quiero una café"
    assert changed_words(said, "Yo quiero un café.") == ["un café"]
    assert changed_words("Mam dwa kot", "Mam dwa koty.") == ["koty"]


def test_same_word_with_and_without_article():
    assert is_same_word("La cuenta", "cuenta", "es")
    assert is_same_word("gato", "gato", "es")
    assert not is_same_word("cuenta", "tener en cuenta", "es")
    assert not is_same_word("fui", "fue", "es")
    assert not is_same_word("nada", "de nada", "es")
    assert not is_same_word("domu", "w domu", "pl")
    assert is_same_word("eine Katze", "Katze", "de")


def test_only_corrected_words_are_kept():
    content = json.dumps({"words": words(("fui", "poszedłem"), ("cine", "kino"))})
    assert parse_issues(content, "ayer voy al cine", "Ayer fui al cine", "x") == [
        Word("fui", "poszedłem", "corrected")
    ]


def test_only_explained_words_are_kept():
    content = json.dumps({"words": words(("la cuenta", "rachunek"), ("gato", "kot"))})
    assert parse_issues(content, "jak jest rachunek", "", "To *la cuenta*.") == [
        Word("la cuenta", "rachunek", "asked")
    ]
