"""The menus."""

import sys
from itertools import accumulate

from . import config, ui
from .article import ArticleError, read_article
from .languages import LANGUAGES
from .practice import exercises
from .profiles import (
    choose_profile,
    describe_languages,
    profile_page,
    switch_language,
)
from .session import PROBLEMS, Dictionary, Session, TitleMaker
from .store import Conversation, Profile, Store


def describe(conversation: Conversation) -> str:
    subject = conversation.title or conversation.topic or "General conversation"
    if conversation.article:
        subject = f"Article: {subject}"
    languages = describe_languages(conversation.learning, conversation.fluent)
    parts = [subject, languages, conversation.level]
    return " · ".join(part for part in parts if part)


def choose_subject() -> tuple[str, str] | None:
    """What to talk about, as a topic and the text of an article. Both may be empty."""
    selected, notice = 0, ""
    while True:
        selected = ui.menu(
            "What do you want to talk about?",
            [
                "General conversation, led by the tutor",
                "My own topic or situation",
                "An article from the web",
            ],
            selected,
            notice,
        )
        notice = ""
        if selected is None:
            return None
        if selected == 0:
            return "", ""
        if selected == 1:
            topic = ui.ask_centred("Type a topic or describe a situation (Enter to go back)")
            if topic:
                return topic, ""
            continue
        url = ui.ask_centred("Paste the address of the article (Enter to go back)")
        if not url:
            continue
        ui.show_centred("Reading the article…")
        try:
            article = read_article(url)
        except ArticleError as error:
            notice = str(error)
        else:
            return article.title, article.text


def new_conversation(store: Store, profile: Profile) -> None:
    subject = choose_subject()
    if subject is None:
        return
    topic, article = subject
    conversation = store.create_conversation(
        profile.learning, profile.fluent, topic, profile.level, article, profile.id
    )
    Session(store, conversation, describe(conversation)).run()


def history_options(entries: list[tuple[Conversation, int]]) -> list[str]:
    return [f"{c.created_at[:16]} · {describe(c)} · {n} turns" for c, n in entries]


def history(store: Store, profile: Profile) -> None:
    selected = 0
    while True:
        entries = store.conversations(profile.id, profile.learning)
        if not entries:
            language = LANGUAGES[profile.learning].name
            ui.menu(f"No conversations in {language} yet", ["Back"])
            return
        titles = TitleMaker(store, [c for c, _ in entries])
        selected = ui.menu(
            "Conversation history",
            history_options(entries),
            selected,
            refresh=lambda: (
                history_options(store.conversations(profile.id, profile.learning))
                if titles.poll()
                else None
            ),
        )
        if selected is None:
            return
        # With the titles made in the meantime
        entries = store.conversations(profile.id, profile.learning)
        session = Session(store, entries[selected][0], describe(entries[selected][0]))
        if session.browse():
            session.run()
            return


def dictionary(store: Store, profile: Profile) -> None:
    Dictionary(LANGUAGES[profile.learning], LANGUAGES[profile.fluent]).run()


def main() -> None:
    if not sys.stdin.isatty():
        sys.exit("The tutor needs an interactive terminal.")
    store = Store(config.DATA_DIR / "history.db")
    # Each returns the profile to go on with, or None if it is the same one.
    groups = [
        [("New conversation", new_conversation), ("Conversation history", history)],
        [("Exercises", exercises)],
        [("Dictionary", dictionary)],
        [("Profile", profile_page), ("Switch language", switch_language)],
        [("Exit", None)],  # To the choice of a profile, where Exit closes the app
    ]
    actions = [action for group in groups for action in group]
    gaps = list(accumulate(len(group) for group in groups[:-1]))
    profile = None  # Every start asks who is learning
    notice = ""  # The menu clears the screen, so it has to show the last problem
    while True:
        try:
            if profile is not None:
                # The last action may have changed or deleted it.
                profile = store.profile(profile.id)
            if profile is None:
                profile = choose_profile(store)
                if profile is None:
                    return
            choice = ui.menu(
                f"Local language tutor · {profile.name} · "
                f"{describe_languages(profile.learning, profile.fluent)}",
                [name for name, _ in actions],
                notice=notice,
                gaps=gaps,
            )
            notice = ""
            action = None if choice is None else actions[choice][1]
            if action is None:
                profile = None
                continue
            profile = action(store, profile) or profile
        except PROBLEMS as error:
            notice = str(error)
        except (KeyboardInterrupt, EOFError):
            ui.console.print()
            return


if __name__ == "__main__":
    main()
