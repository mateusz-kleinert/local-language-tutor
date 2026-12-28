import json

import pytest

from tutor.dictionary import Entry, lookup_messages, lookup_schema, parse_entry
from tutor.languages import LANGUAGES

ES, PL = LANGUAGES["es"], LANGUAGES["pl"]


def answer(**changes):
    return json.dumps(
        {
            "known": True,
            "entry_in_Spanish": "la *cuenta*",
            "translation_in_Polish": "rachunek",
            "grammar_in_Polish": "rzeczownik",
            "example_in_Spanish": "La cuenta, por favor.",
            "example_in_Polish": "Poproszę rachunek.",
            **changes,
        }
    )


def test_parse_entry():
    assert parse_entry(answer(), ES, PL) == Entry(
        "la cuenta", "rachunek", "rzeczownik", "La cuenta, por favor.", "Poproszę rachunek."
    )


def test_unknown_word():
    assert parse_entry(answer(known=False, entry_in_Spanish=""), ES, PL) is None


@pytest.mark.parametrize("content", ["", "[]", answer(translation_in_Polish="")])
def test_unusable_entry(content):
    with pytest.raises(ValueError):
        parse_entry(content, ES, PL)


def test_prompt_matches_schema_and_uses_context():
    messages = lookup_messages("banco", ES, PL, "Un banco del parque.")
    assert messages[-1] == {"role": "user", "content": "banco"}
    assert "Un banco del parque." in messages[0]["content"]
    for key in lookup_schema(ES, PL)["required"]:
        assert f'"{key}"' in messages[0]["content"]
    assert "just heard" not in lookup_messages("banco", ES, PL)[0]["content"]
