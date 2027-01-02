"""The statistics of a profile and its learned words by category."""

from . import services
from .categories import BATCH, CATEGORIES
from .languages import LANGUAGES
from .store import Profile, Store
from .vocabulary import LearnedWord

ALL = "All words"
UNSORTED = "Not sorted yet"


def describe_exercises(words: list[LearnedWord]) -> str:
    correct = sum(word.correct for word in words)
    failed = sum(word.failed for word in words)
    if not correct + failed:
        return "no exercises yet"
    share = round(100 * correct / (correct + failed))
    return f"{correct} correct · {failed} failed · {share}%"


def statistics(store: Store, profile: Profile) -> list[tuple[str, str]]:
    """Of the current language: names and values to show on the profile page."""
    words = store.learned_words(profile.id, profile.learning)
    exercises = sum(word.correct + word.failed for word in words)
    results = f" · {describe_exercises(words)}" if exercises else ""
    conversations = len(store.conversations(profile.id, profile.learning))
    turns = store.count_student_turns(profile.id, profile.learning)
    return [
        ("Conversations", str(conversations)),
        ("Times you spoke", str(turns)),
        ("Words learned", str(len(words))),
        ("Word exercises", f"{exercises}{results}"),
    ]


def sort_words(store: Store, profile: Profile) -> str:
    """Give a category to the words without one. Returns a problem to show, if any."""
    words = [
        word
        for word in store.learned_words(profile.id, profile.learning)
        if not word.category
    ]
    if not words:
        return ""
    learning, fluent = LANGUAGES[profile.learning], LANGUAGES[profile.fluent]
    problem = ""
    try:
        services.warm_up()
        for start in range(0, len(words), BATCH):
            batch = words[start : start + BATCH]
            try:
                categories = services.categorise(batch, learning, fluent)
            except services.UnusableAnswer as error:
                problem = f"Some words are not sorted yet: {error}"
                continue  # The other words may be easier
            for word, category in zip(batch, categories):
                store.set_category(word, category)
    except services.ServiceError as error:
        problem = f"Some words are not sorted yet: {error}"
    return problem


def groups(store: Store, profile: Profile) -> list[tuple[str, list[LearnedWord]]]:
    """All words, then those of each category in use. Empty without words."""
    words = store.learned_words(profile.id, profile.learning)
    if not words:
        return []
    found = [(ALL, words)]
    for name in [*CATEGORIES, ""]:
        group = [word for word in words if word.category == name]
        if group:
            found.append((name or UNSORTED, group))
    return found
