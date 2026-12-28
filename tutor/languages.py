"""Languages offered in the menu, each with its Piper voice.

English, Polish and Spanish are tested. The rest should work but are untested.
Voices: https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/VOICES.md
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str  # Whisper language code
    name: str
    voice: str


_ALL = [
    Language("en", "English", "en_US-hfc_female-medium"),
    Language("pl", "Polish", "pl_PL-gosia-medium"),
    Language("es", "Spanish", "es_ES-davefx-medium"),
    Language("cs", "Czech", "cs_CZ-jirka-medium"),
    Language("da", "Danish", "da_DK-talesyntese-medium"),
    Language("nl", "Dutch", "nl_NL-ronnie-medium"),
    Language("fi", "Finnish", "fi_FI-harri-medium"),
    Language("fr", "French", "fr_FR-siwis-medium"),
    Language("de", "German", "de_DE-thorsten-medium"),
    Language("hu", "Hungarian", "hu_HU-anna-medium"),
    Language("it", "Italian", "it_IT-paola-medium"),
    Language("no", "Norwegian", "no_NO-talesyntese-medium"),
    Language("pt", "Portuguese (Brazil)", "pt_BR-faber-medium"),
    Language("ro", "Romanian", "ro_RO-mihai-medium"),
    Language("ru", "Russian", "ru_RU-irina-medium"),
    Language("sv", "Swedish", "sv_SE-nst-medium"),
    Language("tr", "Turkish", "tr_TR-dfki-medium"),
    Language("uk", "Ukrainian", "uk_UA-lada-medium"),
]

LANGUAGES = {language.code: language for language in _ALL}

# Words that may stand before a dictionary form without changing which word it is.
ARTICLES = {
    "en": "a an the to",
    "es": "el la los las un una unos unas",
    "fr": "le la les l un une des",
    "de": "der die das den dem des ein eine einen einem einer eines",
    "it": "il lo la i gli le l un uno una",
    "pt": "o a os as um uma",
    "nl": "de het een",
    "da": "en et",
    "no": "en ei et",
    "sv": "en ett",
    "ro": "un o",
    "hu": "a az egy",
}


def articles(code: str) -> list[str]:
    """Empty for a language without articles."""
    return ARTICLES.get(code, "").split()
