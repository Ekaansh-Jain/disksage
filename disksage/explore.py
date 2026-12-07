"""`disksage explore`: a map of your disk you can open, level by level.

One pass measures your home folder and /Applications and keeps a size for
every folder (and every file of 1 MB or more), so opening a folder afterwards
is instant. The top level groups what it found the way people think about it:

    Projects      every project folder, with what's rebuildable inside it
    Apps          each app, plus its data in ~/Library
    Local models  Ollama, LM Studio, Hugging Face
    Home folders  everything in your home folder, as it is on disk

Every row opens into what's inside it. Items can be ticked for cleaning as
you go; nothing changes until `clean`'s usual confirmation. Other apps'
private data (Mail, Messages, ~/Library/Containers, …) is never opened, as in
`disksage why`.

This module only reads. The screen itself is in `run()`, built on
prompt_toolkit (which questionary already installs).
"""

from __future__ import annotations

import functools
import os
import plistlib
import stat
import threading
import time
from dataclasses import dataclass, field

from . import ignore, knowledge
from .scan import PROJECT_MARKERS, PROJECT_ROOTS, _count_once, is_package
from .space import PRIVATE_LIBRARY

HOME = os.path.expanduser("~")
LIBRARY = os.path.join(HOME, "Library")
APP_DIRS = ("/Applications", os.path.join(HOME, "Applications"))
FILE_MIN = 1_000_000        # files smaller than this are added up into one row
PROJECT_DEPTH = 4           # how deep below a project root a project can sit


@dataclass
class Node:
    name: str
    path: str | None = None            # None for a group that isn't one folder
    size: int = 0
    is_dir: bool = True
    newest: float = 0.0                # newest modification time inside
    children: dict[str, Node] = field(default_factory=dict)
    small_files: int = 0               # files under FILE_MIN, added up
    small_bytes: int = 0
    note: str = ""                     # shown after the name
    opens: bool = True                 # False: a package or an unmeasured place
    ordered: bool = False              # True: keep the children in the order given

    def rows(self) -> list[Node]:
        """What's inside, biggest first, with small files as one row."""
        out = list(self.children.values()) if self.ordered else \
            sorted(self.children.values(), key=lambda n: (-n.size, n.name.lower()))
        out = [n for n in out if not (n.path and ignore.is_ignored(n.path))]
        if self.small_files:
            out.append(Node(f"{self.small_files} smaller file{'s' if self.small_files != 1 else ''}",
                            None, self.small_bytes, is_dir=False, opens=False))
        return out


# ---- measuring ----

def _private(path: str) -> bool:
    parent, name = os.path.split(path)
    return parent == LIBRARY and name in PRIVATE_LIBRARY


def measure(path: str, seen: set[tuple[int, int]], cancelled=lambda: False) -> Node:
    """Measure a folder once and keep the size of everything inside it.
    Symlinks are skipped, a hard-linked file counts once, and other apps'
    private data is listed but not opened."""
    root = Node(os.path.basename(path) or path, path)
    try:
        st = os.lstat(path)
    except OSError:
        return root
    if stat.S_ISLNK(st.st_mode):
        return root
    if not stat.S_ISDIR(st.st_mode):
        root.is_dir = root.opens = False
        root.size, root.newest = _count_once(st, seen), st.st_mtime
        return root
    root.opens = not is_package(path)
    # Depth-first with an explicit stack; sizes are added up on the way back.
    stack: list[tuple[Node, list[os.DirEntry] | None]] = [(root, None)]
    while stack:
        node, entries = stack[-1]
        if entries is None:
            try:
                with os.scandir(node.path) as it:
                    entries = list(it)
            except OSError:
                entries = []
            stack[-1] = (node, entries)
        if cancelled():
            return root
        if not entries:
            stack.pop()
            if stack:
                parent = stack[-1][0]
                parent.size += node.size
                parent.newest = max(parent.newest, node.newest)
            continue
        entry = entries.pop()
        try:
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                child = Node(entry.name, entry.path, opens=not is_package(entry.name))
                node.children[entry.name] = child
                if _private(entry.path):
                    child.opens = False
                    child.note = "private app data, not measured"
                    continue
                stack.append((child, None))
            else:
                est = entry.stat(follow_symlinks=False)
                size = _count_once(est, seen)
                node.newest = max(node.newest, est.st_mtime)
                if size >= FILE_MIN:
                    node.children[entry.name] = Node(entry.name, entry.path, size, False,
                                                     est.st_mtime, opens=False)
                else:
                    node.small_files += 1
                    node.small_bytes += size
                node.size += size
        except OSError:
            continue
    return root


