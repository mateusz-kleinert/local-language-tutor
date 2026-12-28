"""Everything visible: colours, menus, chat bubbles and key presses."""

import os
import select
import sys
import termios
import tty
from contextlib import ExitStack, contextmanager

from rich import box
from rich.align import Align
from rich.cells import cell_len
from rich.console import Console, Group
from rich.control import Control
from rich.live import Live
from rich.panel import Panel
from rich.rule import Rule
from rich.segment import ControlType, Segment
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

from .dictionary import Entry
from .prompts import split_note
from .store import Message
from .vocabulary import Word, split_sentences

THEME = Theme(
    {
        "menu": "cyan",
        "menu.title": "bold cyan",
        "menu.selected": "bold black on cyan",
        "tutor": "green",
        "note": "yellow",
        "note.quote": "bold italic cyan",
        "student": "bright_blue",
        "dictionary": "magenta",
        "dictionary.term": "bold magenta",
        "translation": "italic grey62",
        "hint": "dim",
        "removed": "dim strike",
        "error": "bold red",
    }
)
BUBBLE_WIDTH = 0.7  # Share of the terminal width
MENU_ROWS = 15
MIN_WIDTH_FOR_PANEL = 60
_MARKER = "›"  # In front of the selected word
_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

console = Console(theme=THEME, highlight=False)

_ESCAPES = {
    b"\x1b": "esc",
    b"\x1b[A": "up",
    b"\x1b[B": "down",
    b"\x1bOA": "up",
    b"\x1bOB": "down",
    b"\x1b[5~": "pageup",
    b"\x1b[6~": "pagedown",
    b"\x1b[3~": "delete",
}


_line_mode = None  # The terminal's normal settings, while key_mode() is active


@contextmanager
def key_mode():
    """Deliver key presses at once and without echo. Always restored."""
    global _line_mode
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    outermost = _line_mode is None
    if outermost:
        _line_mode = saved
    try:
        tty.setcbreak(fd)
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        if outermost:
            _line_mode = None


@contextmanager
def _typing():
    """Normal line editing with echo, also inside key_mode()."""
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    try:
        if _line_mode is not None:
            termios.tcsetattr(fd, termios.TCSADRAIN, _line_mode)
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def read_key(timeout: float | None = None) -> str | None:
    """The next key, or None after the timeout. Needs key_mode()."""
    fd = sys.stdin.fileno()
    if not select.select([fd], [], [], timeout)[0]:
        return None
    data = os.read(fd, 1)
    if not data:
        raise EOFError
    if data == b"\x1b":
        # Read the whole sequence: a letter or ~ ends it, after the first two bytes.
        while select.select([fd], [], [], 0.05)[0]:
            data += os.read(fd, 1)
            if len(data) > 2 and (data[-1:].isalpha() or data[-1:] == b"~"):
                break
        return _ESCAPES.get(data, "")
    if data in (b"\r", b"\n"):
        return "enter"
    return data.decode("ascii", "ignore").lower()


def discard_keys() -> None:
    """Forget keys pressed while the app was busy."""
    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)


def clear() -> None:
    console.clear()


