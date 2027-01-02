import json

import pytest

from tutor.languages import LANGUAGES
from tutor.store import Conversation, Message
from tutor.titles import EDGE_MESSAGES, MAX_LENGTH, parse_title, title_request
from tutor.web import describe


ES, PL = LANGUAGES["es"], LANGUAGES["pl"]


def test_request_has_topic_and_both_ends_of_a_long_conversation():
    history = [Message("student", f"<{i}>") for i in range(100)]
    messages, _ = title_request(
        Conversation(1, "es", "pl", "Bees", "now"), history, ES, PL
    )
    assert "in Polish" in messages[0]["content"]
    content = messages[1]["content"]
    assert "Bees" in content and "<0>" in content and "<99>" in content
    assert content.count("Learner:") == 2 * EDGE_MESSAGES


def test_title_is_cleaned_and_short():
    assert parse_title(json.dumps({"title": ' "Wakacje\nw Grecji." '})) == "Wakacje w Grecji"
    assert len(parse_title(json.dumps({"title": "słowo " * 50}))) <= MAX_LENGTH


@pytest.mark.parametrize("content", ["", "[]", "{}", '{"title": " . "}'])
def test_unusable_title(content):
    with pytest.raises(ValueError):
        parse_title(content)


def test_title_replaces_the_topic_in_lists():
    conversation = Conversation(1, "es", "pl", "a long topic", "now", "B1", "", "Zupa")
    assert describe(conversation) == "Zupa · Spanish (from Polish) · B1"
