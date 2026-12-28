"""Translations of the tutor's sentences, and the words worth revising."""

import json
import re
from dataclasses import asdict, dataclass, replace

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
form, as used here. Leave out everything the learner already said correctly, except a \
word they asked about. Use an empty list if there is nothing worth revising."""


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


def _parse_object(content: str) -> dict:
    """Raises ValueError if the answer is anything else."""
    answer = json.loads(content)
    if not isinstance(answer, dict):
        raise ValueError("The answer is not an object")
    return answer


def _parse_words(answer: dict) -> list[Word]:
    items = answer.get("words") or []
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ValueError("The words are not a list of objects")
    words, seen = [], set()
    for item in items:
        term = str(item.get("word") or "").strip(" .,;*")
        meaning = str(item.get("meaning") or "").strip(" .,;*")
        if term and meaning and term.lower() not in seen:
            seen.add(term.lower())
            words.append(Word(term, meaning))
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
    answer = _parse_object(content)
    items = answer.get("translations")
    if not isinstance(items, list) or len(items) != len(split_sentences(text)):
        raise ValueError("Sentences and translations do not match")
    translations = [
        # Only the sentence's own number, and not the start of one like "3.50"
        re.sub(rf"^\s*{number}\.(?!\d)", "", str(item)).strip()
        for number, item in enumerate(items, 1)
    ]
    return Gloss(translations, _parse_words(answer))


def issue_request(
    said: str,
    corrected: str,
    note: str,
    learning: Language,
    fluent: Language,
    asked: bool = False,
) -> tuple[list[dict[str, str]], dict]:
    """asked is whether the learner asked something about the language."""
    lines = [f"Learner said: {said}"]
    if corrected:
        lines.append(f"Correct version: {corrected}")
        lines.append(f"Changed words: {', '.join(changed_words(said, corrected))}")
    lines.append(f"Tutor's note: {note}")
    if asked and corrected:
        # Without this, small models list only the corrected words.
        lines.append(
            "The learner asked about a word. List that word too, although they said it"
            " correctly."
        )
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


def _split(text: str) -> list[str]:
    """The words in order. "l'eau" is two: the article and the noun."""
    return re.findall(r"\w+", text.lower())


def _tokens(text: str) -> set[str]:
    return set(_split(text))


def is_same_word(one: str, other: str, learning: str) -> bool:
    """Also true if only one of them has an article, as in "la cuenta" or "l'eau".

    learning is the code of the language of both.
    """
    short, long = sorted((_split(one), _split(other)), key=len)
    if not short:
        return one == other
    extra = long[: len(long) - len(short)]
    return long[len(extra) :] == short and (
        not extra or (len(extra) == 1 and extra[0] in articles(learning))
    )


def _contains(text: list[str], phrase: list[str]) -> bool:
    size = len(phrase)
    return any(text[i : i + size] == phrase for i in range(len(text) - size + 1))


def _translations(term: str, learning: str) -> list[list[str]]:
    """The words of each part of a term such as "el banco, la orilla"."""
    parts = re.split(r"[,;]", term)
    if len(parts) == 1:
        return [_split(term)]
    # A lone ending or article, as in "bueno, -a", is not a word to look for.
    phrases = [_split(part) for part in parts if not part.strip().startswith("-")]
    return [
        phrase
        for phrase in phrases
        if len(phrase) > 1
        or (phrase and len(phrase[0]) > 1 and phrase[0] not in articles(learning))
    ]


def was_used_well(
    term: str, said: str, corrected: str, learning: str
) -> bool | None:
    """The result of using a word in a sentence. None if it was not needed there.

    corrected is what the learner should have said, or empty if that was right.
    """
    said_words = _split(said)
    right_words = _split(corrected) or said_words
    results = [
        _was_phrase_used_well(phrase, said_words, right_words, articles(learning))
        for phrase in _translations(term, learning)
    ]
    used = [result for result in results if result is not None]
    return all(used) if used else None


def _was_phrase_used_well(
    phrase: list[str], said: list[str], right: list[str], known: list[str]
) -> bool | None:
    if phrase and _contains(right, phrase):
        return _contains(said, phrase)
    if len(phrase) != 2 or phrase[0] not in known or phrase[1] not in right:
        return None
    # "la cuenta" is also practised in "una cuenta", but not in "un cuenta".
    noun = phrase[1]

    def used_articles(words):
        return {a for a, word in zip(words, words[1:]) if word == noun and a in known}

    return noun in said and used_articles(right) <= used_articles(said)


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


def parse_issues(
    content: str, said: str, corrected: str, note: str, asked: bool = False
) -> list[Word]:
    """Only words that the correction changed, or that the tutor explained."""
    changed = _tokens(corrected) - _tokens(said)
    explained = _tokens(note) if asked or not corrected else set()
    words = []
    for word in _parse_words(_parse_object(content)):
        tokens = _tokens(word.term)
        if len(word.term.split()) > 5 or not tokens & (changed | explained):
            continue
        words.append(replace(word, reason="corrected" if tokens & changed else "asked"))
    return words
