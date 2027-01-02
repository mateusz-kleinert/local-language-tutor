import json

import pytest

from tutor import practice, services
from tutor.exercises import ROUND, GapSentence, choose_words, compare, parse_check, parse_gap
from tutor.languages import LANGUAGES
from tutor.vocabulary import LearnedWord


ES, PL = LANGUAGES["es"], LANGUAGES["pl"]


@pytest.mark.parametrize(
    "given, accepted, result",
    [
        ("La cuenta.", ["la cuenta"], "same"),
        ("cuenta", ["la cuenta"], "same"),
        ("la cuenta", ["cuenta"], "same"),
        ("el cuenta", ["la cuenta"], None),
        ("sé", ["no sé"], None),
        ("cafe", ["un café"], "accents"),
        ("orilla", ["banco, orilla", "banco", "orilla"], "same"),
        ("...", ["..."], None),
    ],
)
def test_compare(given, accepted, result):
    assert compare(given, accepted, ES) == result


def test_compare_polish_letters():
    assert compare("lodówka", ["lodówka"], PL) == "same"
    assert compare("slowo", ["słowo"], PL) == "accents"


def gap(sentence, term):
    content = json.dumps({"sentence": sentence, "translation": "x"})
    return parse_gap(content, LearnedWord(1, term, "y"), ES)


def test_gap():
    made = gap("La cuenta, por favor.", "la cuenta")
    assert (made.answer, made.question) == ("La cuenta", "_____, por favor.")
    assert gap("Quiero una cuenta.", "la cuenta").question == "Quiero una _____."
    assert gap("Voy al banco.", "orilla, banco").question == "Voy al _____."


def test_gap_with_an_elided_article():
    content = json.dumps({"sentence": "Je bois une eau froide.", "translation": "x"})
    made = parse_gap(content, LearnedWord(1, "l'eau", "woda"), LANGUAGES["fr"])
    assert made.question == "Je bois une _____ froide."


@pytest.mark.parametrize("sentence", ["Tengo cuentas.", "La cuenta.", ""])
def test_unusable_gap(sentence):
    with pytest.raises(ValueError):
        gap(sentence, "la cuenta")


def test_check_needs_a_verdict():
    assert parse_check('{"explanation": "Tak.", "correct": true}') == (True, "Tak.")
    with pytest.raises(ValueError):
        parse_check('{"explanation": "Tak."}')


def test_worst_words_come_first():
    words = [LearnedWord(i, str(i), "x", correct=5) for i in range(20)]
    bad = LearnedWord(99, "bad", "x", failed=1)
    chosen = choose_words([*words, bad])
    assert chosen[0] == bad and len(set(chosen)) == ROUND


WORD = LearnedWord(1, "la cuenta", "rachunek")


def test_translation_task_in_both_directions():
    into = practice.make_task(WORD, practice.TRANSLATE, True, ES, PL, "A1")
    assert (into.question, into.expected, into.target) == ("rachunek", "la cuenta", ES)
    back = practice.make_task(WORD, practice.TRANSLATE, False, ES, PL, "A1")
    assert (back.question, back.expected, back.target) == ("la cuenta", "rachunek", PL)
    assert back.spoken == "la cuenta"


def test_checking_asks_the_llm_only_about_other_answers(monkeypatch):
    asked = []
    monkeypatch.setattr(
        services, "check_answer", lambda *args: asked.append(args) or (True, "why")
    )
    task = practice.make_task(WORD, practice.TRANSLATE, True, ES, PL, "A1")
    assert practice.check(task, "cuenta", ES, PL) == (True, "")
    assert practice.check(task, "", ES, PL) == (False, "")
    assert asked == []
    assert practice.check(task, "la factura", ES, PL) == (True, "why")
    assert len(asked) == 1


def test_gap_task_does_not_accept_other_translations(monkeypatch):
    made = GapSentence("Voy al banco.", "banco", "Idę do banku.")
    monkeypatch.setattr(services, "make_gap", lambda *_: made)
    task = practice.make_task(WORD, practice.GAP, True, ES, PL, "A1")
    assert task.question == "Voy al _____."
    assert task.accepted == ["banco", "Voy al banco."]
