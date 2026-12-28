"""Conversation history in SQLite."""

import sqlite3
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from .vocabulary import Gloss, LearnedWord, Word, is_same_word

PROFILES = """
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    learning TEXT NOT NULL,
    fluent TEXT NOT NULL,
    level TEXT NOT NULL,
    UNIQUE (name, learning, fluent)
);
"""
SCHEMA = PROFILES + """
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
    id: int
    name: str
    learning: str
    fluent: str
    level: str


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


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.executescript(SCHEMA)
        self._add_missing_columns()
        self._allow_shared_names()
        self._add_vocabulary()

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

    def _allow_shared_names(self) -> None:
        """Rebuild the profiles of an earlier version, where names were unique."""
        (sql,) = self._db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'profiles'"
        ).fetchone()
        if "name TEXT NOT NULL UNIQUE" not in sql:
            return
        columns = "id, name, learning, fluent, level"
        with self._db:
            self._db.execute("BEGIN")  # Python does not start one for these statements
            self._db.execute(
                PROFILES.replace("IF NOT EXISTS profiles", "new_profiles")
            )
            self._db.execute(
                f"INSERT INTO new_profiles ({columns}) SELECT {columns} FROM profiles"
            )
            self._db.execute("DROP TABLE profiles")
            self._db.execute("ALTER TABLE new_profiles RENAME TO profiles")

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
            for profile in self.profiles():
                self._learn_from_history(profile)

    def profiles(self) -> list[Profile]:
        rows = self._db.execute(
            "SELECT id, name, learning, fluent, level FROM profiles ORDER BY id"
        )
        return [Profile(*row) for row in rows]

    def profile_exists(
        self, name: str, learning: str, fluent: str, own: Profile | None = None
    ) -> bool:
        """Whether a profile other than the user's own has this name and languages."""
        return any(
            _name_key(profile.name) == _name_key(name)
            and (profile.learning, profile.fluent) == (learning, fluent)
            for profile in self.profiles()
            if own is None or profile.id != own.id
        )

    def create_profile(
        self, name: str, learning: str, fluent: str, level: str
    ) -> Profile:
        """Also takes over the conversations from before profiles existed, if any."""
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO profiles (name, learning, fluent, level) VALUES (?, ?, ?, ?)",
                (name, learning, fluent, level),
            )
            self._db.execute(
                "UPDATE conversations SET profile_id = ? WHERE profile_id IS NULL",
                (cursor.lastrowid,),
            )
            profile = Profile(cursor.lastrowid, name, learning, fluent, level)
            self._learn_from_history(profile)
        return profile

    def update_profile(self, profile: Profile, **changes: str) -> Profile:
        """Conversations that already exist keep their languages and level."""
        profile = replace(profile, **changes)
        with self._db:
            self._db.execute(
                "UPDATE profiles SET name = ?, learning = ?, fluent = ?, level = ?"
                " WHERE id = ?",
                (profile.name, profile.learning, profile.fluent, profile.level, profile.id),
            )
        return profile

    def can_change_fluent(self, profile: Profile) -> bool:
        """Not once there are words, whose translations are in that language.

        Nor with conversations: they keep their languages and bring more words.
        """
        has_words = self._db.execute(
            "SELECT 1 FROM vocabulary WHERE profile_id = ?", (profile.id,)
        ).fetchone()
        return not has_words and not self.conversations(profile.id)

    def delete_profile(self, profile: Profile) -> None:
        """Delete a profile with all its conversations and words."""
        with self._db:
            for table in ("messages", "words"):
                self._db.execute(
                    f"DELETE FROM {table} WHERE conversation_id IN"
                    " (SELECT id FROM conversations WHERE profile_id = ?)",
                    (profile.id,),
                )
            self._db.execute(
                "DELETE FROM conversations WHERE profile_id = ?", (profile.id,)
            )
            self._db.execute(
                "DELETE FROM vocabulary WHERE profile_id = ?", (profile.id,)
            )
            self._db.execute("DELETE FROM profiles WHERE id = ?", (profile.id,))
            # SQLite may give the id to the next profile, so do not leave it here.
            self._db.execute(
                "DELETE FROM settings WHERE key = 'profile' AND value = ?",
                (str(profile.id),),
            )

    def active_profile(self) -> Profile | None:
        """The profile that was chosen last, unless it was deleted."""
        active = self.get_setting("profile")
        return next((p for p in self.profiles() if str(p.id) == active), None)

    def set_active_profile(self, profile: Profile) -> None:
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

    def count_student_turns(self, profile_id: int) -> int:
        return self._db.execute(
            "SELECT COUNT(*) FROM messages m"
            " JOIN conversations c ON c.id = m.conversation_id"
            " WHERE c.profile_id = ? AND m.role = 'student'",
            (profile_id,),
        ).fetchone()[0]

    def words(self, conversation: Conversation) -> list[Word]:
        rows = self._db.execute(
            "SELECT term, translation, reason FROM words"
            " WHERE conversation_id = ? ORDER BY id",
            (conversation.id,),
        )
        return [Word(*row) for row in rows]

    def conversations(
        self, profile_id: int | None = None
    ) -> list[tuple[Conversation, int]]:
        """A profile's conversations that have messages, most recently used first.

        Without a profile, those that belong to none.
        """
        rows = self._db.execute(
            "SELECT c.id, c.learning, c.fluent, c.topic, c.created_at,"
            " c.level, c.article, c.title, COUNT(*)"
            " FROM conversations c JOIN messages m ON m.conversation_id = c.id"
            " WHERE c.profile_id IS ? GROUP BY c.id ORDER BY MAX(m.id) DESC",
            (profile_id,),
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
