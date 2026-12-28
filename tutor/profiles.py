"""The menus for choosing, creating and changing a profile."""

from . import ui
from .languages import LANGUAGES
from .levels import LEVELS
from .progress import statistics, words_by_category
from .store import Profile, Store


def describe_languages(learning: str, fluent: str) -> str:
    return f"{LANGUAGES[learning].name} (from {LANGUAGES[fluent].name})"


def describe_profile(profile: Profile) -> str:
    languages = describe_languages(profile.learning, profile.fluent)
    return f"{profile.name} · {languages} · {profile.level}"


def already_exists(name: str, learning: str, fluent: str) -> str:
    languages = describe_languages(learning, fluent)
    return f'The profile "{name} · {languages}" already exists.'


def choose_language(
    title: str, codes: list[str], preferred: str = "", notice: str = ""
) -> str | None:
    selected = codes.index(preferred) if preferred in codes else 0
    choice = ui.menu(title, [LANGUAGES[code].name for code in codes], selected, notice)
    return None if choice is None else codes[choice]


def choose_fluent(
    learning: str, preferred: str = "", notice: str = ""
) -> str | None:
    others = [code for code in LANGUAGES if code != learning]
    return choose_language(
        "Which language are you fluent in?", others, preferred, notice
    )


def choose_level(learning: str, preferred: str = "") -> str | None:
    codes = list(LEVELS)
    choice = ui.menu(
        f"What is your level in {LANGUAGES[learning].name}?",
        [f"{level.code} · {level.name}" for level in LEVELS.values()],
        codes.index(preferred) if preferred in codes else 0,
    )
    return None if choice is None else codes[choice]


def ask_name(question: str, notice: str = "") -> str | None:
    """None if the user went back."""
    name = ui.ask_centred(f"{question} (Enter to go back)", notice)
    return " ".join(name.split()) or None


def change_name(store: Store, profile: Profile) -> str | None:
    """A name that no other profile with the same languages has."""
    notice = ""
    while name := ask_name(f'New name for "{profile.name}"', notice):
        if not store.profile_exists(name, profile.learning, profile.fluent, profile):
            return name
        notice = already_exists(name, profile.learning, profile.fluent)
    return None


def change_fluent(store: Store, profile: Profile) -> str | None:
    """A fluent language that makes the profile different from all others."""
    preferred, notice = profile.fluent, ""
    while fluent := choose_fluent(profile.learning, preferred, notice):
        if not store.profile_exists(profile.name, profile.learning, fluent, profile):
            return fluent
        preferred = fluent
        notice = already_exists(profile.name, profile.learning, fluent)
    return None


def create_profile(store: Store) -> Profile | None:
    name = ask_name("What is your name?")
    if name is None:
        return None
    learning = notice = ""
    while True:
        learning = choose_language(
            "Which language do you want to learn?", list(LANGUAGES), learning, notice
        )
        if learning is None:
            return None
        fluent = choose_fluent(learning)
        if fluent is None:
            return None
        if not store.profile_exists(name, learning, fluent):
            break
        notice = already_exists(name, learning, fluent)
    level = choose_level(learning)
    if level is None:
        return None
    return store.create_profile(name, learning, fluent, level)


def choose_profile(store: Store, current: Profile | None = None) -> bool:
    """Choose or create the profile to use from now on. False if the user went back."""
    selected = None
    while True:
        profiles = store.profiles()
        if selected is None:
            selected = profiles.index(current) if current in profiles else 0
        selected = ui.menu(
            "Who is learning?" if profiles else "Create a profile to start",
            [describe_profile(profile) for profile in profiles] + ["New profile"],
            selected,
        )
        if selected is None:
            return False
        if selected < len(profiles):
            profile = profiles[selected]
        else:
            profile = create_profile(store)
        if profile is not None:
            store.set_active_profile(profile)
            return True


def confirm_delete(store: Store, profile: Profile) -> bool:
    count = len(store.conversations(profile.id))
    history = f" and its history ({count} conversation{'' if count == 1 else 's'})"
    choice = ui.menu(
        f'Delete the profile "{describe_profile(profile)}"?',
        ["No, keep it", "Yes, delete it"],
        notice=f"This deletes the profile{history if count else ''}. It cannot be undone.",
    )
    return choice == 1


def profile_page(store: Store, profile: Profile) -> None:
    """Statistics, and changing or deleting the profile. Changes are saved at once."""
    selected, notice = 0, ""
    while True:
        selected = ui.menu(
            f"Profile · {profile.name}",
            [
                "Words by category",
                f"Name: {profile.name}",
                f"Level in {LANGUAGES[profile.learning].name}: "
                f"{profile.level} · {LEVELS[profile.level].name}",
                f"Fluent language: {LANGUAGES[profile.fluent].name}",
                "Delete this profile",
                "Back",
            ],
            selected,
            notice,
            details=statistics(store, profile),
        )
        notice = ""
        if selected is None or selected == 5:
            return
        if selected == 0:
            words_by_category(store, profile)
            continue
        if selected == 4:
            if confirm_delete(store, profile):
                store.delete_profile(profile)
                return
            continue
        if selected == 3 and not store.can_change_fluent(profile):
            notice = (
                f"This profile already uses {LANGUAGES[profile.fluent].name} for its"
                " conversations and words."
                " For another fluent language, create a new profile."
            )
            continue
        if selected == 1:
            field, value = "name", change_name(store, profile)
        elif selected == 2:
            field, value = "level", choose_level(profile.learning, profile.level)
        else:
            field, value = "fluent", change_fluent(store, profile)
        if value is not None:
            profile = store.update_profile(profile, **{field: value})
