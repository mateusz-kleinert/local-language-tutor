"""The full-screen views: a conversation, the dictionary and what views share."""

import threading
import time
from collections import deque

from . import audio, services, ui
from .categories import BATCH
from .languages import LANGUAGES, Language
from .store import Conversation, Message, Store
from .titles import can_have_title
from .vocabulary import Word, is_same_word, was_used_well

PROBLEMS = (services.ServiceError, audio.AudioError)
RECENT_TURNS = 3  # Tutor turns whose words are in the side panel
LEAVING_LIMIT = 120  # Seconds to wait for the LLM at the end of a conversation


class Worker(threading.Thread):
    """Runs a function in the background and keeps its result or its error."""

    def __init__(self, function):
        super().__init__(daemon=True)
        self._function = function
        self._result = None
        self._error = None
        self.start()

    def run(self):
        try:
            self._result = self._function()
        except Exception as error:
            self._error = error

    def result(self):
        self.join()
        if self._error:
            raise self._error
        return self._result


class TitleMaker:
    """Names the conversations that have no title yet, in the background."""

    def __init__(self, store: Store, conversations: list[Conversation]):
        self._store = store
        self._waiting = deque(c for c in conversations if not c.title)
        self._current = None
        self._worker = None

    def poll(self) -> bool:
        """Call regularly. True if a title was just saved."""
        saved = False
        if self._worker and not self._worker.is_alive():
            worker, self._worker = self._worker, None
            try:
                self._store.save_title(self._current, worker.result())
                saved = True
            except services.UnusableAnswer:
                pass  # The other conversations may be easier to name
            except services.ServiceError:
                self._waiting.clear()  # Try again when the history is next opened
        while not self._worker and self._waiting:
            self._current = conversation = self._waiting.popleft()
            messages = self._store.messages(conversation)
            if can_have_title(messages):
                self._worker = Worker(
                    lambda: services.make_title(
                        conversation,
                        messages,
                        LANGUAGES[conversation.learning],
                        LANGUAGES[conversation.fluent],
                    )
                )
        return saved


class View:
    """What the conversation, the dictionary and the exercises have in common."""

    def __init__(self, title: str, learning: Language, fluent: Language):
        self.display = ui.Display(title)
        self.learning = learning
        self.fluent = fluent

    def tick(self) -> None:
        """Called several times a second while waiting."""
        self.display.redraw_if_resized()

    def key(self, timeout: float = 0.1) -> str | None:
        """The next key that is not dealt with here."""
        key = ui.read_key(timeout)
        self.tick()
        return None if ui.scroll_key(self.display, key) else key

    def choose(self, status: str, keys: tuple[str, ...]) -> str:
        """Wait for one of the keys."""
        self.display.status(status)
        while (key := self.key()) not in keys:
            pass
        return key

    def wait(self, function, status: str, stop: threading.Event | None = None):
        """Run a function while the screen stays alive. Returns its result.

        With stop, SPACE sets it to end the function early.
        """
        ui.discard_keys()
        worker = Worker(function)
        frame = 0
        try:
            while worker.is_alive():
                self.display.status(status, None if stop else frame)
                frame += 1
                if self.key() == " " and stop:
                    break
        finally:
            if stop:
                stop.set()
        return worker.result()

    def get_ready(self) -> None:
        def prepare():
            services.check_ready()
            services.warm_up()

        self.wait(prepare, "Getting the tutor ready…")

    def speak(self, segments: list[tuple[str, str]]) -> None:
        """Say (text, voice) pairs in order."""
        stop = threading.Event()

        def play_all():
            for text, voice in segments:
                # On its own thread, as it cannot be interrupted and may take minutes
                # if it downloads the voice. After a skip nobody waits for it.
                speech = Worker(lambda: services.synthesise(text, voice))
                while speech.is_alive():
                    if stop.is_set():
                        return
                    speech.join(0.05)
                audio.play(speech.result(), stop)

        self.wait(play_all, "Speaking… SPACE skip", stop)

    def hear(self, *languages: Language) -> Message:
        """Record until SPACE is pressed. The text is empty if nothing was said."""
        stop = threading.Event()
        recording = self.wait(
            lambda: audio.record(stop), "● Recording… SPACE stop", stop
        )
        return self.wait(
            lambda: services.transcribe(recording, *languages), "Transcribing…"
        )

    def look_up(self, context: str = "") -> bool:
        """Ask for a word, show its entry and say it. False if nothing was typed."""
        text = self.display.ask(
            f"Word or phrase in {self.learning.name} or {self.fluent.name}"
            " (Enter to go back)"
        )
        if not text:
            return False
        entry = self.wait(
            lambda: services.look_up(text, self.learning, self.fluent, context),
            "Looking up…",
        )
        if entry is None:
            self.display.say(f'"{text}" was not found.')
            return True
        self.display.add(lambda width: ui.dictionary_entry(entry, width))
        self.found(Word(entry.term, entry.translation, "looked up"))
        self.speak([(entry.term, self.learning.voice)])
        return True

    def found(self, word: Word) -> None:
        """Called for each word that was looked up."""