def find(tree: dict[str, Node], path: str) -> Node | None:
    """The measured node for a path, if it was measured."""
    for top_path, top in tree.items():
        if path == top_path:
            return top
        if path.startswith(top_path.rstrip(os.sep) + os.sep):
            node = top
            for part in path[len(top_path.rstrip(os.sep)) + 1:].split(os.sep):
                node = node.children.get(part)
                if node is None:
                    return None
            return node
    return None


# ---- grouping ----

def is_project(node: Node) -> bool:
    return node.is_dir and any(
        m.split("/")[0] in node.children or os.path.exists(os.path.join(node.path, m))
        for m in PROJECT_MARKERS[:10]) or ".git" in node.children


def projects(tree: dict[str, Node]) -> list[Node]:
    """Folders under the usual project roots that hold a project file
    (package.json, pyproject.toml, .git, …). A project inside another
    project isn't listed again."""
    found: list[Node] = []
    for root in PROJECT_ROOTS:
        start = find(tree, root)
        if start is None:
            continue
        stack = [(start, 0)]
        while stack:
            node, depth = stack.pop()
            if node is not start and is_project(node):
                found.append(node)
                continue
            if depth < PROJECT_DEPTH:
                stack.extend((c, depth + 1) for c in node.children.values()
                             if c.is_dir and c.opens and not c.name.startswith("."))
    unique = {id(n): n for n in found}
    return sorted(unique.values(), key=lambda n: -n.size)


@functools.lru_cache(maxsize=None)
def _bundle_id(app_path: str) -> str:
    try:
        with open(os.path.join(app_path, "Contents/Info.plist"), "rb") as f:
            return plistlib.load(f).get("CFBundleIdentifier", "") or ""
    except Exception:  # a broken Info.plist: match by name only
        return ""


def apps(tree: dict[str, Node]) -> list[Node]:
    """Each app with its data: the app itself, its folder in Application
    Support, its caches and its logs, when they can be matched by name or
    bundle id."""
    out = []
    support = find(tree, os.path.join(LIBRARY, "Application Support"))
    caches = find(tree, os.path.join(LIBRARY, "Caches"))
    logs = find(tree, os.path.join(LIBRARY, "Logs"))
    for app_dir in APP_DIRS:
        folder = find(tree, app_dir)
        if folder is None:
            continue
        for bundle in folder.children.values():
            if not bundle.name.endswith(".app"):
                continue
            name = bundle.name[:-4]
            bid = _bundle_id(bundle.path)
            group = Node(name, None, note="")
            group.children["app"] = Node(f"{name}.app (the app)", bundle.path, bundle.size,
                                         opens=False)
            for where, label in ((support, "data"), (caches, "cache"), (logs, "logs")):
                if where is None:
                    continue
                for key in {name, bid} - {""}:
                    hit = where.children.get(key)
                    if hit and hit.size:
                        group.children[f"{label}:{key}"] = _alias(
                            hit, f"{label}: {_tilde(hit.path)}")
            group.size = sum(c.size for c in group.children.values())
            out.append(group)
    return sorted(out, key=lambda n: -n.size)


MODEL_PLACES = (".ollama/models", ".lmstudio/models", ".cache/huggingface/hub",
                ".cache/huggingface/datasets", ".cache/torch", ".keras")


def models(tree: dict[str, Node]) -> list[Node]:
    out = []
    for rel in MODEL_PLACES:
        node = find(tree, os.path.join(HOME, rel))
        if node and node.size:
            out.append(_alias(node, "~/" + rel))
    return sorted(out, key=lambda n: -n.size)


def _alias(node: Node, name: str, note: str = "") -> Node:
    """The same measured folder under another name (its children are shared)."""
    return Node(name, node.path, node.size, node.is_dir, node.newest, node.children,
                node.small_files, node.small_bytes, note or node.note, node.opens)


def is_venv(node: Node) -> bool:
    return bool(node.path and node.is_dir
                and os.path.exists(os.path.join(node.path, "pyvenv.cfg")))


