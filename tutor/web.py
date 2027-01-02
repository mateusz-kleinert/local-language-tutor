"""The web application: a JSON API, and the pages that use it."""

import secrets
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config, practice, progress, services
from .article import ArticleError, read_article
from .categories import CATEGORIES
from .dictionary import Entry
from .exercises import choose_words
from .languages import LANGUAGES
from .levels import LEVELS
from .profiles import clean_name, describe_languages, describe_level
from .prompts import split_note
from .store import Conversation, Message, Profile, Store
from .tutoring import Busy, Gone, Tutoring
from .vocabulary import Word, split_sentences

STATIC = Path(__file__).parent / "static"
MAX_RECORDING = 25_000_000  # Bytes. Several minutes of sound
MAX_TASKS = 100  # Exercises waiting for their answer


class NewProfile(BaseModel):
    name: str = Field(max_length=80)
    fluent: str


class Name(BaseModel):
    name: str = Field(max_length=80)


class Level(BaseModel):
    level: str


class NewConversation(BaseModel):
    kind: Literal["general", "topic", "article"]
    text: str = Field("", max_length=2000)  # The topic or the address


class Text(BaseModel):
    text: str = Field(max_length=2000)


class Speech(Text):
    language: str


class GlossRequest(BaseModel):
    all_turns: bool


class Terms(BaseModel):
    terms: list[str]


class Category(BaseModel):
    category: str


class Round(BaseModel):
    group: str


class NewTask(BaseModel):
    word: int
    kind: Literal["translate", "gap"]
    into_learning: bool = True


def subject_of(conversation: Conversation) -> str:
    subject = conversation.title or conversation.topic or "General conversation"
    return f"Article: {subject}" if conversation.article else subject


def describe(conversation: Conversation) -> str:
    languages = describe_languages(conversation.learning, conversation.fluent)
    parts = [subject_of(conversation), languages, conversation.level]
    return " · ".join(part for part in parts if part)


def message_data(message: Message) -> dict:
    data = {
        "id": message.id,
        "role": message.role,
        "text": message.text,
        "note": split_note(message.note) if message.note else [],
        "translated": None,
        "words": None,
    }
    if message.gloss:
        data["translated"] = list(
            zip(split_sentences(message.text), message.gloss.translations)
        )
        data["words"] = [word_data(word) for word in message.gloss.words]
    return data


def word_data(word: Word) -> dict:
    return {"term": word.term, "translation": word.translation, "reason": word.reason}


def entry_data(entry: Entry | None) -> dict | None:
    return None if entry is None else vars(entry)


