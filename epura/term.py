"""How epura looks in a terminal: one heading, one kind of row, one checklist.

The words and colors are the Mac app's. Green is safe to remove, yellow is
worth a look first, and dim text is only there if you want to know more. Colors
are the terminal theme's own, so they read on a light or a dark window.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

from .classify import human

SAFE, CHECK = "green", "yellow"


def esc(text: str) -> str:
    """Text that may hold [brackets], such as a Next.js folder, made safe to put
    between rich's own tags."""
    from rich.markup import escape
    return escape(text)


def plain(markup: str) -> str:
    """The same line without its tags, for output that isn't a terminal."""
    try:
        from rich.text import Text
        return Text.from_markup(markup).plain
    except ImportError:
        return re.sub(r"\[/?[a-z ]+\]", "", markup)


def width_of(text: str) -> int:
    """Columns a text takes: 日本 is four, not two."""
    try:
        from prompt_toolkit.utils import get_cwidth
        return get_cwidth(text)
    except ImportError:
        return len(text)


def cut(text: str, room: int) -> str:
    if width_of(text) <= room:
        return text
    while text and width_of(text) > room - 1:
        text = text[:-1]
    return text.rstrip() + "…"


def pad(text: str, room: int, right: bool = False) -> str:
    text = cut(text, room)
    space = " " * max(0, room - width_of(text))
    return space + text if right else text + space


def disk_bar(total: int, free: int, can_go: int, columns: int) -> str:
    """The disk as one line: what stays, what can go, what's free."""
    room = max(20, min(60, columns - 4))
    if total <= 0:
        return ""
    free_w = round(room * free / total)
    go_w = min(room - free_w, max(1, round(room * can_go / total)) if can_go else 0)
    stay = max(0, room - free_w - go_w)
    return f"[blue]{'━' * stay}[/blue][{SAFE}]{'━' * go_w}[/{SAFE}][dim]{'─' * free_w}[/dim]"


# ---- the checklist ----

@dataclass
class Choice:
    """One line you can tick."""
    value: object
    name: str
    size: int
    note: str = ""          # beside it, as much as fits: usually where it is
    why: str = ""           # at the bottom while the line is highlighted
    path: str = ""          # what `o` shows in Finder
    ticked: bool = False


@dataclass
class Group:
    """A titled part of the checklist. Its title can be ticked too."""
    title: str
    hint: str
    choices: list[Choice]
    tone: str = ""          # SAFE, CHECK or none


