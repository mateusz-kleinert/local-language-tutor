"""Profile names, and how languages and levels are described."""

from .languages import LANGUAGES
from .levels import LEVELS


def describe_languages(learning: str, fluent: str) -> str:
    return f"{LANGUAGES[learning].name} (from {LANGUAGES[fluent].name})"


def describe_level(code: str) -> str:
    return f"{code} · {LEVELS[code].name}"


def clean_name(name: str) -> str:
    return " ".join(name.split())
