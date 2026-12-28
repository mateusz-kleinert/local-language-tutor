"""Language levels (CEFR), and how the tutor speaks at each of them."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Level:
    code: str
    name: str
    length: str  # Of the tutor's reply
    style: str  # Words and grammar the tutor uses


_ALL = [
    Level(
        "A1",
        "Beginner",
        "one or two very short sentences",
        "Use only the few hundred most common everyday words. Use only the present "
        "tense, also in questions, never a past or future one. At most seven words in a sentence, with no subordinate clauses. Ask simple "
        "questions that can be answered in a few words.",
    ),
    Level(
        "A2",
        "Elementary",
        "one to three short, simple sentences",
        "Use common everyday words and basic tenses. Join ideas only with simple "
        "words such as and, but, because. No idioms.",
    ),
    Level(
        "B1",
        "Intermediate",
        "two or three sentences",
        "Use everyday vocabulary with a few less common words, all the usual tenses "
        "and simple subordinate clauses. Avoid rare idioms. Ask for reasons and "
        "experiences.",
    ),
    Level(
        "B2",
        "Upper intermediate",
        "two to four sentences",
        "Use varied vocabulary, common idioms and complex sentences. Discuss abstract "
        "subjects and ask the learner to argue for an opinion.",
    ),
    Level(
        "C1",
        "Advanced",
        "two to four sentences",
        "Speak as to an educated native speaker: precise and less common words, idioms "
        "and complex grammar. Ask demanding questions.",
    ),
    Level(
        "C2",
        "Proficient",
        "two to four sentences",
        "Speak exactly as with an educated native speaker, without simplifying "
        "anything: nuance, rare words, idioms, irony and cultural references. Ask "
        "demanding questions.",
    ),
]

LEVELS = {level.code: level for level in _ALL}

# For conversations from before levels could be chosen.
UNKNOWN = Level(
    "", "", "one to three short, simple sentences", "Adapt to the learner's level."
)
