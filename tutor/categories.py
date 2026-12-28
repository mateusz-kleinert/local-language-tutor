"""Sorting learned words by subject, so that they can be revised together."""

import json

from .languages import Language
from .vocabulary import LearnedWord

# What is stored and what the model chooses from, with a hint for the model.
CATEGORIES = {
    "Food and drink": "meals, ingredients, restaurants",
    "Home": "rooms, furniture, housework",
    "Family and people": "relatives, friends, describing people",
    "Body and health": "body parts, illness, doctors",
    "Clothes": "garments, shoes, getting dressed",
    "Shopping and money": "shops, prices, paying, banks",
    "Travel and transport": "trips, vehicles, hotels, directions",
    "City and places": "buildings, streets, public places",
    "Work and school": "jobs, office, studying",
    "Hobbies and culture": "sport, music, films, books, parties",
    "Technology and media": "computers, phones, internet, news",
    "Nature and weather": "animals, plants, landscape, climate",
    "Time and numbers": "days, months, hours, frequency, quantities",
    "Feelings and opinions": "emotions, likes, judgements",
    "Everyday actions": "common verbs that fit no subject above",
    "Phrases and grammar": "greetings, set phrases, prepositions, connecting words",
    "Other": "only if nothing else fits",
}
BATCH = 20  # Words in one request

PROMPT = """\
You sort the vocabulary of a learner of {learning} who is fluent in {fluent}. The \
user gives numbered {learning} words or phrases with their {fluent} meaning. Reply \
in JSON with "categories": the one category that fits each word best, in the same \
order, one item per word. Judge by the meaning, and prefer a specific subject. \
The categories are:
{categories}"""


def category_request(
    words: list[LearnedWord], learning: Language, fluent: Language
) -> tuple[list[dict[str, str]], dict]:
    """Messages and answer schema."""
    schema = {
        "type": "object",
        "properties": {
            "categories": {
                "type": "array",
                "items": {"type": "string", "enum": list(CATEGORIES)},
                "minItems": len(words),
                "maxItems": len(words),
            }
        },
        "required": ["categories"],
    }
    prompt = PROMPT.format(
        learning=learning.name,
        fluent=fluent.name,
        categories="\n".join(f"- {name}: {hint}" for name, hint in CATEGORIES.items()),
    )
    numbered = "\n".join(
        f"{i}. {word.term} = {word.translation}" for i, word in enumerate(words, 1)
    )
    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": numbered},
    ], schema


def parse_categories(content: str, count: int) -> list[str]:
    """Raises ValueError unless there is a known category for each word."""
    answer = json.loads(content)
    if not isinstance(answer, dict):
        raise ValueError("The answer is not an object")
    categories = answer.get("categories")
    if not isinstance(categories, list) or len(categories) != count:
        raise ValueError("Words and categories do not match")
    known = list(CATEGORIES)  # A list can also be searched for what is not a string
    if any(category not in known for category in categories):
        raise ValueError("Unknown category")
    return categories
