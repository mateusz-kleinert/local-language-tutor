"""Looking up a typed word or phrase, answered by the tutor's model."""

import json
from dataclasses import dataclass

from .languages import Language

PROMPT = """\
You are a precise {learning}-{fluent} dictionary for a learner of {learning} who \
is fluent in {fluent}. The user gives a word or phrase in either language. Reply \
with one entry in JSON, with these fields in this order:
- "known": false if the text is not a real word or phrase in {learning} or \
{fluent}, even allowing for a small typo or missing accents. Otherwise true.
- "{term}": the {learning} word or phrase, spelled correctly. If the user wrote \
{fluent}, give its {learning} translation; if that word has clearly different \
meanings, such as "bank" for money and for a river, give one translation for each, \
separated by commas. If {learning} nouns have a gender shown by the article, \
always write a noun with its article, as in Spanish "el gato", "la cuenta" or \
German "der Hund". If the user wrote an inflected {learning} \
form, keep that form.
- "{translation}": what it means in {fluent}. Up to three common meanings, \
separated by commas. If the entry has several words for different meanings, \
explain each in the same order.
- "{grammar}": in {fluent}, a few words: the part of speech, the gender of a noun, \
and for an inflected form its base form and what the form is.
- "{example}": one short, natural {learning} sentence using it.
- "{example_translation}": that sentence in {fluent}.
If "known" is false, use empty strings for the rest. Plain text only."""


@dataclass(frozen=True)
class Entry:
    term: str  # In the language being learned, like example
    translation: str  # In the fluent language, like the rest
    grammar: str = ""
    example: str = ""
    example_translation: str = ""


def _keys(learning: Language, fluent: Language) -> dict[str, str]:
    """Field names that remind the model which language to write in."""
    target, known = learning.name.split()[0], fluent.name.split()[0]
    return {
        "term": f"entry_in_{target}",
        "translation": f"translation_in_{known}",
        "grammar": f"grammar_in_{known}",
        "example": f"example_in_{target}",
        "example_translation": f"example_in_{known}",
    }


def lookup_schema(learning: Language, fluent: Language) -> dict:
    keys = _keys(learning, fluent).values()
    return {
        "type": "object",
        "properties": {
            "known": {"type": "boolean"},
            **{key: {"type": "string"} for key in keys},
        },
        "required": ["known", *keys],
    }


def lookup_messages(
    text: str, learning: Language, fluent: Language, context: str = ""
) -> list[dict[str, str]]:
    """context is what the tutor just said, to pick the right meaning."""
    prompt = PROMPT.format(
        learning=learning.name, fluent=fluent.name, **_keys(learning, fluent)
    )
    if context:
        prompt += (
            "\n\nThe learner has just heard the text below. If the word appears in"
            " it, give the meaning it has there first. Otherwise ignore it.\n"
            f"{context}"
        )
    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": text},
    ]


def parse_entry(content: str, learning: Language, fluent: Language) -> Entry | None:
    """None means the word is unknown. Raises ValueError if unusable."""
    answer = json.loads(content)
    if not isinstance(answer, dict):
        raise ValueError("The answer is not an object")
    if answer.get("known") is False:
        return None
    entry = Entry(
        **{
            field: str(answer.get(key) or "").replace("*", "").strip()
            for field, key in _keys(learning, fluent).items()
        }
    )
    if not entry.term or not entry.translation:
        raise ValueError("The entry is incomplete")
    return entry
