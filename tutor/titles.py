"""Short titles that tell conversations apart in the history."""

import json
import textwrap

from .languages import Language
from .store import Conversation, Message

MAX_LENGTH = 60
EDGE_MESSAGES = 20  # Taken from each end of a long conversation

TITLE_PROMPT = """\
You name conversations between a {learning} learner and their tutor, so that the \
learner can find them in a list. The user gives one conversation. Reply in JSON \
with "title": what it was about, in {fluent}, in two to six words. Name the \
specific subjects, such as places, activities or situations, and prefer what the \
learner talked about most. Every conversation in the list is language practice, so \
do not mention learning, the tutor, the language or that it is a conversation. \
Write a plain phrase, not a sentence, without quotes or a full stop."""


def can_have_title(history: list[Message]) -> bool:
    """Not before the learner has said something."""
    return any(message.role == "student" for message in history)


def title_request(
    conversation: Conversation,
    history: list[Message],
    learning: Language,
    fluent: Language,
) -> tuple[list[dict[str, str]], dict]:
    """Messages and answer schema."""
    if len(history) > 2 * EDGE_MESSAGES:
        history = history[:EDGE_MESSAGES] + history[-EDGE_MESSAGES:]
    lines = []
    if conversation.topic.strip():
        kind = "Article discussed" if conversation.article else "Topic set by the learner"
        lines.append(f"{kind}: {conversation.topic.strip()}\n")
    for message in history:
        speaker = "Tutor" if message.role == "tutor" else "Learner"
        lines.append(f"{speaker}: {message.text}")
    schema = {
        "type": "object",
        "properties": {"title": {"type": "string"}},
        "required": ["title"],
    }
    prompt = TITLE_PROMPT.format(learning=learning.name, fluent=fluent.name)
    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": "\n".join(lines)},
    ], schema


def parse_title(content: str) -> str:
    """Raises ValueError if there is no title."""
    answer = json.loads(content)
    if not isinstance(answer, dict):
        raise ValueError("The answer is not an object")
    title = str(answer.get("title") or "").strip(" \n\t.*\"'„“”«»")
    if not title:
        raise ValueError("The answer has no title")
    return textwrap.shorten(title, MAX_LENGTH, placeholder="…")
