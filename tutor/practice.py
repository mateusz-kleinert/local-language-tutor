"""Doing exercises: making the task for a word, and checking the answer."""

from dataclasses import dataclass

from . import services
from .exercises import compare, variants
from .languages import Language
from .vocabulary import LearnedWord

TRANSLATE, GAP = "translate", "gap"


@dataclass(frozen=True)
class Task:
    """One word to practise. The learner sees only question and hint."""

    question: str
    hint: str
    text: str  # The task in words, for the LLM
    expected: str
    accepted: list[str]
    solution: str  # Shown after answering
    spoken: str  # Said after answering
    target: Language  # The language of the answer


def make_task(
    word: LearnedWord,
    kind: str,
    into_learning: bool,
    learning: Language,
    fluent: Language,
    level: str,
) -> Task:
    if kind == GAP:
        gap = services.make_gap(word, learning, fluent, level)
        return Task(
            question=gap.question,
            hint=gap.translation,
            text=f"Fill the gap: {gap.question} ({gap.translation})",
            expected=gap.answer,
            # Not the word's other translations: they may not fit this sentence.
            accepted=[gap.answer, gap.sentence],
            solution=gap.sentence,
            spoken=gap.sentence,
            target=learning,
        )
    source, target = (fluent, learning) if into_learning else (learning, fluent)
    question, expected = word.translation, word.term
    if not into_learning:
        question, expected = expected, question
    return Task(
        question=question,
        hint=f"{source.name} → {target.name}",
        text=f"Translate from {source.name} to {target.name}: {question}",
        expected=expected,
        accepted=variants(expected),
        solution=expected,
        spoken=word.term,
        target=target,
    )


def check(
    task: Task, given: str, learning: Language, fluent: Language
) -> tuple[bool, str]:
    """Whether the answer is right, and what to say about it. Empty means unknown."""
    if not given:
        return False, ""
    match = compare(given, task.accepted, task.target)
    if match == "same":
        return True, ""
    if match == "accents":
        return True, "Mind the accents."
    return services.check_answer(
        task.text, task.expected, given, learning, fluent, task.target
    )
