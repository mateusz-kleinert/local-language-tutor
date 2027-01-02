"""Conversations: the turns, and the work on them that happens in the background."""

import logging
import threading
from collections import deque
from dataclasses import dataclass

from . import services
from .categories import BATCH
from .languages import LANGUAGES
from .store import Conversation, Message, Store
from .titles import can_have_title
from .vocabulary import Word, is_same_word, was_used_well

RECENT_TURNS = 3  # Tutor turns whose words are in the side panel

log = logging.getLogger(__name__)


class Busy(Exception):
    """The conversation cannot take this turn now."""


class Gone(Exception):
    """The conversation does not exist."""


@dataclass(eq=False)
class _Job:
    owner: int  # The id of a conversation
    key: tuple
    function: object
    finish: object  # Called with the result of function, with the store locked
    cancelled: bool = False


class Background:
    """Runs one job at a time, in order, beside the requests of the browser."""

    def __init__(self, store: Store):
        self._store = store
        self._waiting: deque[_Job] = deque()
        self._running: _Job | None = None
        self._problems: dict[int, str] = {}
        self._changed = threading.Condition()
        threading.Thread(target=self._work, daemon=True).start()

    def _jobs(self) -> list[_Job]:
        """Needs the condition."""
        return [*([self._running] if self._running else []), *self._waiting]

    def submit(self, owner: int, key: tuple, function, finish) -> None:
        """Does nothing if a job with this key is not done yet."""
        with self._changed:
            if any(job.key == key for job in self._jobs()):
                return
            self._waiting.append(_Job(owner, key, function, finish))
            self._changed.notify_all()

    def pending(self, owner: int | None = None) -> bool:
        with self._changed:
            return any(owner is None or job.owner == owner for job in self._jobs())

    def take_problem(self, owner: int) -> str:
        """What went wrong since the last call, if anything."""
        with self._changed:
            return self._problems.pop(owner, "")

    def cancel(self, owners: set[int]) -> None:
        """For deleted conversations, whose ids may be used again."""
        with self._changed:
            for job in self._jobs():
                job.cancelled = job.cancelled or job.owner in owners
            self._waiting = deque(j for j in self._waiting if not j.cancelled)
            for owner in owners:
                self._problems.pop(owner, None)

    def _work(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._waiting)
                job = self._running = self._waiting.popleft()
            try:
                result = job.function()
                with self._store.lock:
                    if not job.cancelled:
                        job.finish(result)
            except services.UnusableAnswer as error:
                self._report(job, error)
            except services.ServiceError as error:
                self._report(job, error)
                self._drop_after(job)
            except Exception:
                log.exception("A background job failed")
            finally:
                with self._changed:
                    self._running = None

    def _drop_after(self, failed: _Job) -> None:
        """Drop the jobs that would only fail in the same way and are asked for again.

        Nothing asks for the words to revise again, so those are still tried.
        """
        with self._changed:
            self._waiting = deque(
                job
                for job in self._waiting
                if job.key[0] == "issues"
                or (
                    job.owner != failed.owner
                    and not job.key[0] == failed.key[0] == "title"
                )
            )

    def _report(self, job: _Job, error: Exception) -> None:
        with self._changed:
            if not job.cancelled:
                self._problems[job.owner] = (
                    f"Words, translation, category or title missing: {error}"
                )