def _menu_view(
    title: str,
    options: list[str],
    selected: int,
    rows: int,
    notice: str,
    details: list[tuple[str, str]],
    gaps: list[int],
) -> Group:
    first = max(0, min(selected - rows // 2, len(options) - rows))
    lines = [Text(notice + "\n", style="error")] if notice else []
    lines.append(Text(title + "\n", style="menu.title"))
    if details:
        table = Table.grid(padding=(0, 2))
        table.add_column(style="hint", no_wrap=True)
        table.add_column(style="tutor")
        for name, value in details:
            table.add_row(name, value)
        lines += [table, Text()]
    # Equal widths keep the options in one column when the block is centred.
    width = min(max(map(cell_len, options)), console.width - 6)
    for index, option in list(enumerate(options))[first : first + rows]:
        if index in gaps:
            lines.append(Text(" "))  # Align draws nothing for an empty text
        chosen = index == selected
        label = Text(option, no_wrap=True)
        label.truncate(width, overflow="ellipsis", pad=True)
        lines.append(
            Text.assemble(
                " › " if chosen else "   ",
                label,
                " ",
                style="menu.selected" if chosen else "menu",
            )
        )
    more = f" · {selected + 1} of {len(options)}" if len(options) > rows else ""
    lines.append(Text(f"\n↑↓ move · Enter select · q back{more}", style="hint"))
    return Group(*(Align.center(line) for line in lines))


def menu(
    title: str,
    options: list[str],
    selected: int = 0,
    notice: str = "",
    refresh=None,
    details: list[tuple[str, str]] = (),
    gaps: list[int] = (),
) -> int | None:
    """Let the user pick an option on an empty screen. None means they went back.

    refresh is called several times a second. It returns new texts for the
    same options, or None if nothing changed. details are names and values to
    show under the title. gaps are the options with an empty line above them, to
    set groups apart. They are left out if the window is too low for them.
    """

    def view():
        above = len(details) + 1 if details else 0
        rows = max(3, min(MENU_ROWS, console.height - 6 - above))
        fitting = gaps if len(options) + len(gaps) <= rows else ()
        block = _menu_view(title, options, selected, rows, notice, details, fitting)
        return Align.center(block, vertical="middle", height=console.height)

    clear()
    with key_mode(), Live(
        view(),
        console=console,
        screen=True,
        auto_refresh=False,
    ) as live:
        size = console.size
        while True:
            key = read_key(timeout=0.25)
            fresh = refresh() if refresh else None
            options = fresh or options
            if key is None and not fresh and console.size == size:
                continue
            size = console.size  # Redraw centred if the window was resized
            if key in ("up", "k"):
                selected = (selected - 1) % len(options)
            elif key in ("down", "j"):
                selected = (selected + 1) % len(options)
            elif key == "enter":
                return selected
            elif key in ("q", "esc"):
                return None
            live.update(view(), refresh=True)


def ask_centred(question: str, notice: str = "") -> str:
    """One typed line in the middle of an empty screen."""
    clear()
    console.print("\n" * max(0, console.height // 2 - 3))
    if notice:
        console.print(Text(notice + "\n", style="error"), justify="center")
    indent = max(0, (console.width - cell_len(question)) // 2)
    console.print(Text(question, style="menu.title"), justify="center")
    discard_keys()
    with _typing():
        return console.input(Text(" " * indent + "› ", style="menu")).strip()


def show_centred(text: str) -> None:
    """A line in the middle of an empty screen, while the app is busy."""
    clear()
    console.print("\n" * max(0, console.height // 2 - 3))
    console.print(Text(text, style="hint"), justify="center")


def bubble(message: Message, width: int, translate: bool = False) -> Align:
    """The tutor on the left, the student on the right."""
    is_tutor = message.role == "tutor"
    style, title = ("tutor", "Tutor") if is_tutor else ("student", "You")
    lines = []
    if message.note:
        lines.append(
            Text.assemble(
                *(
                    (text, "note.quote" if is_quote else "note")
                    for text, is_quote in split_note(message.note)
                )
            )
        )
    if translate and message.gloss:
        for sentence, translation in zip(
            split_sentences(message.text), message.gloss.translations
        ):
            lines.append(Text(sentence, style=style))
            lines.append(Text(translation, style="translation"))
    else:
        lines.append(Text(message.text, style=style))

    widest = max(cell_len(line) for text in lines for line in text.plain.splitlines())
    panel = Panel(
        Group(*lines),
        title=title,
        title_align="left" if is_tutor else "right",
        border_style=style,
        width=min(_bubble_limit(width), max(widest, len(title) + 2) + 4),
    )
    return Align(panel, "left" if is_tutor else "right")


def _bubble_limit(width: int) -> int:
    return max(int(width * BUBBLE_WIDTH), min(width, 44))


def dictionary_entry(entry: Entry, width: int) -> Align:
    """In the middle, to set it apart from the conversation."""
    lines = [
        Text.assemble(
            (entry.term, "dictionary.term"), (f" = {entry.translation}", "dictionary")
        )
    ]
    if entry.grammar:
        lines.append(Text(entry.grammar, style="hint"))
    if entry.example:
        lines.append(Text(entry.example, style="dictionary"))
        lines.append(Text(entry.example_translation, style="hint"))
    return _card("Dictionary", lines, "dictionary", width)


def card(title: str, lines: list[tuple[str, str]], border: str, width: int) -> Align:
    """A box in the middle, from (text, style) pairs."""
    return _card(title, [Text(text, style=style) for text, style in lines], border, width)


def _card(title: str, lines: list[Text], border: str, width: int) -> Align:
    widest = max(cell_len(line.plain) for line in lines)
    panel = Panel(
        Group(*lines),
        title=title,
        border_style=border,
        width=min(_bubble_limit(width), max(widest, len(title) + 2) + 4),
    )
    return Align.center(panel)


def words_table(words: list[Word], selected: int, removed: set[int]) -> Align:
    """selected and removed are positions in the list."""
    table = Table(box=box.SIMPLE_HEAD, header_style="menu.title", border_style="menu")
    table.add_column("", width=1)
    table.add_column("Word", style="tutor")
    table.add_column("Translation", style="translation")
    table.add_column("Why", style="hint")
    for index, word in enumerate(words):
        style = "removed" if index in removed else ""
        table.add_row(
            Text(_MARKER if index == selected else "", style="menu.title"),
            *(Text(t, style=style) for t in (word.term, word.translation, word.reason)),
            style="bold" if index == selected else "",
        )
    return Align.center(table)


def _word_line(word: Word, style: str) -> Text:
    return Text.assemble((word.term, style), (f"  {word.translation}", "translation"))


def words_panel(recent: list[Word], saved: list[Word], loading: bool) -> Group:
    lines = [Text("To revise", style="menu.title")]
    lines += [_word_line(word, "note") for word in saved] or [Text("None yet", style="hint")]
    lines += [Text(), Text("In recent sentences", style="menu.title")]
    lines += [_word_line(word, "tutor") for word in recent]
    if loading:
        lines.append(Text("Translating…", style="hint"))
    elif not recent:
        lines.append(Text("None yet", style="hint"))
    return Group(*lines)


class _Lines:
    """Lines that are already rendered."""

    def __init__(self, lines: list[list[Segment]]):
        self.lines = lines

    def __rich_console__(self, _console, _options):
        for index, line in enumerate(self.lines):
            if index:
                yield Segment.line()
            yield from line


class Display:
    """The whole screen: a heading, scrolling content, a side panel and a status line.

    Content is a list of functions that take a width and return something to
    print, so that it can be laid out again when the window or panel changes.
    """

    def __init__(self, title: str):
        self.title = title
        self.content = []
        self.panel = None  # A function returning what to show, or None
        self._status = Text()
        self._scroll = 0  # Lines hidden below the visible ones
        self._size = console.size
        self._context = ExitStack()

    def __enter__(self):
        clear()
        self._context.enter_context(console.screen(hide_cursor=True))
        self._context.enter_context(key_mode())
        self.draw()
        return self

    def __exit__(self, *error):
        return self._context.__exit__(*error)

    def add(self, view) -> None:
        self.content.append(view)
        self._scroll = 0
        self.draw()

    def say(self, text: str, style: str = "hint") -> None:
        self.add(lambda width: Text(text, style=style))

    def scroll(self, lines: int) -> None:
        """Up by a number of lines, or down if it is negative."""
        self._scroll = max(0, self._scroll + lines)
        self.draw()

    def scroll_to(self, marker: str) -> None:
        """Show the first line that starts with the marker, and some around it."""
        width, rows = console.width, max(1, console.height - 2)
        lines = [
            "".join(segment.text for segment in line).strip()
            for view in self.content
            for line in self._render(view(width), width)
        ]
        position = next((i for i, x in enumerate(lines) if x.startswith(marker)), 0)
        margin = min(3, (rows - 1) // 2)
        hidden = max(0, len(lines) - rows)
        top = hidden - min(self._scroll, hidden)
        top = max(top, position + margin - rows + 1)
        top = min(top, position - margin)
        self._scroll = hidden - max(0, min(top, hidden))
        self.draw()

    @property
    def page(self) -> int:
        return max(1, console.height - 4)

    def status(self, text: str, frame: int | None = None) -> None:
        """Show the status line, with a spinner if a frame number is given."""
        if frame is not None:
            text = f"{_SPINNER[frame % len(_SPINNER)]} {text}"
        self._status = Text(text, style="hint")
        self._draw_status()

    def _draw_status(self) -> None:
        line = self._status.copy()
        line.truncate(console.width - 1, overflow="ellipsis", pad=True)
        console.control(Control.move_to(0, console.height - 1))
        console.print(line, end="", no_wrap=True)
        console.control(Control((ControlType.ERASE_IN_LINE, 0)))

    def redraw_if_resized(self) -> None:
        if console.size != self._size:
            self.draw()

    def draw(self) -> None:
        self._size = console.size
        width, height = self._size
        rows = max(1, height - 2)
        side = 0
        if self.panel and width >= MIN_WIDTH_FOR_PANEL:
            side = min(44, max(26, width // 3))
        main = width - side - (3 if side else 0)

        # Render from the end, and only as much as can be seen.
        lines, wanted = [], rows + self._scroll
        for view in reversed(self.content):
            lines = self._render(view(main), main) + lines
            if len(lines) >= wanted:
                break
        self._scroll = min(self._scroll, max(0, len(lines) - rows))
        end = len(lines) - self._scroll
        lines = lines[max(0, end - rows) : end]
        lines += [[Segment(" " * main)]] * (rows - len(lines))

        if side:
            beside = self._render(self.panel(), side)[:rows]
            beside += [[Segment(" " * side)]] * (rows - len(beside))
            bar = Segment(" │ ", console.get_style("menu"))
            lines = [left + [bar] + right for left, right in zip(lines, beside)]

        title = Text(self.title, style="menu.title", no_wrap=True, overflow="ellipsis")
        heading = self._render(Rule(title, style="menu"), width)[:1]
        console.control(Control.home())
        console.print(_Lines(heading + lines), end="\n")
        self._draw_status()

    @staticmethod
    def _render(view, width: int) -> list[list[Segment]]:
        options = console.options.update(width=width, height=None)
        return console.render_lines(view, options, pad=True)

    def ask(self, question: str) -> str:
        """One typed line at the bottom of the screen."""
        self.status("")
        console.control(Control.move_to(0, console.height - 1))
        console.show_cursor(True)
        discard_keys()
        try:
            with _typing():
                return console.input(Text(f"{question} › ", style="menu")).strip()
        finally:
            console.show_cursor(False)
            self.draw()


def edit_words(title: str, words: list[Word]) -> list[Word]:
    """Show words until the user closes the page. Returns those to remove."""
    selected, removed = 0, set()
    steps = {"up": -1, "k": -1, "down": 1, "j": 1}
    with Display(title) as display:
        display.content.append(lambda width: words_table(words, selected, removed))
        size = None
        key = ""
        while key not in ("enter", "q", "esc", " "):
            if key in steps:
                selected = (selected + steps[key]) % len(words)
            elif key == "pageup":
                selected = max(0, selected - display.page)
            elif key == "pagedown":
                selected = min(len(words) - 1, selected + display.page)
            elif key in ("x", "delete"):
                removed ^= {selected}
            if key is not None or console.size != size:
                size = console.size
                count = f" and remove {len(removed)}" if removed else ""
                keep = "keep" if selected in removed else "remove"
                display.scroll_to(_MARKER)
                display.status(f"↑↓ move · x {keep} · Enter close{count}")
            key = read_key(timeout=0.25)
    return [words[index] for index in sorted(removed)]


def scroll_key(display: Display, key: str | None) -> bool:
    """Scroll if the key is for scrolling."""
    steps = {"up": 1, "down": -1, "pageup": display.page, "pagedown": -display.page}
    if key not in steps:
        return False
    display.scroll(steps[key])
    return True