@dataclass
class Checklist:
    """What's on screen, and what each key does to it. It draws itself as lines
    of (style, text), so it can be tested without a terminal."""
    title: str
    groups: list[Group]
    verb: str = "review"
    shorten: Callable[[str, int], str] = cut
    names_first: bool = False   # file names matter more than the note beside them
    at: int = 0
    top: int = 0
    find: str = ""
    finding: bool = False
    told: str = ""
    ticked: set[int] = field(default_factory=set)

    def __post_init__(self):
        self.ticked = {id(c) for g in self.groups for c in g.choices if c.ticked}
        rows = self.rows()
        self.at = next((i for i, (_, c) in enumerate(rows) if c), 0)

    # what's there

    def rows(self) -> list[tuple[Group, Choice | None]]:
        """Every line the highlight can stop on. A title is a line of its own."""
        words = self.find.lower().split()
        out: list[tuple[Group, Choice | None]] = []
        for group in self.groups:
            found = [c for c in group.choices
                     if all(w in f"{group.title} {c.name} {c.note}".lower() for w in words)]
            if found:
                out.append((group, None))
                out.extend((group, c) for c in found)
        return out

    def everything(self) -> list[Choice]:
        return [c for g in self.groups for c in g.choices]

    def picked(self) -> list:
        return [c.value for c in self.everything() if id(c) in self.ticked]

    def _here(self) -> list[Choice]:
        """What Space would tick: one line, or all of a title's lines on screen."""
        rows = self.rows()
        if not rows:
            return []
        group, choice = rows[min(self.at, len(rows) - 1)]
        return [choice] if choice else [c for g, c in rows if g is group and c]

    # keys

    def move(self, by: int) -> None:
        self.at = max(0, min(len(self.rows()) - 1, self.at + by))
        self.told = ""

    def tick(self, choices: list[Choice] | None = None) -> None:
        choices = self._here() if choices is None else choices
        ids = {id(c) for c in choices}
        self.ticked = self.ticked - ids if ids <= self.ticked else self.ticked | ids
        self.told = ""

    def tick_all(self) -> None:
        self.tick([c for _, c in self.rows() if c])

    def search(self, text: str) -> None:
        self.find = text
        rows = self.rows()
        self.at = next((i for i, (_, c) in enumerate(rows) if c), 0)
        self.top = 0

    # drawing

    def draw(self, columns: int, lines: int) -> list[list[tuple[str, str]]]:
        columns = max(40, columns)
        rows = self.rows()
        self.at = max(0, min(self.at, len(rows) - 1))
        room = columns - 4
        chosen = [c for c in self.everything() if id(c) in self.ticked]
        total = human(sum(c.size for c in chosen)) if chosen else "nothing yet"
        count = f"{len(chosen)} of {len(self.everything())} ticked"
        left = cut(self.title, max(10, room - width_of(count) - width_of(total) - 5))
        gap = max(1, room - width_of(left) - width_of(count) - width_of(total) - 3)
        head = [[], [("", "  "), ("bold", left), ("", " " * gap), ("class:dim", count + " · "),
                     ("bold class:safe" if chosen else "class:dim", total)], []]
        foot = [[], [("class:dim", "  " + "─" * room)], *self._about(rows, room),
                [("", "  "), *self._keys(room)]]
        # The list gets what's left. A blank line sits before every title but the first.
        body: list[list[tuple[str, str]]] = []
        where: list[int] = []
        for i, (group, choice) in enumerate(rows):
            if choice is None and i:
                body.append([])
            where.append(len(body))
            body.append(self._row(group, choice, i == self.at, room))
        if not rows:
            body.append([("class:dim", f"  Nothing called “{self.find}”.")])
        space = max(3, lines - len(head) - len(foot))
        if rows:
            here = where[self.at]
            # Keep the title of the first group in view when its first line is.
            first = where[self.at - 1] if self.at and rows[self.at - 1][1] is None else here
            # "More" takes the first or last line, so the highlight stays off those.
            self.top = max(min(self.top, first - 1), here - space + 2)
        self.top = max(0, min(self.top, len(body) - space))
        shown = body[self.top:self.top + space]
        if self.top and shown:
            shown[0] = [("class:dim", f"  ↑ {self.top} more")]
        under = len(body) - self.top - space
        if under > 0:
            shown[-1] = [("class:dim", f"  ↓ {under + 1} more")]
        shown += [[] for _ in range(space - len(shown))]
        return head + shown + foot

    def _row(self, group: Group, choice: Choice | None, here: bool, room: int):
        arrow = ("class:here", "  ❯ " if here else "    ")
        inside = room - 2
        if choice is None:
            members = group.choices
            tone = f"class:{group.tone}" if group.tone in ("green", "yellow") else ""
            size = human(sum(c.size for c in members))
            title = cut(group.title, inside - 12)
            spare = inside - width_of(title) - width_of(size) - 4
            hint = cut(group.hint, spare) if spare > 8 else ""
            lead = arrow if here else ("", "  ")
            return [lead, (f"bold {tone}", title),
                    ("class:dim", f"  {size}" + (f"  {hint}" if hint else ""))]
        on = id(choice) in self.ticked
        name_w = self._name_room(inside)
        note_w = inside - 3 - name_w - 2 - 9 - 2
        strong = "bold " if here else ""
        out = [arrow, ("class:on" if on else "class:off", "● " if on else "○ "), ("", " "),
               (strong + "class:here" if here else "", pad(choice.name, name_w)), ("", "  "),
               (strong, pad(human(choice.size), 9, right=True))]
        if note_w >= 8:
            out += [("", "  "), ("class:dim", self.shorten(choice.note, note_w))]
        return out

    def _name_room(self, inside: int) -> int:
        longest = max(width_of(c.name) for c in self.everything())
        most = inside - 16 - 18 if self.names_first else min(30, inside * 2 // 5)
        return max(12, min(most, longest if self.names_first else most))

    def _about(self, rows, room: int) -> list[list[tuple[str, str]]]:
        """Two lines about the highlighted row: what it is, and what happens to it."""
        if self.told:
            return [[("class:check", "  " + cut(self.told, room))], []]
        if not rows:
            return [[], []]
        group, choice = rows[self.at]
        if choice is None:
            return [[("", "  " + cut(group.hint, room))], [("class:dim", "  Space ticks all of these")]]
        first = choice.why or group.hint
        second = choice.note
        if width_of(choice.name) > self._name_room(room - 2):     # cut off above, whole here
            first, second = choice.name, f"{first} {second}"
        return [[("", "  " + cut(first[:1].upper() + first[1:], room))],
                [("class:dim", "  " + self.shorten(second, room))]]

    def _keys(self, room: int) -> list[tuple[str, str]]:
        if self.finding:
            return [("class:here", "Find: "), ("", self.find), ("reverse", " "),
                    ("class:dim", "   enter keep · esc clear")]
        keys = [("space", "tick"), ("enter", self.verb), ("esc", "cancel"), ("a", "all"),
                ("/", "find"), ("o", "show in Finder")]
        if self.find:
            keys[2] = ("esc", "show all")
        out: list[tuple[str, str]] = []
        used = 0
        for key, does in keys:       # the ones that matter most fit first
            size = len(key) + len(does) + 1 + (3 if out else 0)
            if used + size > room:
                break
            used += size
            out += ([("", "   ")] if out else []) + [("bold", key), ("class:dim", " " + does)]
        return out


def can_draw() -> bool:
    """Whether this is a terminal that a checklist can be drawn in."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("TERM") == "dumb":
        return False
    try:
        import prompt_toolkit  # noqa: F401
        return True
    except ImportError:
        return False


def _show(path: str) -> bool:
    if not path or not os.path.lexists(path) or sys.platform != "darwin":
        return False
    return subprocess.run(["/usr/bin/open", "-R", path], capture_output=True).returncode == 0


def ask(sheet: Checklist, **app_options) -> list | None:
    """Show the checklist and wait. The picked values, or None if cancelled."""
    from prompt_toolkit.application import Application
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import Layout, Window
    from prompt_toolkit.layout.controls import FormattedTextControl
    from prompt_toolkit.styles import Style

    def text():
        size = app.output.get_size()
        out: list[tuple[str, str]] = []
        for i, line in enumerate(sheet.draw(size.columns, size.rows)):
            out += ([("", "\n")] if i else []) + line
        return out

    keys = KeyBindings()

    def page() -> int:
        return max(3, app.output.get_size().rows - 10)

    def on(*names: str):
        """A key that does its job, unless you're typing what to find."""
        def add(fn):
            def handle(event):
                if sheet.finding and len(names[0]) == 1:
                    sheet.search(sheet.find + event.data)
                else:
                    fn(event)
            for name in names:
                keys.add(name)(handle)
            return fn
        return add

    @on("up")
    @on("k")
    def _(event): sheet.move(-1)

    @on("down")
    @on("j")
    def _(event): sheet.move(1)

    @on("pageup")
    def _(event): sheet.move(-page())

    @on("pagedown")
    def _(event): sheet.move(page())

    @on("home")
    def _(event): sheet.move(-10**6)

    @on("end")
    def _(event): sheet.move(10**6)

    @on(" ")
    def _(event): sheet.tick()

    @on("a")
    def _(event): sheet.tick_all()

    @on("/")
    def _(event): sheet.finding = True

    @on("o")
    def _(event):
        rows = sheet.rows()
        choice = rows[sheet.at][1] if rows else None
        if choice and not _show(choice.path):
            sheet.told = "There's no file or folder to show for this one."

    @on("q")
    def _(event): event.app.exit(result=None)

    @keys.add("enter")
    def _(event):
        if sheet.finding:
            sheet.finding = False
        elif sheet.picked():
            event.app.exit(result=sheet.picked())
        else:
            sheet.told = "Nothing is ticked yet. Space ticks the highlighted line."

    @keys.add("escape", eager=True)
    def _(event):
        if sheet.finding or sheet.find:
            sheet.finding = False
            sheet.search("")
        else:
            event.app.exit(result=None)

    @keys.add("c-c")
    def _(event): event.app.exit(result=None)

    @keys.add("backspace")
    def _(event):
        if sheet.finding:
            sheet.search(sheet.find[:-1])

    @keys.add("<any>")
    def _(event):
        if sheet.finding and event.data.isprintable():
            sheet.search(sheet.find + event.data)

    app = Application(
        layout=Layout(Window(FormattedTextControl(text, show_cursor=False), wrap_lines=False)),
        key_bindings=keys, full_screen=True,
        style=Style([("dim", "fg:ansibrightblack"), ("safe", "fg:ansigreen"),
                     ("green", "fg:ansigreen"), ("yellow", "fg:ansiyellow"),
                     ("check", "fg:ansiyellow"), ("on", "fg:ansigreen"),
                     ("off", "fg:ansibrightblack"), ("here", "fg:ansicyan")]),
        **app_options)
    app.ttimeoutlen = 0.05      # Esc answers at once
    return app.run()
