"""Clients for the two containers."""

import httpx

from . import config
from .categories import category_request, parse_categories
from .dictionary import Entry, lookup_messages, lookup_schema, parse_entry
from .exercises import (
    GapSentence,
    check_request,
    gap_request,
    parse_check,
    parse_gap,
)
from .languages import Language
from .prompts import answer_schema, chat_messages, parse_answer
from .store import Conversation, Message
from .titles import parse_title, title_request
from .vocabulary import (
    Gloss,
    LearnedWord,
    Word,
    gloss_request,
    issue_request,
    parse_gloss,
    parse_issues,
)


# Room for an article and the recent turns. The same for every request, because
# Ollama loads the model again when it changes.
CONTEXT = 32768
ANSWER_LIMIT = 400  # Tokens
TIMEOUT = 180
TITLE_TIMEOUT = 30  # Nobody should wait long for a title when leaving


class ServiceError(Exception):
    """A problem to show to the user as it is."""


class UnusableAnswer(ServiceError):
    """The model answered, but not as asked."""


_client = httpx.Client(timeout=httpx.Timeout(TIMEOUT, connect=3), trust_env=False)


def _request(method: str, url: str, service: str, **kwargs) -> httpx.Response:
    try:
        response = _client.request(method, url, **kwargs)
        response.raise_for_status()
        return response
    except httpx.HTTPStatusError as error:
        raise ServiceError(
            f"The {service} service returned an error: {error.response.text[:300]}"
        ) from error
    except httpx.TimeoutException as error:
        raise ServiceError(f"The {service} service did not answer in time.") from error
    except httpx.TransportError as error:
        raise ServiceError(
            f"The {service} service is not reachable. In Podman Desktop, check that the"
            f" container local-language-tutor-{service} is running. If it has just"
            " started, it may still be loading: see its logs."
        ) from error


def check_ready() -> None:
    _request("GET", f"{config.SPEECH_URL}/health", "speech")
    tags = _request("GET", f"{config.OLLAMA_URL}/api/tags", "ollama").json()
    names = {model["name"] for model in tags.get("models") or []}
    if not {config.LLM_MODEL, f"{config.LLM_MODEL}:latest"} & names:
        raise ServiceError(
            f"The model {config.LLM_MODEL} is still downloading. Follow it in the logs"
            " of the container local-language-tutor-ollama in Podman Desktop."
        )


def warm_up() -> None:
    """Load the LLM into GPU memory, so that the first turn is not slow."""
    _request(
        "POST",
        f"{config.OLLAMA_URL}/api/generate",
        "ollama",
        json={"model": config.LLM_MODEL, "options": {"num_ctx": CONTEXT}},
    )


def transcribe(wav: bytes, *languages: Language) -> Message:
    """The speech must be in one of the languages."""
    response = _request(
        "POST",
        f"{config.SPEECH_URL}/transcribe",
        "speech",
        params={"languages": ",".join(language.code for language in languages)},
        content=wav,
    )
    heard = response.json()
    return Message("student", heard["text"], language=heard["language"])


def synthesise(text: str, voice: str) -> bytes:
    return _request(
        "POST",
        f"{config.SPEECH_URL}/speak",
        "speech",
        json={"text": text, "voice": voice},
    ).content


def _chat(
    messages: list[dict],
    schema: dict,
    temperature: float,
    parse,
    limit=ANSWER_LIMIT,
    timeout=TIMEOUT,
):
    """Ask the LLM for JSON and parse it, with one more try if it is unusable."""
    body = {
        "model": config.LLM_MODEL,
        "messages": messages,
        "format": schema,
        "stream": False,
        "think": False,
        "options": {"temperature": temperature, "num_ctx": CONTEXT, "num_predict": limit},
    }
    for _ in range(2):
        response = _request(
            "POST",
            f"{config.OLLAMA_URL}/api/chat",
            "ollama",
            json=body,
            timeout=httpx.Timeout(timeout, connect=3),
        )
        try:
            return parse(response.json()["message"]["content"])
        except ValueError:
            continue
    raise UnusableAnswer("The model gave an unusable answer. Please try again.")


def ask_tutor(
    learning: Language,
    fluent: Language,
    conversation: Conversation,
    history: list[Message],
) -> Message:
    student = history[-1] if history else None
    # The answer repeats what the learner said. A token is at least one letter or so.
    limit = ANSWER_LIMIT + (len(student.text) if student else 0)
    return _chat(
        chat_messages(learning, fluent, conversation, history),
        answer_schema(learning, fluent),
        0.6,
        lambda content: parse_answer(content, learning, fluent, student),
        limit=limit,
    )


def look_up(
    text: str, learning: Language, fluent: Language, context: str = ""
) -> Entry | None:
    return _chat(
        lookup_messages(text, learning, fluent, context),
        lookup_schema(learning, fluent),
        0.1,
        lambda content: parse_entry(content, learning, fluent),
    )


def gloss(text: str, learning: Language, fluent: Language) -> Gloss:
    """Translate the tutor's sentences and list their useful words."""
    messages, schema = gloss_request(text, learning, fluent)
    return _chat(messages, schema, 0.1, lambda c: parse_gloss(c, text), limit=900)


def make_title(
    conversation: Conversation,
    history: list[Message],
    learning: Language,
    fluent: Language,
) -> str:
    messages, schema = title_request(conversation, history, learning, fluent)
    return _chat(messages, schema, 0.1, parse_title, limit=100, timeout=TITLE_TIMEOUT)


def find_issues(
    said: str,
    corrected: str,
    note: str,
    learning: Language,
    fluent: Language,
    asked: bool = False,
) -> list[Word]:
    """The words that the learner got wrong or asked about."""
    messages, schema = issue_request(said, corrected, note, learning, fluent, asked)
    return _chat(
        messages, schema, 0.1, lambda c: parse_issues(c, said, corrected, note, asked)
    )


def categorise(
    words: list[LearnedWord], learning: Language, fluent: Language
) -> list[str]:
    """One of CATEGORIES for each word."""
    messages, schema = category_request(words, learning, fluent)
    return _chat(
        messages,
        schema,
        0.1,
        lambda c: parse_categories(c, len(words)),
        timeout=TITLE_TIMEOUT,
    )


def make_gap(
    word: LearnedWord, learning: Language, fluent: Language, level: str
) -> GapSentence:
    messages, schema = gap_request(word, learning, fluent, level)
    return _chat(messages, schema, 0.7, lambda c: parse_gap(c, word, learning))


def check_answer(
    task: str,
    expected: str,
    given: str,
    learning: Language,
    fluent: Language,
    answer: Language,
) -> tuple[bool, str]:
    """Whether an unexpected answer is right too, and why."""
    messages, schema = check_request(task, expected, given, learning, fluent, answer)
    return _chat(messages, schema, 0.1, parse_check)
