"""Shared by several test files."""

from tutor.store import Profile, Store


def make_profile(
    store: Store, name: str, learning: str = "es", fluent: str = "pl", level: str = "A1"
) -> Profile:
    """A profile that already learns a language."""
    profile = store.create_profile(name, fluent)
    store.set_level(profile, learning, level)
    return store.switch_language(profile, learning)
