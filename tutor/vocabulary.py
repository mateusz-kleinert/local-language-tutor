"""Translations of the tutor's sentences, and the words worth revising."""

import json
import re
from dataclasses import asdict, dataclass

from .languages import Language, articles

GLOSS_PROMPT = """\
You help a learner of {learning} who is fluent in {fluent}. The user gives \
numbered {learning} sentences. Reply in JSON:
- "translations": the {fluent} translation of each sentence, in the same order, \
one item per sentence, without the numbers. Translate naturally and completely.
- "words": the useful {learning} words and fixed phrases in these sentences, at \
most ten, in order of appearance. Leave out names, numbers, articles, pronouns \
and other very basic words. "word" is the {learning} dictionary form, "meaning" \
is its short {fluent} translation as used here."""

ISSUE_PROMPT = """\
You keep a revision list for a learner of {learning} who is fluent in {fluent}. \
The user gives what the learner said and how the tutor answered. Reply in JSON \
with "words": the {learning} words or short phrases that the learner got wrong or \
asked about, at most four. If changed words are listed, cover each of them: a \
word with a meaning of its own alone, but an article, preposition or similar \
together with the word it belongs to, such as "la mesa". "word" is the correct {learning} form, one to four \
words, never a whole sentence. "meaning" is the {fluent} translation of exactly that \
form, as used here. Leave out everything the learner already said correctly. Use an empty list if there is \
nothing worth revising."""


@dataclass(frozen=True)
class Word:
    term: str  # In the language being learned
    translation: str
    reason: str = ""  # Why it is worth revising. Empty for words just seen


@dataclass(frozen=True)
class LearnedWord:
    """A word in a profile's vocabulary, with the results of using it."""

    id: int
    term: str
    translation: str
    category: str = ""  # One of CATEGORIES. Empty until it is sorted
    correct: int = 0  # Sentences where the learner used it well
    failed: int = 0  # Sentences where the tutor had to correct it


@dataclass(frozen=True)
class Gloss:
    """What the learner may need to understand one message."""

    translations: list[str]  # One for each of split_sentences(text)
    words: list[Word]

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, content: str) -> "Gloss":
        data = json.loads(content)
        return cls(data["translations"], [Word(**word) for word in data["words"]])


def split_sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?…])\s+", text.strip()) if part]


def _words_schema(limit: int) -> dict:
    return {
        "type": "array",
        "maxItems": limit,
        "items": {
            "type": "object",
            "properties": {"word": {"type": "string"}, "meaning": {"type": "string"}},
            "required": ["word", "meaning"],
        },
    }


def _parse_words(answer: dict, reason: str = "") -> list[Word]:
    words, seen = [], set()
    for item in answer.get("words") or []:
        term = str(item.get("word") or "").strip(" .,;*")
        meaning = str(item.get("meaning") or "").strip(" .,;*")
        if term and meaning and term.lower() not in seen:
            seen.add(term.lower())
            words.append(Word(term, meaning, reason))
    return words


def gloss_request(
    text: str, learning: Language, fluent: Language
) -> tuple[list[dict[str, str]], dict]:
    """Messages and answer schema."""
    sentences = split_sentences(text)
    count = len(sentences)
    schema = {
        "type": "object",
        "properties": {
            "translations": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": count,
                "maxItems": count,
            },
            "words": _words_schema(10),
        },
        "required": ["translations", "words"],
    }
    prompt = GLOSS_PROMPT.format(learning=learning.name, fluent=fluent.name)
    numbered = "\n".join(f"{i}. {s}" for i, s in enumerate(sentences, 1))
    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": numbered},
    ], schema


def parse_gloss(content: str, text: str) -> Gloss:
    answer = json.loads(content)
    translations = [
        re.sub(r"^\d+\.\s*", "", str(item)).strip()
        for item in answer.get("translations") or []
    ]
    if len(translations) != len(split_sentences(text)):
        raise ValueError("Sentences and translations do not match")
    return Gloss(translations, _parse_words(answer))


def issue_request(
    said: str, corrected: str, note: str, learning: Language, fluent: Language
) -> tuple[list[dict[str, str]], dict]:
    lines = [f"Learner said: {said}"]
    if corrected:
        lines.append(f"Correct version: {corrected}")
        lines.append(f"Changed words: {', '.join(changed_words(said, corrected))}")
    lines.append(f"Tutor's note: {note}")
    schema = {
        "type": "object",
        "properties": {"words": _words_schema(4)},
        "required": ["words"],
    }
    prompt = ISSUE_PROMPT.format(learning=learning.name, fluent=fluent.name)
    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": "\n".join(lines)},
    ], schema


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def is_same_word(one: str, other: str, learning: str) -> bool:
    """Also true if only one of them has an article, as in "la cuenta".

    learning is the code of the language of both.
    """
    short, long = sorted((one.lower().split(), other.lower().split()), key=len)
    extra = long[: len(long) - len(short)]
    return long[len(extra) :] == short and (
        not extra or (len(extra) == 1 and extra[0] in articles(learning))
    )


def _contains(text: list[str], phrase: list[str]) -> bool:
    size = len(phrase)
    return any(text[i : i + size] == phrase for i in range(len(text) - size + 1))


def was_used_well(
    term: str, said: str, corrected: str, learning: str
) -> bool | None:
    """The result of using a word in a sentence. None if it was not needed there.

    corrected is what the learner should have said, or empty if that was right.
    """
    said_words = re.findall(r"\w+", said.lower())
    right_words = re.findall(r"\w+", corrected.lower()) or said_words
    phrase = re.findall(r"\w+", term.lower())
    forms = [phrase]
    if len(phrase) == 2 and phrase[0] in articles(learning):
        forms.append(phrase[1:])  # "la cuenta" is also practised in "una cuenta"
    for form in forms:
        if form and _contains(right_words, form):
            return _contains(said_words, form)
    return None


def changed_words(said: str, corrected: str) -> list[str]:
    """Words of the correction that the learner did not say."""
    words = re.findall(r"[\w'’]+", corrected)
    changed = []
    for index, word in enumerate(words):
        if _tokens(word) - _tokens(said):
            # A lone "un" is no use for revising, "un café" is.
            size = 2 if len(word) <= 2 else 1
            changed.append(" ".join(words[index : index + size]))
    return changed


def parse_issues(content: str, said: str, corrected: str, note: str) -> list[Word]:
    """Only words that the correction changed, or that the tutor explained."""
    if corrected:
        relevant, reason = _tokens(corrected) - _tokens(said), "corrected"
    else:
        relevant, reason = _tokens(note), "asked"
    return [
        word
        for word in _parse_words(json.loads(content), reason)
        if _tokens(word.term) & relevant and len(word.term.split()) <= 5
    ]
