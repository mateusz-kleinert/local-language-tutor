"""The menus for profiles, and for the languages and levels of a profile."""

from . import ui
from .languages import LANGUAGES
from .levels import LEVELS
from .progress import statistics, words_by_category
from .store import Profile, Store


def describe_languages(learning: str, fluent: str) -> str:
    return f"{LANGUAGES[learning].name} (from {LANGUAGES[fluent].name})"


def describe_level(code: str) -> str:
    return f"{code} · {LEVELS[code].name}"


def choose_language(title: str, codes: list[str]) -> str | None:
    choice = ui.menu(title, [LANGUAGES[code].name for code in codes])
    return None if choice is None else codes[choice]


def choose_level(learning: str, preferred: str = "") -> str | None:
    codes = list(LEVELS)
    choice = ui.menu(
        f"What is your level in {LANGUAGES[learning].name}?",
        [describe_level(code) for code in codes],
        codes.index(preferred) if preferred in codes else 0,
    )
    return None if choice is None else codes[choice]


def ask_name(store: Store, question: str, own: Profile | None = None) -> str | None:
    """A name that no other profile has. None if the user went back."""
    notice = ""
    while True:
        answer = ui.ask_centred(f"{question} (Enter to go back)", notice)
        name = " ".join(answer.split())
        if not name:
            return None
        if not store.name_taken(name, own):
            return name
        notice = f'The profile "{name}" already exists.'


def create_profile(store: Store) -> Profile | None:
    name = ask_name(store, "What is your name?")
    if name is None:
        return None
    fluent = choose_language(
        "What is your native language? It cannot be changed later.", list(LANGUAGES)
    )
    return None if fluent is None else store.create_profile(name, fluent)


def add_language(store: Store, profile: Profile, codes: list[str]) -> Profile | None:
    """Start to learn one of these languages. None if the user went back."""
    while learning := choose_language("Which language do you want to learn?", codes):
        if level := choose_level(learning):
            store.set_level(profile, learning, level)
            return store.switch_language(profile, learning)
    return None


def switch_language(store: Store, profile: Profile) -> Profile | None:
    """Choose or add the language to learn from now on. None if the user went back."""
    levels = store.levels(profile)
    learned = list(levels)
    others = [code for code in LANGUAGES if code not in (profile.fluent, *learned)]
    if not learned:
        return add_language(store, profile, others)
    options = [f"{LANGUAGES[code].name} · {level}" for code, level in levels.items()]
    if others:
        options.append("Learn another language")
    selected = learned.index(profile.learning) if profile.learning in learned else 0
    while True:
        selected = ui.menu("Which language do you want to practise?", options, selected)
        if selected is None:
            return None
        if selected < len(learned):
            return store.switch_language(profile, learned[selected])
        if added := add_language(store, profile, others):
            return added


def choose_profile(store: Store) -> Profile | None:
    """Choose or create the profile to use from now on. None to close the app.

    A profile without a language to learn first has to choose one.
    """
    ids = [profile.id for profile in store.profiles()]
    last = store.last_profile()
    # A profile if there is one: the first option creates one.
    selected = 1 + ids.index(last.id) if last else min(1, len(ids))
    while True:
        profiles = store.profiles()
        selected = ui.menu(
            "Who is learning?" if profiles else "Create a profile to start",
            ["New profile", *(profile.name for profile in profiles), "Exit"],
            selected,
            gaps=sorted({1, len(profiles) + 1}),  # The same if there are no profiles
        )
        if selected is None or selected > len(profiles):
            return None
        if selected > 0:
            profile = profiles[selected - 1]
        else:
            profile = create_profile(store)
            if profile is not None:
                selected = len(profiles) + 1  # It is the last one from now on
        if profile is not None and not profile.learning:
            profile = switch_language(store, profile)
        if profile is not None:
            store.set_last_profile(profile)
            return profile


def confirm_delete(store: Store, profile: Profile) -> bool:
    count = len(store.conversations(profile.id))
    history = f" and its history ({count} conversation{'' if count == 1 else 's'})"
    choice = ui.menu(
        f'Delete the profile "{profile.name}" with all its languages?',
        ["No, keep it", "Yes, delete it"],
        notice=f"This deletes the profile{history if count else ''}. It cannot be undone.",
    )
    return choice == 1


def profile_page(store: Store, profile: Profile) -> None:
    """Statistics of the current language, and changing or deleting the profile.

    The levels of all its languages can be changed. Changes are saved at once.
    """
    selected = 0
    while True:
        levels = store.levels(profile)
        options = {
            "words": "Words by category",
            "name": f"Name: {profile.name}",
            **{
                code: f"Level in {LANGUAGES[code].name}: {describe_level(level)}"
                for code, level in levels.items()
            },
            "delete": "Delete this profile",
            "back": "Back",
        }
        languages = describe_languages(profile.learning, profile.fluent)
        selected = ui.menu(
            f"Profile · {profile.name} · {languages}",
            list(options.values()),
            selected,
            details=statistics(store, profile),
        )
        choice = "back" if selected is None else list(options)[selected]
        if choice == "back":
            return
        if choice == "words":
            words_by_category(store, profile)
        elif choice == "name":
            if name := ask_name(store, f'New name for "{profile.name}"', profile):
                profile = store.rename_profile(profile, name)
        elif choice == "delete":
            if confirm_delete(store, profile):
                store.delete_profile(profile)
                return
        elif level := choose_level(choice, levels[choice]):
            profile = store.set_level(profile, choice, level)
