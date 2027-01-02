"""Conversation history in SQLite."""

import sqlite3
import threading
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import wraps
from pathlib import Path

from .languages import LANGUAGES
from .vocabulary import Gloss, LearnedWord, Word, is_same_word

PROFILES = """
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    fluent TEXT NOT NULL,
    learning TEXT NOT NULL DEFAULT ''
);
"""
SCHEMA = PROFILES + """
CREATE TABLE IF NOT EXISTS profile_languages (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES profiles(id),
    learning TEXT NOT NULL,
    level TEXT NOT NULL,
    UNIQUE (profile_id, learning)
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    learning TEXT NOT NULL,
    fluent TEXT NOT NULL,
    topic TEXT NOT NULL,
    created_at TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT '',
    article TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    profile_id INTEGER REFERENCES profiles(id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL CHECK (role IN ('tutor', 'student')),
    text TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    corrected TEXT NOT NULL DEFAULT '',
    gloss TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS words (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    term TEXT NOT NULL COLLATE NOCASE,
    translation TEXT NOT NULL,
    reason TEXT NOT NULL,
    UNIQUE (conversation_id, term)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
VOCABULARY = """
CREATE TABLE vocabulary (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES profiles(id),
    learning TEXT NOT NULL,
    term TEXT NOT NULL,
    translation TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    correct INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Profile:
    """One person, with the language they are learning now. See Store.levels()."""

    id: int
    name: str  # No two profiles have the same
    fluent: str  # The native language. Never changes: words are translated into it
    learning: str = ""  # Empty until the first language is chosen
    level: str = ""  # In the language they are learning now


@dataclass(frozen=True)
class Conversation:
    id: int
    learning: str
    fluent: str
    topic: str  # The title if there is an article. Empty for a general conversation
    created_at: str
    level: str = ""  # Empty in conversations from before levels existed
    article: str = ""  # The text to talk about, if any
    title: str = ""  # Made by the LLM. Empty until then


@dataclass
class Message:
    role: str  # "tutor" or "student"
    text: str
    note: str = ""
    language: str = ""  # Set for the student, who may use either language
    corrected: str = ""  # What the student should have said, if not that
    gloss: Gloss | None = None  # Made later, and only when it is wanted
    # Whether the tutor answers a question about the language. Not stored
    asked: bool = field(default=False, compare=False)
    id: int | None = field(default=None, compare=False)


def _name_key(name: str) -> str:
    """Equal for names that differ only in case or in how accents are encoded."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def _now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _locked(method):
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)

    return locked


def _thread_safe(cls):
    """Let one thread at a time into each public method."""
    for name, method in list(vars(cls).items()):
        if callable(method) and not name.startswith("_"):
            setattr(cls, name, _locked(method))
    return cls


@_thread_safe
class Store:
    """Safe to share between threads. Hold lock to make several calls one step."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._add_missing_columns()
        self._add_vocabulary()
        self._merge_profiles()

    def _add_missing_columns(self) -> None:
        """Bring a history from an earlier version up to date."""
        text = "TEXT NOT NULL DEFAULT ''"
        added = {
            "messages": {"corrected": text, "gloss": text},
            "conversations": {
                "level": text,
                "article": text,
                "title": text,
                "profile_id": "INTEGER REFERENCES profiles(id)",
            },
        }
        for table, columns in added.items():
            present = {row[1] for row in self._db.execute(f"PRAGMA table_info({table})")}
            for column, kind in columns.items():
                if column not in present:
                    with self._db:
                        self._db.execute(
                            f"ALTER TABLE {table} ADD COLUMN {column} {kind}"
                        )

    def _add_vocabulary(self) -> None:
        """Create the vocabulary, with the words saved before there was one.

        Both in one transaction: if it is interrupted, the next start does it again.
        """
        if self._db.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'vocabulary'"
        ).fetchone():
            return
        with self._db:
            self._db.execute("BEGIN")  # Python does not start one for CREATE
            self._db.execute(VOCABULARY)
            for profile in self.profiles():  # Also reads those of an earlier version
                self._learn_from_history(profile)

    def _merge_profiles(self) -> None:
        """Make one profile of those with the same name.

        In earlier versions a profile had one language to learn, with its level.
        Profiles with the same name but another native language stay apart, because
        their words are translated into it. That language is added to their name.
        """
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(profiles)")}
        if "level" not in columns:
            return
        rows = self._db.execute(
            "SELECT id, name, learning, fluent, level FROM profiles ORDER BY id"
        ).fetchall()
        last = self.get_setting("profile")
        merged: dict[tuple[str, str], int] = {}  # Ids by name and native language
        with self._db:
            self._db.execute("BEGIN")  # Python does not start one for these statements
            self._db.execute("DROP TABLE profiles")
            self._db.execute(PROFILES)
            for old_id, name, learning, fluent, level in rows:
                profile_id = merged.setdefault((_name_key(name), fluent), old_id)
                if profile_id == old_id:
                    while self.name_taken(name):
                        name += f" ({LANGUAGES[fluent].name})"
                    self._db.execute(
                        "INSERT INTO profiles (id, name, fluent, learning)"
                        " VALUES (?, ?, ?, ?)",
                        (profile_id, name, fluent, learning),
                    )
                for table in ("conversations", "vocabulary"):
                    self._db.execute(
                        f"UPDATE {table} SET profile_id = ? WHERE profile_id = ?",
                        (profile_id, old_id),
                    )
                self._add_language(profile_id, learning, level)
                if str(old_id) == last:
                    self._db.execute(
                        "UPDATE profiles SET learning = ? WHERE id = ?",
                        (learning, profile_id),
                    )
                    self._db.execute(
                        "UPDATE settings SET value = ? WHERE key = 'profile'",
                        (str(profile_id),),
                    )
            for profile in self.profiles():
                self._add_languages_from_history(profile)
                for learning in self.levels(profile):
                    self._merge_words(profile.id, learning)

    def _merge_words(self, profile_id: int, learning: str) -> None:
        """Join the results of words that are there twice. Needs a transaction."""
        kept: list[LearnedWord] = []
        for word in self.learned_words(profile_id, learning):
            for same in kept:
                if is_same_word(same.term, word.term, learning):
                    self._db.execute(
                        "UPDATE vocabulary SET correct = correct + ?, failed = failed + ?,"
                        " category = CASE category WHEN '' THEN ? ELSE category END"
                        " WHERE id = ?",
                        (word.correct, word.failed, word.category, same.id),
                    )
                    self._db.execute("DELETE FROM vocabulary WHERE id = ?", (word.id,))
                    break
            else:
                kept.append(word)

    def _add_language(self, profile_id: int, learning: str, level: str) -> None:
        """Does nothing if the profile has the language. Needs a transaction."""
        self._db.execute(
            "INSERT OR IGNORE INTO profile_languages (profile_id, learning, level)"
            " VALUES (?, ?, ?)",
            (profile_id, learning, level),
        )

    def _add_languages_from_history(self, profile: Profile) -> None:
        """So that all its conversations can be reached. Needs a transaction.

        The level is that of the last conversation that has one.
        """
        conversations = [conversation for conversation, _ in self.conversations(profile.id)]
        for conversation in sorted(conversations, key=lambda c: not c.level):
            if conversation.learning != profile.fluent:
                self._add_language(
                    profile.id, conversation.learning, conversation.level or "A1"
                )

    def profiles(self) -> list[Profile]:
        rows = self._db.execute(
            "SELECT p.id, p.name, p.fluent, p.learning, COALESCE(l.level, '')"
            " FROM profiles p LEFT JOIN profile_languages l"
            " ON l.profile_id = p.id AND l.learning = p.learning ORDER BY p.id"
        )
        return [Profile(*row) for row in rows]

    def profile(self, profile_id: int) -> Profile | None:
        """The profile as it is now. None if it was deleted."""
        return next((p for p in self.profiles() if p.id == profile_id), None)

    def name_taken(self, name: str, own: Profile | None = None) -> bool:
        """Whether a profile other than the user's own has this name."""
        return any(
            _name_key(profile.name) == _name_key(name)
            for profile in self.profiles()
            if own is None or profile.id != own.id
        )

    def create_profile(self, name: str, fluent: str) -> Profile:
        """Also takes over the conversations from before profiles existed, if any.

        Not those in its native language, which it cannot learn.
        """
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO profiles (name, fluent) VALUES (?, ?)", (name, fluent)
            )
            profile = Profile(cursor.lastrowid, name, fluent)
            self._db.execute(
                "UPDATE conversations SET profile_id = ?"
                " WHERE profile_id IS NULL AND learning != ?",
                (profile.id, fluent),
            )
            self._learn_from_history(profile)
            self._add_languages_from_history(profile)
        return profile

    def rename_profile(self, profile: Profile, name: str) -> Profile:
        with self._db:
            self._db.execute(
                "UPDATE profiles SET name = ? WHERE id = ?", (name, profile.id)
            )
        return replace(profile, name=name)

    def levels(self, profile: Profile) -> dict[str, str]:
        """The languages the profile learns, in the order they were added."""
        return dict(
            self._db.execute(
                "SELECT learning, level FROM profile_languages"
                " WHERE profile_id = ? ORDER BY id",
                (profile.id,),
            )
        )

    def set_level(self, profile: Profile, learning: str, level: str) -> Profile:
        """Add a language, or change its level. Existing conversations keep theirs."""
        with self._db:
            self._add_language(profile.id, learning, level)
            self._db.execute(
                "UPDATE profile_languages SET level = ?"
                " WHERE profile_id = ? AND learning = ?",
                (level, profile.id, learning),
            )
        return self.profile(profile.id)

    def switch_language(self, profile: Profile, learning: str) -> Profile:
        """Go on with one of the languages the profile learns."""
        with self._db:
            self._db.execute(
                "UPDATE profiles SET learning = ? WHERE id = ?", (learning, profile.id)
            )
        return self.profile(profile.id)

    def delete_profile(self, profile: Profile) -> None:
        """Delete a profile with all its languages, conversations and words."""
        with self._db:
            for table in ("messages", "words"):
                self._db.execute(
                    f"DELETE FROM {table} WHERE conversation_id IN"
                    " (SELECT id FROM conversations WHERE profile_id = ?)",
                    (profile.id,),
                )
            for table in ("conversations", "vocabulary", "profile_languages"):
                self._db.execute(
                    f"DELETE FROM {table} WHERE profile_id = ?", (profile.id,)
                )
            self._db.execute("DELETE FROM profiles WHERE id = ?", (profile.id,))
            # SQLite may give the id to the next profile, so do not leave it here.
            self._db.execute(
                "DELETE FROM settings WHERE key = 'profile' AND value = ?",
                (str(profile.id),),
            )

    def last_profile(self) -> Profile | None:
        """The profile that was chosen last, unless it was deleted."""
        last = self.get_setting("profile")
        return next((p for p in self.profiles() if str(p.id) == last), None)

    def set_last_profile(self, profile: Profile) -> None:
        self.set_setting("profile", str(profile.id))

    def create_conversation(
        self,
        learning: str,
        fluent: str,
        topic: str,
        level: str = "",
        article: str = "",
        profile_id: int | None = None,
    ) -> Conversation:
        created_at = _now()
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO conversations"
                " (learning, fluent, topic, created_at, level, article, profile_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (learning, fluent, topic, created_at, level, article, profile_id),
            )
        return Conversation(
            cursor.lastrowid, learning, fluent, topic, created_at, level, article
        )

    def conversation(self, conversation_id: int) -> tuple[Conversation, int | None] | None:
        """The conversation and the id of its profile. None if there is none."""
        row = self._db.execute(
            "SELECT id, learning, fluent, topic, created_at, level, article, title,"
            " profile_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        return (Conversation(*row[:8]), row[8]) if row else None

    def save_title(self, conversation: Conversation, title: str) -> None:
        with self._db:
            self._db.execute(
                "UPDATE conversations SET title = ? WHERE id = ?",
                (title, conversation.id),
            )

    def add_message(self, conversation: Conversation, message: Message) -> None:
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO messages"
                " (conversation_id, role, text, note, language, corrected, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    conversation.id,
                    message.role,
                    message.text,
                    message.note,
                    message.language,
                    message.corrected,
                    _now(),
                ),
            )
        message.id = cursor.lastrowid

    def save_gloss(self, message: Message) -> None:
        with self._db:
            self._db.execute(
                "UPDATE messages SET gloss = ? WHERE id = ?",
                (message.gloss.to_json(), message.id),
            )

    def add_words(self, conversation: Conversation, words: list[Word]) -> None:
        """Words already on the conversation's list keep their first entry.

        The profile, if there is one, learns the words too: see learn_words().
        """
        with self._db:
            self._db.executemany(
                "INSERT OR IGNORE INTO words"
                " (conversation_id, term, translation, reason) VALUES (?, ?, ?, ?)",
                [(conversation.id, w.term, w.translation, w.reason) for w in words],
            )
            self._learn_in(conversation, words)

    def learn_words(self, conversation: Conversation, words: list[Word]) -> None:
        """Add words to the profile's vocabulary only, not to the list to revise.

        Not if they are translated into another language than the profile's: it may
        have taken over such conversations from before profiles existed.
        """
        with self._db:
            self._learn_in(conversation, words)

    def forget_word(self, word: LearnedWord) -> None:
        with self._db:
            self._db.execute("DELETE FROM vocabulary WHERE id = ?", (word.id,))

    def remove_words(self, conversation: Conversation, words: list[Word]) -> None:
        """Take words off a conversation's list.

        The profile forgets them too, with their results, unless another of its
        conversations still lists them.
        """
        learning = conversation.learning
        with self._db:
            self._db.executemany(
                "DELETE FROM words WHERE conversation_id = ? AND term = ?",
                [(conversation.id, word.term) for word in words],
            )
            listed = [
                row[0]
                for row in self._db.execute(
                    "SELECT w.term FROM words w"
                    " JOIN conversations c ON c.id = w.conversation_id"
                    " WHERE c.learning = ? AND c.profile_id ="
                    " (SELECT profile_id FROM conversations WHERE id = ?)",
                    (learning, conversation.id),
                )
            ]
            for known in self.vocabulary(conversation):
                if any(
                    is_same_word(known.term, word.term, learning) for word in words
                ) and not any(is_same_word(known.term, term, learning) for term in listed):
                    self._db.execute("DELETE FROM vocabulary WHERE id = ?", (known.id,))

    def _owner(self, conversation: Conversation) -> int | None:
        row = self._db.execute(
            "SELECT profile_id FROM conversations WHERE id = ?", (conversation.id,)
        ).fetchone()
        return row[0] if row else None

    def _learn_in(self, conversation: Conversation, words: list[Word]) -> None:
        """Only for a profile with the same fluent language. Needs a transaction."""
        profile_id = self._owner(conversation)
        for profile in self.profiles():
            if (profile.id, profile.fluent) == (profile_id, conversation.fluent):
                self._learn(profile.id, conversation.learning, words)

    def _learn(self, profile_id: int, learning: str, words: list[Word]) -> None:
        """Add the words that are new to a profile. Needs a transaction."""
        known = [word.term for word in self.learned_words(profile_id, learning)]
        for word in words:
            if any(is_same_word(word.term, term, learning) for term in known):
                continue
            known.append(word.term)
            self._db.execute(
                "INSERT INTO vocabulary"
                " (profile_id, learning, term, translation, failed, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    profile_id,
                    learning,
                    word.term,
                    word.translation,
                    int(word.reason == "corrected"),  # The mistake that brought it here
                    _now(),
                ),
            )

    def _learn_from_history(self, profile: Profile) -> None:
        """Words saved before the profile or the vocabulary. Needs a transaction."""
        rows = self._db.execute(
            "SELECT c.learning, w.term, w.translation, w.reason"
            " FROM words w JOIN conversations c ON c.id = w.conversation_id"
            " WHERE c.profile_id = ? AND c.fluent = ? ORDER BY w.id",
            (profile.id, profile.fluent),
        ).fetchall()
        for learning, *word in rows:
            self._learn(profile.id, learning, [Word(*word)])

    def learned_words(self, profile_id: int, learning: str) -> list[LearnedWord]:
        """A profile's vocabulary in one language, oldest first."""
        rows = self._db.execute(
            "SELECT id, term, translation, category, correct, failed FROM vocabulary"
            " WHERE profile_id = ? AND learning = ? ORDER BY id",
            (profile_id, learning),
        )
        return [LearnedWord(*row) for row in rows]

    def vocabulary(self, conversation: Conversation) -> list[LearnedWord]:
        """What the learner in this conversation has learned in its language."""
        profile_id = self._owner(conversation)
        if profile_id is None:
            return []
        return self.learned_words(profile_id, conversation.learning)

    def set_category(self, word: LearnedWord, category: str) -> None:
        with self._db:
            self._db.execute(
                "UPDATE vocabulary SET category = ? WHERE id = ?", (category, word.id)
            )

    def record_exercise(self, word: LearnedWord, success: bool) -> None:
        column = "correct" if success else "failed"
        with self._db:
            self._db.execute(
                f"UPDATE vocabulary SET {column} = {column} + 1 WHERE id = ?", (word.id,)
            )

    def overrule_exercise(self, word_id: int) -> None:
        """Count a failed exercise as correct after all."""
        with self._db:
            self._db.execute(
                "UPDATE vocabulary SET failed = failed - 1, correct = correct + 1"
                " WHERE id = ? AND failed > 0",
                (word_id,),
            )

    def count_student_turns(self, profile_id: int, learning: str) -> int:
        return self._db.execute(
            "SELECT COUNT(*) FROM messages m"
            " JOIN conversations c ON c.id = m.conversation_id"
            " WHERE c.profile_id = ? AND c.learning = ? AND m.role = 'student'",
            (profile_id, learning),
        ).fetchone()[0]

    def words(self, conversation: Conversation) -> list[Word]:
        rows = self._db.execute(
            "SELECT term, translation, reason FROM words"
            " WHERE conversation_id = ? ORDER BY id",
            (conversation.id,),
        )
        return [Word(*row) for row in rows]

    def conversations(
        self, profile_id: int | None = None, learning: str | None = None
    ) -> list[tuple[Conversation, int]]:
        """A profile's conversations that have messages, most recently used first.

        Without a profile, those that belong to none. Without a language, all.
        """
        rows = self._db.execute(
            "SELECT c.id, c.learning, c.fluent, c.topic, c.created_at,"
            " c.level, c.article, c.title, COUNT(*)"
            " FROM conversations c JOIN messages m ON m.conversation_id = c.id"
            " WHERE c.profile_id IS ? AND c.learning = COALESCE(?, c.learning)"
            " GROUP BY c.id ORDER BY MAX(m.id) DESC",
            (profile_id, learning),
        )
        return [(Conversation(*row[:8]), row[8]) for row in rows]

    def messages(self, conversation: Conversation) -> list[Message]:
        rows = self._db.execute(
            "SELECT role, text, note, language, corrected, gloss, id FROM messages"
            " WHERE conversation_id = ? ORDER BY id",
            (conversation.id,),
        )
        return [
            Message(*row[:5], gloss=Gloss.from_json(row[5]) if row[5] else None, id=row[6])
            for row in rows
        ]

    def get_setting(self, key: str) -> str | None:
        row = self._db.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row[0] if row else None

    def set_setting(self, key: str, value: str) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value)
            )
