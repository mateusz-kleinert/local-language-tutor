import json

import pytest

from tutor.languages import LANGUAGES
from tutor.prompts import (
    GENERAL,
    MAX_MESSAGES,
    chat_messages,
    parse_answer,
    split_note,
    system_prompt,
)
from tutor.levels import LEVELS
from tutor.store import Conversation, Message

ES, PL = LANGUAGES["es"], LANGUAGES["pl"]


def about(topic="", level="", article=""):
    return Conversation(1, "es", "pl", topic, "now", level, article)


def test_prompt_names_languages_and_topic():
    prompt = system_prompt(ES, PL, about("ordering in a restaurant"))
    assert "friendly Spanish tutor" in prompt
    assert "fluent in Polish" in prompt
    assert "ordering in a restaurant" in prompt
    assert GENERAL not in prompt


@pytest.mark.parametrize("topic", ["", "   "])
def test_tutor_leads_without_a_topic(topic):
    assert GENERAL in system_prompt(ES, PL, about(topic))


def test_topic_with_braces_is_kept():
    assert "{fluent}" in system_prompt(ES, PL, about("about {fluent}"))


def test_article_is_in_the_prompt():
    prompt = system_prompt(ES, PL, about("Bees", article="Bees {like} flowers."))
    assert '"Bees"' in prompt
    assert "<article>\nBees {like} flowers.\n</article>" in prompt
    assert GENERAL not in prompt


def test_article_has_its_own_opening():
    assert "article" in chat_messages(ES, PL, about("Bees", article="Bees."), [])[1]["content"]
    assert "article" not in chat_messages(ES, PL, about("Bees"), [])[1]["content"]


def test_each_level_has_its_own_instructions():
    prompts = {system_prompt(ES, PL, about(level=code)) for code in ["", *LEVELS]}
    assert len(prompts) == len(LEVELS) + 1
    assert "level is A1 (Beginner)" in system_prompt(ES, PL, about(level="A1"))
    assert "Adapt to the learner's level" in system_prompt(ES, PL, about())


def test_long_history_is_cut_and_user_speaks_first():
    history = [Message("tutor", "0")]
    for i in range(1, 60):
        history.append(Message("student" if i % 2 else "tutor", str(i)))
    for length in (0, 1, 2, 59, 60):
        chat = chat_messages(ES, PL, about(), history[:length])
        roles = [m["role"] for m in chat]
        assert roles[:2] == ["system", "user"]
        assert all(a != b for a, b in zip(roles, roles[1:]))
        assert len(chat) <= MAX_MESSAGES + 2


def said(text, language="es"):
    return Message("student", text, language=language)


def answer(corrected="", note="", reply="¿Y tú?"):
    return json.dumps(
        {"corrected": corrected, "note_in_Polish": note, "reply_in_Spanish": reply}
    )


def test_correction_is_shown_before_its_explanation():
    content = answer("Voy al cine", "Tu trzeba *al*.", "¿Qué *película*?")
    assert parse_answer(content, ES, PL, said("voy a cine")) == Message(
        "tutor", "¿Qué película?", "*Voy al cine* Tu trzeba *al*.", corrected="Voy al cine"
    )


def test_correction_is_not_repeated_if_the_note_has_it():
    content = answer("Voy al cine", "Mówimy *voy al cine*.")
    assert parse_answer(content, ES, PL, said("voy a cine")).note == "Mówimy *voy al cine*."


def test_no_note_for_a_correct_sentence_or_the_opening():
    content = answer("Voy al cine.", "Świetnie!")
    assert parse_answer(content, ES, PL, said("voy al cine")).note == ""
    assert parse_answer(content, ES, PL).note == ""


def test_correct_question_about_the_language_keeps_its_answer():
    content = json.loads(answer("¿Qué significa cuenta?", "*Cuenta* to rachunek."))
    content["asked_about_language"] = True
    message = parse_answer(json.dumps(content), ES, PL, said("qué significa cuenta"))
    assert (message.corrected, message.note) == ("", "*Cuenta* to rachunek.")
    assert message.asked


def test_question_with_a_mistake_is_still_a_question():
    content = json.loads(answer("¿Qué significa cuenta?", "*Cuenta* to rachunek."))
    assert not parse_answer(json.dumps(content), ES, PL, said("qué significar cuenta")).asked
    content["asked_about_language"] = True
    message = parse_answer(json.dumps(content), ES, PL, said("qué significar cuenta"))
    assert message.corrected and message.asked


def test_question_in_the_fluent_language_keeps_its_answer():
    content = answer("¿Cómo es?", "Rachunek to *la cuenta*.")
    assert parse_answer(content, ES, PL, said("jak jest rachunek", "pl")).note.startswith("Rachunek")


@pytest.mark.parametrize(
    "content", ["", "{", "[]", '{"note_in_Polish": "x"}', answer(reply=" ")]
)
def test_parse_answer_rejects_unusable(content):
    with pytest.raises(ValueError):
        parse_answer(content, ES, PL, said("x"))


def test_split_note():
    assert split_note("Lepiej *voy a* niż **ir**.") == [
        ("Lepiej ", False),
        ("voy a", True),
        (" niż ", False),
        ("ir", True),
        (".", False),
    ]
    assert split_note("2 * 3") == [("2  3", False)]
    assert split_note("") == []


@pytest.mark.parametrize(
    "note, quotes",
    [
        ("Poprawiłem 'in the risk' na *at risk*.", ["'in the risk'", "at risk"]),
        ("Zamiast 'I don't like' lub \"he like\".", ["'I don't like'", '"he like"']),
        ("You don't need it, it's fine.", []),
        ("Mówimy „mi hotel” lub «tu hotel».", ["„mi hotel”", "«tu hotel»"]),
    ],
)
def test_other_quotation_marks_are_quotes_too(note, quotes):
    parts = split_note(note)
    assert [text for text, is_quote in parts if is_quote] == quotes
    assert "".join(text for text, _ in parts) == note.replace("*", "")


def test_last_message_reminds_of_the_language_of_the_note():
    history = [Message("tutor", "Hola"), said("voy a cine")]
    chat = chat_messages(ES, PL, about(), history)
    assert 'write "note_in_Polish" in Polish, not in Spanish' in chat[-1]["content"]
    assert history[-1].text == "voy a cine"
