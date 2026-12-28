import json

import pytest

from tutor.languages import LANGUAGES
from tutor.vocabulary import (
    Gloss,
    Word,
    changed_words,
    is_same_word,
    issue_request,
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


def test_only_the_number_of_a_sentence_is_removed():
    content = json.dumps({"translations": ["3.50 euros is the price.", "2. 2.50?"], "words": []})
    gloss = parse_gloss(content, "Cuesta 3.50 euros. ¿2.50?")
    assert gloss.translations == ["3.50 euros is the price.", "2.50?"]
    content = json.dumps({"translations": ["1.50 euros."], "words": []})
    assert parse_gloss(content, "Son 1.50 euros.").translations == ["1.50 euros."]


@pytest.mark.parametrize(
    "answer",
    [
        [],
        None,
        {"translations": 1, "words": []},
        {"translations": ["x"], "words": ["gato"]},
        {"translations": ["x"], "words": 1},
    ],
)
def test_answers_in_another_shape_are_refused(answer):
    content = json.dumps(answer)
    with pytest.raises(ValueError):
        parse_gloss(content, "Hola.")
    if answer != {"translations": 1, "words": []}:
        with pytest.raises(ValueError):
            parse_issues(content, "x", "", "gato")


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
    assert is_same_word("l'eau", "eau", "fr")
    assert is_same_word("l’acqua", "acqua", "it")
    assert not is_same_word("aujourd'hui", "hui", "fr")
    assert not is_same_word("?", "la", "es")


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


def test_word_asked_about_in_a_wrong_sentence_is_kept():
    content = json.dumps(
        {"words": words(("significa", "znaczy"), ("cuenta", "rachunek"), ("gato", "kot"))}
    )
    said, corrected = "Qué significar cuenta", "¿Qué significa cuenta?"
    note = "*¿Qué significa cuenta?* *Cuenta* to rachunek."
    significa = Word("significa", "znaczy", "corrected")
    assert parse_issues(content, said, corrected, note, asked=True) == [
        significa, Word("cuenta", "rachunek", "asked"),
    ]
    assert parse_issues(content, said, corrected, note) == [significa]
    prompts = [
        issue_request(said, corrected, note, LANGUAGES["es"], LANGUAGES["pl"], asked)[0]
        for asked in (True, False)
    ]
    assert ["asked about a word" in p[-1]["content"] for p in prompts] == [True, False]