class Tutoring:
    def __init__(self, store: Store):
        self.store = store
        self.background = Background(store)
        self._turns: set[int] = set()  # Conversations with a turn in progress
        self._left: set[int] = set()  # Left during a turn, to be named after it
        self._turns_lock = threading.Lock()
        self._unnamed: set[int] = set()  # The learner spoke since the last title

    def load(self, conversation_id: int) -> tuple[Conversation, int | None]:
        found = self.store.conversation(conversation_id)
        if found is None:
            raise Gone
        return found

    def _begin_turn(self, conversation_id: int) -> None:
        with self._turns_lock:
            if conversation_id in self._turns:
                raise Busy("The last step of this conversation is still running.")
            self._turns.add(conversation_id)
            self._left.discard(conversation_id)  # It goes on

    def _end_turn(self, conversation_id: int) -> None:
        with self._turns_lock:
            try:
                if conversation_id in self._left:
                    self._left.discard(conversation_id)
                    # Before the turn ends, so that something is pending all along
                    self._name_if_spoken(conversation_id)
            except Gone:
                pass
            finally:
                self._turns.discard(conversation_id)

    def in_turn(self, conversation_id: int) -> bool:
        with self._turns_lock:
            return conversation_id in self._turns

    def reply(self, conversation_id: int) -> Message:
        """The tutor's next turn, which opens the conversation if it is new."""
        self._begin_turn(conversation_id)
        try:
            conversation, _ = self.load(conversation_id)
            history = self.store.messages(conversation)
            if history and history[-1].role == "tutor":
                raise Busy("It is your turn.")
            learning = LANGUAGES[conversation.learning]
            fluent = LANGUAGES[conversation.fluent]
            answer = services.ask_tutor(learning, fluent, conversation, history)
            said = history[-1] if history else None
            with self.store.lock:
                self.load(conversation_id)  # It may have been deleted meanwhile
                self.store.add_message(conversation, answer)
                if said:
                    self.record_exercises(conversation, said, answer)
            if said and answer.note:
                self._request_issues(conversation, said, answer)
            self._request_gloss(conversation, answer)
            return answer
        finally:
            self._end_turn(conversation_id)

    def hear(self, conversation_id: int, recording: bytes) -> Message | None:
        """The learner's turn, from a recording. None if nothing was said."""
        self._begin_turn(conversation_id)
        try:
            conversation, _ = self.load(conversation_id)
            history = self.store.messages(conversation)
            if not history or history[-1].role != "tutor":
                raise Busy("It is the tutor's turn.")
            message = services.transcribe(
                recording,
                LANGUAGES[conversation.learning],
                LANGUAGES[conversation.fluent],
            )
            if not message.text:
                return None
            with self.store.lock:
                self.load(conversation_id)
                self.store.add_message(conversation, message)
                self._unnamed.add(conversation_id)
            return message
        finally:
            self._end_turn(conversation_id)

    def record_exercises(
        self, conversation: Conversation, said: Message, answer: Message
    ) -> None:
        """Count which learned words the learner has just used well or badly."""
        if said.language != conversation.learning:
            return
        if answer.asked or (answer.note and not answer.corrected):
            return  # A question about a word is not a use of it
        for word in self.store.vocabulary(conversation):
            success = was_used_well(
                word.term, said.text, answer.corrected, conversation.learning
            )
            if success is not None:
                self.store.record_exercise(word, success)

    def save_words(self, conversation: Conversation, words: list[Word]) -> None:
        """Put words on the list to revise, unless they are there."""
        with self.store.lock:
            known = self.store.words(conversation)
            new = []
            for word in words:
                if not any(
                    is_same_word(word.term, other.term, conversation.learning)
                    for other in known + new
                ):
                    new.append(word)
            if new:
                self.store.add_words(conversation, new)
        if new:
            self._request_categories(conversation)

    def _request_issues(
        self, conversation: Conversation, said: Message, answer: Message
    ) -> None:
        """Find what to revise after a correction or an explanation."""
        self.background.submit(
            conversation.id,
            ("issues", answer.id),
            lambda: services.find_issues(
                said.text,
                answer.corrected,
                answer.note,
                LANGUAGES[conversation.learning],
                LANGUAGES[conversation.fluent],
                answer.asked,
            ),
            lambda words: self.save_words(conversation, words),
        )

    def _request_gloss(self, conversation: Conversation, message: Message) -> None:
        """Translate a message of the tutor, and learn its words."""

        def finish(gloss):
            message.gloss = gloss
            self.store.save_gloss(message)
            self.store.learn_words(conversation, gloss.words)
            self._request_categories(conversation)

        self.background.submit(
            conversation.id,
            ("gloss", message.id),
            lambda: services.gloss(
                message.text,
                LANGUAGES[conversation.learning],
                LANGUAGES[conversation.fluent],
            ),
            finish,
        )

    def request_missing_glosses(self, conversation_id: int, all_turns: bool) -> None:
        """For older messages, when translations or the word list are shown."""
        conversation, _ = self.load(conversation_id)
        tutor = [m for m in self.store.messages(conversation) if m.role == "tutor"]
        for message in tutor[::-1][: None if all_turns else RECENT_TURNS]:
            if message.gloss is None:
                self._request_gloss(conversation, message)

    def _request_categories(self, conversation: Conversation) -> None:
        """Sort the newest words. The profile page sorts any that are left."""
        words = [w for w in self.store.vocabulary(conversation) if not w.category]
        words = words[-BATCH:]
        if not words:
            return

        def finish(categories):
            for word, category in zip(words, categories):
                self.store.set_category(word, category)

        self.background.submit(
            conversation.id,
            ("categories", *(w.id for w in words)),
            lambda: services.categorise(
                words,
                LANGUAGES[conversation.learning],
                LANGUAGES[conversation.fluent],
            ),
            finish,
        )

    def request_title(self, conversation: Conversation) -> None:
        history = self.store.messages(conversation)
        if not can_have_title(history):
            return
        self.background.submit(
            conversation.id,
            ("title", conversation.id),
            lambda: services.make_title(
                conversation,
                history,
                LANGUAGES[conversation.learning],
                LANGUAGES[conversation.fluent],
            ),
            lambda title: self.store.save_title(conversation, title),
        )

    def leave(self, conversation_id: int) -> None:
        """Name the conversation, after the turn in progress if there is one."""
        with self._turns_lock:
            if conversation_id in self._turns:
                self._left.add(conversation_id)
            else:
                self._name_if_spoken(conversation_id)

    def _name_if_spoken(self, conversation_id: int) -> None:
        """Name the conversation, again if it went on since the last time."""
        conversation, _ = self.load(conversation_id)
        history = self.store.messages(conversation)
        # If the tutor has not answered, the LLM is in trouble. The history names it later.
        if conversation_id in self._unnamed and history[-1].role == "tutor":
            self._unnamed.discard(conversation_id)
            self.request_title(conversation)

    def forget(self, conversation_ids: set[int]) -> None:
        self.background.cancel(conversation_ids)
        self._unnamed -= conversation_ids
        self._left -= conversation_ids
