"""The exercises: choosing one, and doing a round of it."""

from . import services, ui
from .exercises import choose_words, compare, variants
from .languages import LANGUAGES
from .progress import choose_group
from .session import PROBLEMS, View
from .store import Profile, Store
from .vocabulary import LearnedWord

TYPE, SPEAK, GAP = "type", "speak", "gap"


def exercises(store: Store, profile: Profile) -> None:
    """The menus. Going back leads to the menu before."""
    learning, fluent = LANGUAGES[profile.learning], LANGUAGES[profile.fluent]
    kinds = [
        (TYPE, "Translate by typing"),
        (SPEAK, "Translate by speaking"),
        (GAP, "Fill the gap in a sentence, by typing or speaking"),
    ]
    selected = 0
    while True:
        if not store.learned_words(profile.id, profile.learning):
            ui.menu(
                "No words to practise yet. They come from your conversations.", ["Back"]
            )
            return
        selected = ui.menu("Exercises", [name for _, name in kinds], selected)
        if selected is None:
            return
        kind, title = kinds[selected]
        into_learning = True
        if kind != GAP:
            direction = ui.menu(
                title,
                [f"{fluent.name} → {learning.name}", f"{learning.name} → {fluent.name}"],
            )
            if direction is None:
                continue
            into_learning = direction == 0
        group = choose_group(store, profile, "Which words?")
        if group is None:
            continue
        name, words = group
        Practice(
            store, profile, f"{title} · {name}", kind, into_learning, choose_words(words)
        ).run()


class Practice(View):
    """One round of exercises."""

    def __init__(
        self,
        store: Store,
        profile: Profile,
        title: str,
        kind: str,
        into_learning: bool,
        words: list[LearnedWord],
    ):
        super().__init__(title, LANGUAGES[profile.learning], LANGUAGES[profile.fluent])
        self.store = store
        self.level = profile.level
        self.kind = kind
        self.words = words
        self.source, self.target = self.fluent, self.learning
        if not into_learning:
            self.source, self.target = self.learning, self.fluent
        self.done = self.correct = 0

    def run(self) -> None:
        with self.display:
            self.get_ready()
            for number, word in enumerate(self.words, 1):
                try:
                    going_on = self.exercise(word, f"{number} of {len(self.words)}")
                except services.UnusableAnswer:
                    self.display.say(f'"{word.term}" is skipped: the model had no answer.')
                    going_on = True
                except PROBLEMS as error:
                    self.display.say(str(error), "error")
                    going_on = self.choose("SPACE go on · q stop", (" ", "q")) == " "
                if not going_on:
                    break
            if self.done:
                self.display.say(
                    f"\nResult: {self.correct} of {self.done} correct", "menu.title"
                )
                self.choose("Enter close", ("enter", "q", "esc", " "))

    def exercise(self, word: LearnedWord, position: str) -> bool:
        """Ask for one word and count the result. False if the user wants to stop."""
        if self.kind == GAP:
            gap = self.wait(
                lambda: services.make_gap(word, self.learning, self.fluent, self.level),
                "Writing a sentence…",
            )
            task = f"Fill the gap: {gap.question} ({gap.translation})"
            lines = [
                (gap.question, "dictionary.term"),
                (gap.translation, "translation"),
            ]
            expected, solution = gap.answer, gap.sentence
            # Not the word's other translations: they may not fit this sentence.
            accepted = [gap.answer, gap.sentence]
            spoken = gap.sentence
        else:
            into_learning = self.target is self.learning
            question, expected = word.translation, word.term
            if not into_learning:
                question, expected = expected, question
            task = f"Translate from {self.source.name} to {self.target.name}: {question}"
            lines = [
                (question, "dictionary.term"),
                (f"{self.source.name} → {self.target.name}", "hint"),
            ]
            solution, accepted, spoken = expected, variants(expected), word.term
        self.display.add(lambda width: ui.card(position, lines, "dictionary", width))

        given = self.get_answer()
        if given is None:
            return False
        success, why = self.check(task, expected, accepted, given)
        self.show_result(success, given, solution, why)
        try:
            self.speak([(spoken, self.learning.voice)])
        except PROBLEMS as error:
            self.display.say(str(error), "error")

        keys, status = ("enter", " ", "q"), "Enter next · q stop"
        if given and not success:
            # Speech recognition and the model both make mistakes.
            keys, status = (*keys, "c"), "Enter next · c count as correct · q stop"
        key = self.choose(status, keys)
        if key == "c":
            success = True
            self.display.say("Counted as correct.")
        self.store.record_exercise(word, success)
        self.done += 1
        self.correct += success
        return key != "q"

    def get_answer(self) -> str | None:
        """Empty if the user does not know. None if they want to stop."""
        if self.kind == TYPE:
            return self.type_answer()
        typing = "t type · " if self.kind == GAP else ""
        keys = (" ", "enter", "q", "t") if typing else (" ", "enter", "q")
        while True:
            key = self.choose(f"SPACE speak · {typing}Enter don't know · q stop", keys)
            if key == "q":
                return None
            if key == "enter":
                return ""
            if key == "t":
                return self.type_answer()
            heard = self.hear(self.target).text
            if heard:
                return heard
            self.display.say("No speech heard. Please try again.")

    def type_answer(self) -> str | None:
        text = self.display.ask(f"{self.target.name} (Enter: don't know, q: stop)")
        return None if text.lower() == "q" else text

    def check(
        self, task: str, expected: str, accepted: list[str], given: str
    ) -> tuple[bool, str]:
        """Whether the answer is right, and what to say about it."""
        if not given:
            return False, ""
        match = compare(given, accepted, self.target)
        if match == "same":
            return True, ""
        if match == "accents":
            return True, "Mind the accents."
        return self.wait(
            lambda: services.check_answer(
                task, expected, given, self.learning, self.fluent, self.target
            ),
            "Checking…",
        )

    def show_result(self, success: bool, given: str, solution: str, why: str) -> None:
        style = "tutor" if success else "error"
        lines = [(f"You: {given}", "student")] if given else []
        lines.append((solution, style))
        if why:
            lines.append((why, "note"))
        title = "Correct" if success else "Not correct" if given else "Answer"
        self.display.add(lambda width: ui.card(title, lines, style, width))
