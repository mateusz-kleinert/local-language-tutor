import json
from dataclasses import replace

import pytest

from tutor import practice, services, ui
from tutor.exercises import ROUND, GapSentence, choose_words, compare, parse_check, parse_gap
from tutor.languages import LANGUAGES
from tutor.store import Message, Store
from tutor.vocabulary import LearnedWord, Word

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


@pytest.fixture
def round_of(tmp_path, monkeypatch):
    """Runs a round for one word with prepared answers. Returns (correct, failed)."""
    store = Store(tmp_path / "history.db")
    anna = store.create_profile("Anna", "es", "pl", "A1")
    conversation = store.create_conversation("es", "pl", "", "A1", "", anna.id)
    store.add_words(conversation, [Word("la cuenta", "rachunek", "asked")])

    def run(
        kind, keys=(), typed=(), heard=(), into_learning=True, verdict=False, term="la cuenta"
    ):
        keys, typed, heard = list(keys), list(typed), list(heard)

        class Fake(practice.Practice):
            def get_ready(self):
                pass

            def wait(self, function, status, stop=None):
                return function()

            def choose(self, status, allowed):
                key = keys.pop(0) if keys else "enter"
                assert key in allowed
                return key

            def hear(self, *languages):
                assert languages == (self.target,)
                return Message("student", heard.pop(0))

            def speak(self, segments):
                assert segments[0][1] == ES.voice

        class Screen:
            def __init__(self, title):
                pass

            __enter__ = lambda self: self
            __exit__ = lambda self, *error: None
            say = lambda self, *args: None
            add = lambda self, view: view(80)
            ask = lambda self, question: typed.pop(0)

        monkeypatch.setattr(ui, "Display", Screen)
        monkeypatch.setattr(services, "check_answer", lambda *_: (verdict, "why"))
        words = [replace(w, term=term) for w in store.learned_words(anna.id, "es")]
        Fake(store, anna, "", kind, into_learning, words).run()
        (word,) = store.learned_words(anna.id, "es")
        return word.correct, word.failed

    return run


def test_typing(round_of):
    assert round_of(practice.TYPE, typed=["la cuenta"]) == (1, 0)
    assert round_of(practice.TYPE, typed=["konto"], into_learning=False) == (1, 1)
    assert round_of(practice.TYPE, typed=["la factura"], verdict=True) == (2, 1)
    assert round_of(practice.TYPE, typed=[""]) == (2, 2)
    assert round_of(practice.TYPE, typed=["q"]) == (2, 2)
    assert round_of(practice.TYPE, keys=["c"], typed=["x"]) == (3, 2)


def test_speaking(round_of):
    assert round_of(practice.SPEAK, keys=[" ", " "], heard=["", "Rachunek."],
                    into_learning=False) == (1, 0)
    assert round_of(practice.SPEAK, keys=["q"]) == (1, 0)


def test_filling_the_gap(round_of, monkeypatch):
    made = GapSentence("La cuenta, por favor.", "La cuenta", "Poproszę rachunek.")
    monkeypatch.setattr(services, "make_gap", lambda *_: made)
    assert round_of(practice.GAP, keys=["t"], typed=["la cuenta"]) == (1, 0)
    assert round_of(practice.GAP, keys=[" "], heard=["La cuenta, por favor."]) == (2, 0)

    # Another meaning of the word is left to the LLM
    made = GapSentence("Voy al banco a sacar dinero.", "banco", "Idę do banku.")
    several = {"keys": ["t"], "term": "el banco, la orilla"}
    assert round_of(practice.GAP, typed=["orilla"], **several) == (2, 1)
    assert round_of(practice.GAP, typed=["el banco"], **several) == (3, 1)

    def fail(*_):
        raise services.UnusableAnswer("x")

    monkeypatch.setattr(services, "make_gap", fail)
    assert round_of(practice.GAP) == (3, 1)  # Skipped, not failed


def test_menus(tmp_path, monkeypatch):
    store = Store(tmp_path / "history.db")
    anna = store.create_profile("Anna", "es", "pl", "A1")
    shown, answers, started = [], [None], []

    def menu(title, options, *args, **kwargs):
        shown.append(title)
        return answers.pop(0)

    monkeypatch.setattr(ui, "menu", menu)
    practice.exercises(store, anna)
    assert shown[0].startswith("No words")

    conversation = store.create_conversation("es", "pl", "", "A1", "", anna.id)
    store.add_words(conversation, [Word("la cuenta", "rachunek", "asked")])
    store.set_category(store.learned_words(anna.id, "es")[0], "Home")

    class Fake:
        def __init__(self, store, profile, title, kind, into_learning, words):
            started.append((title, kind, into_learning, [w.term for w in words]))

        run = lambda self: None

    monkeypatch.setattr(practice, "Practice", Fake)
    # Speaking, from Spanish, in Home; then the gap, all words; then back
    answers += [1, 1, 1, 2, 0, None]
    practice.exercises(store, anna)
    assert started == [
        ("Translate by speaking · Home", "speak", False, ["la cuenta"]),
        ("Fill the gap in a sentence, by typing or speaking · All words", "gap", True,
         ["la cuenta"]),
    ]