def _tilde(path: str) -> str:
    if path == HOME or path.startswith(HOME + os.sep):
        return "~" + path[len(HOME):]
    return path


def _group(name: str, items: list[Node], note: str = "") -> Node:
    g = Node(name, None, sum(n.size for n in items), note=note)
    for i, n in enumerate(items):
        g.children[f"{i}:{n.path or n.name}"] = n
    return g


def top_level(tree: dict[str, Node]) -> Node:
    """The first screen: the measured places grouped the way people think of them.
    Groups overlap (a project is also inside a home folder), so their sizes
    aren't added up into a total."""
    home = find(tree, HOME)
    found = projects(tree)
    root = Node("Your disk", None, ordered=True)
    for group in (
            _group("Projects", _project_rows(found),
                   f"{len(found)} folder{'s' if len(found) != 1 else ''} with a project file"),
            _group("Apps", apps(tree), "each app with its data in ~/Library"),
            _group("Local AI models", models(tree), "Ollama, LM Studio, Hugging Face"),
    ):
        if group.size:
            root.children[group.name] = group
    if home:
        root.children["Home folder"] = _alias(home, "Home folder",
                                              "everything, as it is on disk")
    root.size = max((c.size for c in root.children.values()), default=0)
    return root


REBUILDABLE = {"node_modules", ".venv", "venv", "target", "build", "dist", ".next",
               ".nuxt", ".gradle", ".turbo", "__pycache__", ".pytest_cache",
               ".mypy_cache", ".ruff_cache"}


def _project_rows(found: list[Node]) -> list[Node]:
    """Projects with what can be rebuilt inside them noted after the name."""
    for p in found:
        rebuild = sum(c.size for name, c in p.children.items()
                      if name in REBUILDABLE or is_venv(c))
        bits = []
        if p.newest:
            bits.append(f"touched {_age(p.newest)}")
        if rebuild:
            from .classify import human
            bits.append(f"{human(rebuild)} rebuildable")
        p.note = " · ".join(bits)
    return found