class Dictionary(View):
    def __init__(self, learning: Language, fluent: Language):
        super().__init__(
            f"Dictionary · {learning.name} and {fluent.name}", learning, fluent
        )

    def run(self) -> None:
        with self.display:
            self.get_ready()
            going_on = True
            while going_on:
                try:
                    going_on = self.look_up()
                except PROBLEMS as error:
                    self.display.say(str(error), "error")


class Session(View):
    """One conversation."""

    def __init__(self, store: Store, conversation: Conversation, title: str):
        super().__init__(
            title, LANGUAGES[conversation.learning], LANGUAGES[conversation.fluent]
        )
        self.store = store
        self.conversation = conversation
        self.messages = store.messages(conversation)
        self.words = store.words(conversation)
        self._old_messages = len(self.messages)
        self.translate = store.get_setting("translate") == "on"
        self._jobs = deque()  # (function, what to do with its result)
        self._job = None  # The running (worker, what to do with its result)
        self._tried = set()  # Messages whose translation was already requested
        self._llm_failed = False  # Then no translations are requested for a while
        if store.get_setting("panel") == "on":
            self.display.panel = self.panel
        for message in self.messages:
            self.display.content.append(self.bubble(message))

    # What is on the screen

    def bubble(self, message: Message):
        return lambda width: ui.bubble(message, width, self.translate)

    def panel(self):
        recent, seen, loading = [], set(), False
        for message in self.tutor_messages()[:RECENT_TURNS]:
            if message.gloss is None:
                loading = loading or bool(self._job or self._jobs)
                continue
            for word in message.gloss.words:
                if word.term.lower() not in seen:
                    seen.add(word.term.lower())
                    recent.append(word)
        # The newest words first, and room left for both lists.
        saved = self.words[::-1][: max(3, self.display.page // 2 - 4)]
        return ui.words_panel(recent, saved, loading)

    def tutor_messages(self) -> list[Message]:
        """The newest first."""
        return [m for m in reversed(self.messages) if m.role == "tutor"]

    def add(self, message: Message) -> None:
        self.store.add_message(self.conversation, message)
        self.messages.append(message)
        if message.role == "tutor":
            self._llm_failed = False  # It has just answered
        self.display.add(self.bubble(message))

    def key(self, timeout: float = 0.1) -> str | None:
        key = super().key(timeout)
        if key == "t":
            self.translate = not self.translate
            self.store.set_setting("translate", "on" if self.translate else "off")
        elif key == "w":
            self.display.panel = None if self.display.panel else self.panel
            self.store.set_setting("panel", "on" if self.display.panel else "off")
            if self.display.panel and ui.console.width < ui.MIN_WIDTH_FOR_PANEL:
                self.display.say("The window is too narrow for the word list.")
        else:
            return key
        self._tried.clear()
        self._llm_failed = False
        self.display.draw()
        return None

    # Work in the background: translations and words to revise

    def tick(self) -> None:
        super().tick()
        if self._job and not self._job[0].is_alive():
            worker, finish = self._job
            self._job = None
            try:
                finish(worker.result())
            except PROBLEMS as error:
                # The next message would only fail in the same way.
                self._llm_failed = not isinstance(error, services.UnusableAnswer)
                self.display.say(f"Words, translation, category or title missing: {error}", "error")
            self.display.draw()
        if not self._job and not self._jobs and not self._llm_failed:
            self.request_gloss()
        if not self._job and self._jobs:
            function, finish = self._jobs.popleft()
            self._job = Worker(function), finish

    def request_gloss(self) -> None:
        """Translate the newest message that needs it, and learn its words.

        New messages always need it, for their words. Older ones only if shown.
        """
        wanted = self.tutor_messages()
        if not self.translate:
            new = sum(m.role == "tutor" for m in self.messages[self._old_messages :])
            wanted = wanted[: max(new, RECENT_TURNS if self.display.panel else 0)]
        for message in wanted:
            if message.gloss is None and message.id not in self._tried:
                self._tried.add(message.id)

                def finish(gloss, message=message):
                    message.gloss = gloss
                    self.store.save_gloss(message)
                    self.store.learn_words(self.conversation, gloss.words)
                    self.request_categories()

                self._jobs.append(
                    (
                        lambda: services.gloss(message.text, self.learning, self.fluent),
                        finish,
                    )
                )
                return

    def request_issues(self, said: Message, answer: Message) -> None:
        """Find what to revise after a correction or an explanation."""
        self._jobs.append(
            (
                lambda: services.find_issues(
                    said.text,
                    answer.corrected,
                    answer.note,
                    self.learning,
                    self.fluent,
                    answer.asked,
                ),
                self.save_words,
            )
        )

    def save_words(self, words: list[Word]) -> None:
        new = []
        for word in words:
            if not any(
                is_same_word(word.term, known.term, self.learning.code)
                for known in self.words + new
            ):
                new.append(word)
        if new:
            self.store.add_words(self.conversation, new)
            self.words += new
            self.request_categories()
        self.display.draw()

    def request_categories(self) -> None:
        """Sort the newest words. The profile page sorts any that are left."""
        words = [w for w in self.store.vocabulary(self.conversation) if not w.category]
        words = words[-BATCH:]
        if not words:
            return

        def finish(categories):
            for word, category in zip(words, categories):
                self.store.set_category(word, category)

        self._jobs.append(
            (lambda: services.categorise(words, self.learning, self.fluent), finish)
        )

    def record_exercises(self, said: Message, answer: Message) -> None:
        """Count which learned words the learner has just used well or badly."""
        if said.language != self.learning.code:
            return
        if answer.asked or (answer.note and not answer.corrected):
            return  # A question about a word is not a use of it
        for word in self.store.vocabulary(self.conversation):
            success = was_used_well(
                word.term, said.text, answer.corrected, self.learning.code
            )
            if success is not None:
                self.store.record_exercise(word, success)

    def found(self, word: Word) -> None:
        self.save_words([word])

    def request_title(self) -> None:
        """Name the conversation, again if it went on since the last time."""
        # If the tutor has not answered, the LLM is in trouble: do not wait for it.
        # The history names the conversation later.
        if (
            can_have_title(self.messages[self._old_messages :])
            and self.messages[-1].role == "tutor"
        ):
            self._jobs.append(
                (
                    lambda: services.make_title(
                        self.conversation, self.messages, self.learning, self.fluent
                    ),
                    lambda title: self.store.save_title(self.conversation, title),
                )
            )

    def finish_work(self) -> None:
        """Name the conversation and let the search for words end before leaving.

        What is not done when the user skips it, or in time, is given up.
        """
        self.translate, self.display.panel = False, None  # Only new messages
        self.display.status(
            "Collecting your words and naming the conversation… SPACE skip"
        )
        self.request_title()
        ui.discard_keys()
        deadline = time.monotonic() + LEAVING_LIMIT
        while (self._job or self._jobs) and time.monotonic() < deadline:
            if ui.read_key(0.05) in (" ", "q", "esc"):
                return
            self.tick()

    # The conversation

    def browse(self) -> bool:
        """Read an old conversation. True if the user wants to continue it."""
        with self.display:
            while True:
                key = self.choose(
                    "Enter continue · s summary · t translate · w words · ↑↓ scroll · q back",
                    ("enter", "s", "q"),
                )
                if key != "s":
                    return key == "enter"
                if self.words:
                    break
                self.display.say("No words to revise in this conversation.")
        self.show_words()
        return self.browse()

    def show_words(self) -> None:
        """Words the user removes there are forgotten."""
        removed = ui.edit_words(f"Words to revise · {self.display.title}", self.words)
        if removed:
            self.store.remove_words(self.conversation, removed)
            self.words = [word for word in self.words if word not in removed]

    def run(self) -> None:
        """Talk until the user leaves, then show the words to revise."""
        with self.display:
            self.get_ready()
            self.talk()
            self.finish_work()
        if self.words:
            self.show_words()

    def talk(self) -> None:
        while True:
            tutor_is_next = not self.messages or self.messages[-1].role == "student"
            try:
                going_on = self.tutor_turn() if tutor_is_next else self.student_turn()
            except PROBLEMS as error:
                self.display.say(str(error), "error")
                going_on = True
                if tutor_is_next:
                    going_on = self.choose("SPACE try again · q menu", (" ", "q")) == " "
            if not going_on:
                return

    def tutor_turn(self) -> bool:
        answer = self.wait(
            lambda: services.ask_tutor(
                self.learning, self.fluent, self.conversation, self.messages
            ),
            "Thinking…",
        )
        said = self.messages[-1] if self.messages else None
        self.add(answer)
        if said:
            self.record_exercises(said, answer)
        if said and answer.note:
            self.request_issues(said, answer)
        self.say_message(answer)
        return True

    def say_message(self, message: Message) -> None:
        """Say the reply. The note is only shown: voices mispronounce mixed languages."""
        self.speak([(message.text, self.learning.voice)])

    def student_turn(self) -> bool:
        ui.discard_keys()
        key = self.choose(
            "SPACE speak · d dictionary · t translate · w words · r replay · q menu",
            (" ", "d", "r", "q"),
        )
        if key == "q":
            return False
        if key == "r":
            self.say_message(self.messages[-1])
        elif key == "d":
            self.look_up(context=self.messages[-1].text)
        else:
            self.listen()
        return True

    def listen(self) -> None:
        message = self.hear(self.learning, self.fluent)
        if message.text:
            self.add(message)
        else:
            self.display.say(
                "No speech heard. Please try again, and check your microphone."
            )
