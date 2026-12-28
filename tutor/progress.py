"""The statistics of a profile and its learned words by category."""

from . import services, ui
from .categories import BATCH, CATEGORIES
from .languages import LANGUAGES
from .store import Profile, Store
from .vocabulary import LearnedWord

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
    ui.show_centred("Sorting your words into categories…")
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


def choose_group(
    store: Store, profile: Profile, title: str
) -> tuple[str, list[LearnedWord]] | None:
    """All words or one category, as its name and words. None if the user went back."""
    notice = sort_words(store, profile)
    words = store.learned_words(profile.id, profile.learning)
    if not words:
        ui.menu("No words learned yet", ["Back"])
        return None
    groups = [("All words", words)]
    for name in [*CATEGORIES, ""]:
        group = [word for word in words if word.category == name]
        if group:
            groups.append((name or UNSORTED, group))
    choice = ui.menu(
        title,
        [
            f"{name} · {len(group)} word{'' if len(group) == 1 else 's'}"
            f" · {describe_exercises(group)}"
            for name, group in groups
        ],
        notice=notice,
    )
    return None if choice is None else groups[choice]


def words_by_category(store: Store, profile: Profile) -> None:
    while group := choose_group(store, profile, f"Words by category · {profile.name}"):
        browse_words(store, *group)


def browse_words(store: Store, title: str, words: list[LearnedWord]) -> None:
    """The words of one category. Selecting one moves it elsewhere or removes it."""
    selected = 0
    while True:
        selected = ui.menu(
            f"{title} · select a word to move or remove it",
            [
                f"{word.term} = {word.translation} · {describe_exercises([word])}"
                for word in words
            ],
            selected,
        )
        if selected is None:
            return
        word, names = words[selected], list(CATEGORIES)
        choice = ui.menu(
            f"Category of {word.term}",
            [*names, "Remove this word"],
            names.index(word.category) if word.category in names else 0,
        )
        if choice == len(names):
            store.forget_word(word)
            return
        if choice is not None and names[choice] != word.category:
            store.set_category(word, names[choice])
            return  # The groups have changed