def _age(ts: float) -> str:
    days = int((time.time() - ts) // 86400)
    if days < 1:
        return "today"
    if days < 60:
        return f"{days} day{'s' if days != 1 else ''} ago"
    if days < 730:
        return f"{days // 30} months ago"
    return f"{days // 365} years ago"


class Measurer:
    """Measures the home folder and the app folders on a background thread,
    so the screen can open at once and fill in."""

    def __init__(self, places: list[str] | None = None):
        self.places = places or [HOME, *APP_DIRS]
        self.tree: dict[str, Node] = {}
        self.current = ""
        self.finished = False
        self.cancel = False
        self._seen: set[tuple[int, int]] = set()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> Measurer:
        self._thread.start()
        return self

    def _run(self) -> None:
        for place in self.places:
            if self.cancel:
                break
            if not os.path.isdir(place) or place in self.tree:
                continue
            self.current = place
            if place == HOME:
                self._measure_home()
            else:
                self.tree[place] = measure(place, self._seen, lambda: self.cancel)
        self.current = ""
        self.finished = True

    def _measure_home(self) -> None:
        """The home folder one item at a time, so the screen fills in as it
        goes: project folders first, ~/Library (the slowest) last."""
        home = Node(os.path.basename(HOME), HOME)
        self.tree[HOME] = home
        try:
            with os.scandir(HOME) as it:
                entries = [e for e in it if e.name != ".Trash"]
        except OSError:
            return
        first = {os.path.basename(r) for r in PROJECT_ROOTS}
        entries.sort(key=lambda e: (e.name == "Library", e.name not in first, e.name.lower()))
        for entry in entries:
            if self.cancel:
                return
            self.current = entry.path
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                child = measure(entry.path, self._seen, lambda: self.cancel)
                home.children[entry.name] = child
                home.size += child.size
                home.newest = max(home.newest, child.newest)
            else:
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                size = _count_once(st, self._seen)
                home.size += size
                if size >= FILE_MIN:
                    home.children[entry.name] = Node(entry.name, entry.path, size, False,
                                                     st.st_mtime, opens=False)
                else:
                    home.small_files += 1
                    home.small_bytes += size

    def wait(self) -> dict[str, Node]:
        self._thread.join()
        return self.tree


# ---- labels shown next to a row ----

def label_for(node: Node) -> tuple[str, str, str]:
    """(tag, label, why) for a row: CACHE, CHECK, KEEP or nothing."""
    if not node.path:
        return "", "", ""
    hit = knowledge.look_up(node.path)
    if not hit and is_venv(node):
        return "CHECK", "Python virtualenv", "recreate with a fresh venv + install"
    if not hit:
        return "", "", ""
    tag = {"safe": "CACHE", "review": "CHECK", "keep": "KEEP"}.get(hit.tier, "")
    return tag, hit.label, hit.why


def can_tick(node: Node) -> tuple[bool, str]:
    """Whether a row may be ticked for cleaning, and why not."""
    from .safety import is_safe_to_trash
    if not node.path:
        return False, "this row is a group, not one folder"
    tag, _, _ = label_for(node)
    if tag == "KEEP":
        return False, "disksage never cleans this: it's your data"
    ok, reason = is_safe_to_trash(node.path)
    return ok, reason


def to_item(node: Node):
    """The scan Item `clean` understands, for a ticked row."""
    from .scan import Item
    tag, label, why = label_for(node)
    tier = {"CACHE": "safe", "CHECK": "review"}.get(tag, "review")
    return Item(path=node.path, size=node.size, kind="dir" if node.is_dir else "file",
                tier=tier, label=label or ("Folder" if node.is_dir else "File"),
                why=why or "picked in disksage explore", source="knowledge" if tag else "explore")


# ---- the screen ----

def run(measurer: Measurer | None = None) -> list:
    """Show the explorer. Returns the Items ticked for cleaning (or [])."""
    from prompt_toolkit.application import Application
    from prompt_toolkit.formatted_text import FormattedText
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import HSplit, Layout, Window
    from prompt_toolkit.layout.controls import FormattedTextControl
    from prompt_toolkit.styles import Style

    from .classify import human

    m = measurer or Measurer().start()
    state = {"path": [], "pos": [0], "ticked": {}, "msg": "", "result": [], "root": None}

    def root() -> Node:
        if state["root"] is None or not m.finished:
            state["root"] = top_level(m.tree)
        return state["root"]

    def current() -> Node:
        node = root()
        for n in state["path"]:
            node = n
        return node

    def rows() -> list[Node]:
        return current().rows()

    def clamp() -> None:
        n = len(rows())
        state["pos"][-1] = max(0, min(state["pos"][-1], n - 1))

    def header():
        trail = " › ".join(["Your disk", *(n.name for n in state["path"])])
        cur = current()
        out = [("class:title", f" {trail}")]
        if state["path"]:
            out.append(("class:dim", f"  ·  {human(cur.size)}"))
        if not m.finished:
            where = _tilde(m.current) if m.current else ""
            out.append(("class:warn", f"   measuring… {where}"))
        out.append(("", "\n"))
        return out

    def body():
        clamp()
        items = rows()
        if not items:
            msg = "  still measuring…" if not m.finished else "  (empty)"
            return FormattedText([("class:dim", msg)])
        try:
            from prompt_toolkit.application import get_app
            height = max(5, get_app().output.get_size().rows - 4)
            width = get_app().output.get_size().columns
        except Exception:
            height, width = 30, 100
        pos = state["pos"][-1]
        top = max(0, min(pos - height // 2, len(items) - height))
        biggest = max((n.size for n in items), default=1) or 1
        out = []
        for i in range(top, min(len(items), top + height)):
            n = items[i]
            sel = i == pos
            mark = "[x]" if n.path in state["ticked"] else "[ ]"
            if not (n.path and n.name):
                mark = "   "
            bar_len = int(round(16 * n.size / biggest))
            bar = "█" * bar_len + "░" * (16 - bar_len)
            arrow = "▸" if (n.opens and (n.children or n.small_files)) else " "
            tag, label, _ = label_for(n)
            extra = n.note or label
            name = n.name + ("/" if n.is_dir and n.path and n.opens else "")
            line = f" {'❯' if sel else ' '} {mark} {human(n.size):>9}  {bar}  {arrow} "
            room = max(10, width - len(line) - 8)
            text = name if len(name) <= room else name[:room - 1] + "…"
            rest = room - len(text)
            note = f"  {extra}" if extra and rest > 6 else ""
            if len(note) > rest:
                note = note[:rest - 1] + "…"
            style = "class:sel" if sel else ""
            out.append((style, line))
            out.append((style + " class:name" if not sel else style, text))
            out.append((style + " class:dim" if not sel else style, note))
            if tag:
                out.append((f"class:tag-{tag.lower()}", f"  {tag}"))
            out.append(("", "\n"))
        return FormattedText(out)

    def footer():
        ticked = state["ticked"]
        out = []
        if state["msg"]:
            out.append(("class:warn", f" {state['msg']}\n"))
        if ticked:
            out.append(("class:title", f" {len(ticked)} ticked, {human(sum(n.size for n in ticked.values()))}"
                                       "  ·  c clean them\n"))
        out.append(("class:dim", " ↑↓ move · → open · ← back · space tick · i ignore · q quit"))
        return out

    kb = KeyBindings()

    def say(text: str = "") -> None:
        state["msg"] = text
        state["quit_armed"] = False

    @kb.add("up")
    @kb.add("k")
    def _(e):
        state["pos"][-1] -= 1
        say()

    @kb.add("down")
    @kb.add("j")
    def _(e):
        state["pos"][-1] += 1
        say()

    @kb.add("pageup")
    def _(e):
        state["pos"][-1] -= 15

    @kb.add("pagedown")
    def _(e):
        state["pos"][-1] += 15

    @kb.add("enter")
    @kb.add("right")
    @kb.add("l")
    def _(e):
        items = rows()
        if not items:
            return
        n = items[state["pos"][-1]]
        if not n.opens or not (n.children or n.small_files):
            say("Nothing to open here." if n.opens else
                (n.note or "This is one item (an app, a library or a file)."))
            return
        state["path"].append(n)
        state["pos"].append(0)
        say()

    @kb.add("left")
    @kb.add("h")
    @kb.add("backspace")
    def _(e):
        if state["path"]:
            state["path"].pop()
            state["pos"].pop()
        say()

    @kb.add("space")
    def _(e):
        items = rows()
        if not items:
            return
        n = items[state["pos"][-1]]
        if n.path in state["ticked"]:
            del state["ticked"][n.path]
            say()
            return
        ok, why = can_tick(n)
        if not ok:
            say(f"Can't tick this: {why}.")
            return
        # a folder and something inside it can't both be ticked
        for p in list(state["ticked"]):
            if p.startswith(n.path.rstrip(os.sep) + os.sep) or n.path.startswith(p + os.sep):
                del state["ticked"][p]
        state["ticked"][n.path] = n
        state["pos"][-1] += 1
        say()

    @kb.add("i")
    def _(e):
        items = rows()
        if not items:
            return
        n = items[state["pos"][-1]]
        if not n.path:
            say("Only a folder or file can be ignored.")
            return
        ignore.add(n.path)
        state["ticked"].pop(n.path, None)
        say(f"Ignored {_tilde(n.path)}. `disksage ignore --remove` brings it back.")

    @kb.add("c")
    def _(e):
        if not state["ticked"]:
            say("Tick something first (space).")
            return
        state["result"] = [to_item(n) for n in state["ticked"].values()]
        e.app.exit()

    @kb.add("q")
    @kb.add("escape")
    @kb.add("c-c")
    def _(e):
        if state["ticked"] and not state.get("quit_armed"):
            say("You ticked some items. Press c to clean them, or q again to quit without cleaning.")
            state["quit_armed"] = True
            return
        state["result"] = []
        m.cancel = True
        e.app.exit()

    style = Style.from_dict({
        "title": "bold", "dim": "ansibrightblack", "warn": "ansiyellow",
        "sel": "reverse", "tag-cache": "ansigreen", "tag-check": "ansiyellow",
        "tag-keep": "ansibrightblack",
    })
    app = Application(
        layout=Layout(HSplit([
            Window(FormattedTextControl(header), height=1),
            Window(FormattedTextControl(body)),
            Window(FormattedTextControl(footer), height=lambda: 1 + bool(state["ticked"])
                   + bool(state["msg"])),
        ])),
        key_bindings=kb, full_screen=True, style=style, refresh_interval=0.5,
        mouse_support=False)
    app.run()
    return state["result"]
