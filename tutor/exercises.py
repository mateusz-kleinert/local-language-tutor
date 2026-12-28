"""Exercises for learned words: choosing words, sentences with a gap, checking answers."""

import json
import random
import re
import unicodedata
from dataclasses import dataclass

from .languages import Language, articles
from .levels import LEVELS
from .vocabulary import LearnedWord

ROUND = 10  # Words in one round
GAP = "_____"

GAP_PROMPT = """\
You write exercises for a learner of {learning} who is fluent in {fluent}. The user \
gives a {learning} word or phrase with its {fluent} meaning. Reply in JSON:
- "sentence": one short, natural {learning} sentence that contains the word or \
phrase exactly as given, in the same form, once. The rest of the sentence must make \
its meaning clear. {level}
- "translation": the {fluent} translation of the whole sentence."""

CHECK_PROMPT = """\
You check the answers of a learner of {learning} who is fluent in {fluent}. The user \
gives the task, the expected answer and the learner's answer. Reply in JSON:
- "explanation": one short sentence in {fluent} that says why the learner's answer \
is right or wrong. Do not address anything else.
- "correct": true if the answer is a correct {answer} solution of the task: the \
expected answer, a synonym, or any other translation a dictionary lists for one of \
its meanings. It stays true if the expected answer is more precise, common or formal. \
False if it means something else, if it is in the wrong language, or if a \
{learning} word has a wrong ending, gender, article, tense or spelling."""


@dataclass(frozen=True)
class GapSentence:
    sentence: str
    answer: str  # The missing words, as they are in the sentence
    translation: str

    @property
    def question(self) -> str:
        return _pattern(self.answer).sub(GAP, self.sentence)


def choose_words(words: list[LearnedWord]) -> list[LearnedWord]:
    """One round: the words with the worst results first, otherwise at random."""
    shuffled = random.sample(words, len(words))
    return sorted(shuffled, key=lambda word: word.correct - word.failed)[:ROUND]


def variants(text: str) -> list[str]:
    """The text itself, and each part if it lists several, as in "bank, shore"."""
    parts = [part.strip() for part in re.split(r"[,;/]", text)]
    return [text, *(part for part in parts if part and part != text)]


def _plain(text: str) -> str:
    """Without accents."""
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.translate(str.maketrans("łø", "lo"))


def compare(given: str, accepted: list[str], language: Language) -> str | None:
    """"same", "accents" if only those differ, or None if it is another answer."""
    # A missing or added article is no mistake. A wrong one is.
    known = articles(language.code)

    def words(text):
        return re.findall(r"\w+", unicodedata.normalize("NFC", text).lower())

    def bare(tokens):
        return tokens[1:] if len(tokens) > 1 and tokens[0] in known else tokens

    def equal(one, other):
        return one == other or bare(one) == other or one == bare(other)

    answer = words(given)
    if not answer:
        return None
    if any(equal(answer, words(text)) for text in accepted):
        return "same"
    plain = words(_plain(given.lower()))
    if any(equal(plain, words(_plain(text.lower()))) for text in accepted):
        return "accents"
    return None


def _without_article(phrase: str, language: Language) -> str:
    """Empty if there is no article."""
    parts = re.match(r"(\w+)(?:\s+|['’]\s*)(.+)", phrase)  # Also "l'eau"
    return parts[2] if parts and parts[1].lower() in articles(language.code) else ""


def _pattern(phrase: str) -> re.Pattern:
    words = map(re.escape, re.findall(r"\w+", phrase))
    return re.compile(rf"(?<!\w){r'\W+'.join(words)}(?!\w)", re.IGNORECASE)


def gap_request(
    word: LearnedWord, learning: Language, fluent: Language, level: str
) -> tuple[list[dict[str, str]], dict]:
    """Messages and answer schema."""
    known = LEVELS.get(level)
    prompt = GAP_PROMPT.format(
        learning=learning.name,
        fluent=fluent.name,
        level=f"It must suit the level {known.code} ({known.name})." if known else "",
    )
    schema = {
        "type": "object",
        "properties": {
            "sentence": {"type": "string"},
            "translation": {"type": "string"},
        },
        "required": ["sentence", "translation"],
    }
    term = variants(word.term)[:2][-1]  # The first part, if there are several
    # With its article, the model writes things like "mi la cuenta".
    term = _without_article(term, learning) or term
    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": f"{term} = {word.translation}"},
    ], schema


def parse_gap(content: str, word: LearnedWord, learning: Language) -> GapSentence:
    """Raises ValueError if the word is not in the sentence."""
    answer = json.loads(content)
    if not isinstance(answer, dict):
        raise ValueError("The answer is not an object")
    sentence = str(answer.get("sentence") or "").replace("*", "").strip()
    translation = str(answer.get("translation") or "").replace("*", "").strip()
    forms = variants(word.term)
    # "una cuenta" will do for "la cuenta".
    forms += [bare for form in forms if (bare := _without_article(form, learning))]
    for form in forms:
        found = re.search(r"\w", form) and _pattern(form).search(sentence)
        context = re.findall(r"\w+", _pattern(form).sub("", sentence)) if found else []
        if len(context) >= 2 and translation:
            return GapSentence(sentence, found[0], translation)
    raise ValueError("The word is not in the sentence")


def check_request(
    task: str,
    expected: str,
    given: str,
    learning: Language,
    fluent: Language,
    answer: Language,
) -> tuple[list[dict[str, str]], dict]:
    """For answers that are not the expected one. answer is the language to use."""
    prompt = CHECK_PROMPT.format(
        learning=learning.name, fluent=fluent.name, answer=answer.name
    )
    schema = {
        "type": "object",
        "properties": {
            "explanation": {"type": "string"},
            "correct": {"type": "boolean"},
        },
        "required": ["explanation", "correct"],
    }
    text = f"Task: {task}\nExpected answer: {expected}\nLearner's answer: {given}"
    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": text},
    ], schema


def parse_check(content: str) -> tuple[bool, str]:
    """Whether the answer is right, and why."""
    answer = json.loads(content)
    if not isinstance(answer, dict) or not isinstance(answer.get("correct"), bool):
        raise ValueError("The answer has no verdict")
    return answer["correct"], str(answer.get("explanation") or "").replace("*", "").strip()