def create_app(data_dir: Path | None = None) -> FastAPI:
    tasks: OrderedDict[str, dict] = OrderedDict()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store((data_dir or config.DATA_DIR) / "history.db")
        app.state.store = store
        app.state.tutoring = Tutoring(store)
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def store() -> Store:
        return app.state.store

    def tutoring() -> Tutoring:
        return app.state.tutoring

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        """Other web pages in the same browser must not change anything."""
        origin = request.headers.get("origin")
        if (
            request.method not in ("GET", "HEAD")
            and origin
            and urlsplit(origin).netloc != request.headers.get("host")
        ):
            return JSONResponse({"detail": "Request from another site"}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"  # Pages change with the image
        return response

    # Also against other sites that point their own names at this computer
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    def problem(status: int):
        def handle(request: Request, error: Exception):
            return JSONResponse({"detail": str(error)}, status)

        return handle

    app.add_exception_handler(services.ServiceError, problem(502))
    app.add_exception_handler(ArticleError, problem(422))
    app.add_exception_handler(Busy, problem(409))
    app.add_exception_handler(
        Gone, lambda *_: JSONResponse({"detail": "It no longer exists."}, 404)
    )

    def get_profile(profile_id: int, learning: bool = False) -> Profile:
        """With learning, the profile must have a language to learn."""
        profile = store().profile(profile_id)
        if profile is None:
            raise HTTPException(404, "This profile no longer exists.")
        if learning and not profile.learning:
            raise HTTPException(409, "Choose a language to learn first.")
        return profile

    def profile_data(profile: Profile) -> dict:
        return {
            "id": profile.id,
            "name": profile.name,
            "fluent": profile.fluent,
            "learning": profile.learning,
            "level": profile.level,
            "levels": store().levels(profile),
        }

    def unique_name(name: str, own: Profile | None = None) -> str:
        """Needs the lock of the store."""
        name = clean_name(name)
        if not name:
            raise HTTPException(422, "Type a name.")
        if store().name_taken(name, own):
            raise HTTPException(409, f'The profile "{name}" already exists.')
        return name

    def known_language(code: str) -> str:
        if code not in LANGUAGES:
            raise HTTPException(422, "Unknown language")
        return code

    @app.get("/api/meta")
    def meta():
        return {
            "languages": {code: item.name for code, item in LANGUAGES.items()},
            "levels": {code: describe_level(code) for code in LEVELS},
            "categories": list(CATEGORIES),
        }

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/ready")
    def ready():
        services.check_ready()
        services.warm_up()
        return {}

    # Profiles

    @app.get("/api/profiles")
    def profiles():
        with store().lock:
            last = store().last_profile()
            return {
                "profiles": [profile_data(p) for p in store().profiles()],
                "last": last.id if last else None,
            }

    @app.post("/api/profiles")
    def create_profile(body: NewProfile):
        fluent = known_language(body.fluent)
        with store().lock:
            return profile_data(store().create_profile(unique_name(body.name), fluent))

    @app.post("/api/profiles/{profile_id}/select")
    def select_profile(profile_id: int):
        with store().lock:
            store().set_last_profile(get_profile(profile_id, learning=True))
        return {}

    @app.patch("/api/profiles/{profile_id}")
    def rename_profile(profile_id: int, body: Name):
        with store().lock:
            profile = get_profile(profile_id)
            name = unique_name(body.name, profile)
            return profile_data(store().rename_profile(profile, name))

    @app.put("/api/profiles/{profile_id}/languages/{code}")
    def set_level(profile_id: int, code: str, body: Level):
        """Adds the language, or changes its level."""
        with store().lock:
            profile = get_profile(profile_id)
            if known_language(code) == profile.fluent or body.level not in LEVELS:
                raise HTTPException(422, "Not a language or level to learn")
            return profile_data(store().set_level(profile, code, body.level))

    @app.post("/api/profiles/{profile_id}/languages/{code}/switch")
    def switch_language(profile_id: int, code: str):
        with store().lock:
            profile = get_profile(profile_id)
            if code not in store().levels(profile):
                raise HTTPException(422, "The profile does not learn this language.")
            return profile_data(store().switch_language(profile, code))

    @app.delete("/api/profiles/{profile_id}")
    def delete_profile(profile_id: int):
        with store().lock:
            profile = get_profile(profile_id)
            owned = {c.id for c, _ in store().conversations(profile.id)}
            tutoring().forget(owned)
            store().delete_profile(profile)
        return {}

    @app.get("/api/profiles/{profile_id}/statistics")
    def statistics(profile_id: int):
        with store().lock:
            profile = get_profile(profile_id, learning=True)
            return {
                "statistics": progress.statistics(store(), profile),
                "conversations": len(store().conversations(profile.id)),
            }

    # Conversations

    @app.post("/api/profiles/{profile_id}/conversations")
    def create_conversation(profile_id: int, body: NewConversation):
        get_profile(profile_id, learning=True)
        topic, article = "", ""
        if body.kind != "general":
            text = body.text.strip()
            if not text:
                raise HTTPException(422, "Type a topic or an address.")
            if body.kind == "topic":
                topic = text
            else:
                found = read_article(text)
                topic, article = found.title, found.text
        with store().lock:
            profile = get_profile(profile_id, learning=True)
            conversation = store().create_conversation(
                profile.learning, profile.fluent, topic, profile.level, article, profile.id
            )
        return {"id": conversation.id}

    @app.get("/api/profiles/{profile_id}/conversations")
    def history(profile_id: int, name: bool = True):
        """With name, also names the conversations that have no title yet.

        Not when the page only waits for them, or one that fails is tried forever.
        """
        with store().lock:
            profile = get_profile(profile_id, learning=True)
            entries = store().conversations(profile.id, profile.learning)
        for conversation, _ in entries:
            if name and not conversation.title:
                tutoring().request_title(conversation)
        return {
            "conversations": [
                {
                    "id": c.id,
                    "label": f"{c.created_at[:16]} · {describe(c)} · {turns} turns",
                }
                for c, turns in entries
            ],
            "pending": any(tutoring().background.pending(c.id) for c, _ in entries),
        }

    @app.get("/api/conversations/{conversation_id}")
    def conversation(conversation_id: int):
        # Asked first: what is done later is picked up by the next request.
        # The turn first: it adds its background jobs before it ends.
        pending = tutoring().in_turn(conversation_id) or tutoring().background.pending(
            conversation_id
        )
        with store().lock:
            found, _ = tutoring().load(conversation_id)
            return {
                "subject": subject_of(found),
                "level": found.level,
                "learning": found.learning,
                "fluent": found.fluent,
                "messages": [message_data(m) for m in store().messages(found)],
                "words": [word_data(w) for w in store().words(found)],
                "pending": pending,
                "problem": tutoring().background.take_problem(conversation_id),
            }

    @app.post("/api/conversations/{conversation_id}/reply")
    def reply(conversation_id: int):
        return message_data(tutoring().reply(conversation_id))

    async def recording(request: Request) -> bytes:
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_RECORDING:
                raise HTTPException(413, "The recording is too long.")
        return bytes(data)

    @app.post("/api/conversations/{conversation_id}/speech")
    async def speech(conversation_id: int, request: Request):
        data = await recording(request)
        message = await run_in_threadpool(tutoring().hear, conversation_id, data)
        return {"message": message_data(message) if message else None}

    @app.post("/api/conversations/{conversation_id}/glosses")
    def glosses(conversation_id: int, body: GlossRequest):
        tutoring().request_missing_glosses(conversation_id, body.all_turns)
        return {}

    @app.post("/api/conversations/{conversation_id}/leave")
    def leave(conversation_id: int):
        tutoring().leave(conversation_id)
        return {}

    @app.post("/api/conversations/{conversation_id}/words/remove")
    def remove_words(conversation_id: int, body: Terms):
        with store().lock:
            found, _ = tutoring().load(conversation_id)
            removed = [w for w in store().words(found) if w.term in body.terms]
            if removed:
                store().remove_words(found, removed)
        return {}

    # Dictionary

    @app.post("/api/conversations/{conversation_id}/dictionary")
    def look_up_in_conversation(conversation_id: int, body: Text):
        """With what the tutor just said as context. The word joins those to revise."""
        found, _ = tutoring().load(conversation_id)
        said = [m.text for m in store().messages(found) if m.role == "tutor"]
        entry = services.look_up(
            body.text,
            LANGUAGES[found.learning],
            LANGUAGES[found.fluent],
            said[-1] if said else "",
        )
        if entry:
            tutoring().save_words(
                found, [Word(entry.term, entry.translation, "looked up")]
            )
        return {"entry": entry_data(entry)}

    @app.post("/api/profiles/{profile_id}/dictionary")
    def look_up(profile_id: int, body: Text):
        profile = get_profile(profile_id, learning=True)
        entry = services.look_up(
            body.text, LANGUAGES[profile.learning], LANGUAGES[profile.fluent]
        )
        return {"entry": entry_data(entry)}

    # Sound

    @app.post("/api/speak")
    def speak(body: Speech):
        voice = LANGUAGES[known_language(body.language)].voice
        return Response(services.synthesise(body.text, voice), media_type="audio/wav")

    @app.post("/api/transcribe")
    async def transcribe(request: Request, language: str):
        """For spoken answers to exercises."""
        spoken = LANGUAGES[known_language(language)]
        data = await recording(request)
        heard = await run_in_threadpool(services.transcribe, data, spoken)
        return {"text": heard.text}

    # Words and exercises

    @app.post("/api/profiles/{profile_id}/words")
    def words(profile_id: int):
        """The words by category. Those without one are sorted first."""
        profile = get_profile(profile_id, learning=True)
        notice = progress.sort_words(store(), profile)
        return {
            "notice": notice,
            "groups": [
                {
                    "name": name,
                    "results": progress.describe_exercises(group),
                    "words": [
                        {**vars(w), "results": progress.describe_exercises([w])}
                        for w in group
                    ],
                }
                for name, group in progress.groups(store(), profile)
            ],
        }

    def own_word(profile: Profile, word_id: int):
        for word in store().learned_words(profile.id, profile.learning):
            if word.id == word_id:
                return word
        raise HTTPException(404, "This word no longer exists.")

    @app.put("/api/profiles/{profile_id}/words/{word_id}")
    def categorise_word(profile_id: int, word_id: int, body: Category):
        if body.category not in CATEGORIES:
            raise HTTPException(422, "Unknown category")
        with store().lock:
            word = own_word(get_profile(profile_id, learning=True), word_id)
            store().set_category(word, body.category)
        return {}

    @app.delete("/api/profiles/{profile_id}/words/{word_id}")
    def forget_word(profile_id: int, word_id: int):
        with store().lock:
            store().forget_word(own_word(get_profile(profile_id, learning=True), word_id))
        return {}

    @app.post("/api/profiles/{profile_id}/rounds")
    def new_round(profile_id: int, body: Round):
        """The words to practise, out of one group."""
        with store().lock:
            profile = get_profile(profile_id, learning=True)
            group = dict(progress.groups(store(), profile)).get(body.group, [])
        return {"words": [word.id for word in choose_words(group)]}

    @app.post("/api/profiles/{profile_id}/tasks")
    def new_task(profile_id: int, body: NewTask):
        with store().lock:
            profile = get_profile(profile_id, learning=True)
            word = own_word(profile, body.word)
        learning, fluent = LANGUAGES[profile.learning], LANGUAGES[profile.fluent]
        task = practice.make_task(
            word, body.kind, body.into_learning, learning, fluent, profile.level
        )
        key = secrets.token_urlsafe(8)
        tasks[key] = {"task": task, "word": word, "profile": profile, "result": None}
        while len(tasks) > MAX_TASKS:
            tasks.popitem(last=False)
        return {
            "task": key,
            "question": task.question,
            "hint": task.hint,
            "language": task.target.code,
            "language_name": task.target.name,
        }

    def get_task(key: str) -> dict:
        if key not in tasks:
            raise HTTPException(404, "This exercise has expired.")
        return tasks[key]

    @app.post("/api/tasks/{key}/answer")
    def answer(key: str, body: Text):
        """An empty answer means that the learner does not know."""
        entry = get_task(key)
        task, profile = entry["task"], entry["profile"]
        given = body.text.strip()
        success, why = practice.check(
            task, given, LANGUAGES[profile.learning], LANGUAGES[profile.fluent]
        )
        with store().lock:
            if entry["result"] is not None:
                raise HTTPException(409, "This exercise is already answered.")
            entry["result"] = success
            store().record_exercise(entry["word"], success)
        return {
            "correct": success,
            "why": why,
            "given": given,
            "solution": task.solution,
            "spoken": task.spoken,
            "spoken_language": profile.learning,
        }

    @app.post("/api/tasks/{key}/overrule")
    def overrule(key: str):
        """Speech recognition and the model both make mistakes."""
        with store().lock:
            entry = get_task(key)
            if entry["result"] is False:
                entry["result"] = True
                store().overrule_exercise(entry["word"].id)
        return {}

    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app
