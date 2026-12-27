"""Installed apps, and what each one keeps in your Library.

Dragging an app to the Trash leaves its caches and saves behind. This finds
them by the app's own identifier and name, and only by a whole match: a folder
two apps could both be using belongs to neither.

Left alone, always: apps that are part of macOS, apps that are open, Epura
itself, and what macOS keeps behind its own privacy wall (Containers
and settings files), which other apps can't read without asking you each time.
"""

from __future__ import annotations

import contextlib
import os
import plistlib
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial

from . import compress, ignore, leftovers, safety
from .classify import tilde
from .leftovers import norm

HOME = os.path.expanduser("~")
LIBRARY = os.path.join(HOME, "Library")
FOLDERS = ("/Applications", os.path.join(HOME, "Applications"))
CASKS = ("/opt/homebrew/Caskroom", "/usr/local/Caskroom")
EPURA = "com.ekaanshjain.epura"
RESTRICTED = 0x80000            # SF_RESTRICTED: macOS itself protects this app

CACHE, DATA = "Caches and logs", "Saves and settings"
# HTTPStorages and WebKit hold cookies and logins: clearing them signs you out.
_PLACES = (("Caches", CACHE), ("Logs", CACHE), ("HTTPStorages", DATA), ("WebKit", DATA),
           ("Application Support", DATA))


@dataclass
class Piece:
    path: str
    kind: str               # CACHE or DATA
    size: int = 0
    shared: str = ""        # another installed app that uses it too
    counts: bool = True     # in this app's size. Shared data is in one app's only


@dataclass
class App:
    path: str
    id: str = ""
    names: list[str] = field(default_factory=list)
    version: str = ""
    size: int = 0
    used: float = 0.0       # last opened, if macOS knows
    pieces: list[Piece] = field(default_factory=list)
    walled: list[str] = field(default_factory=list)   # kept behind macOS's privacy wall
    blocked: str = ""
    open: bool = False
    cask: str = ""

    @property
    def name(self) -> str:
        return os.path.basename(self.path)[:-4]


def read(path: str) -> App:
    app = App(path, names=[os.path.basename(path)[:-4]])
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except Exception:           # broken plists exist in real apps
        return app
    text = {k: v for k, v in info.items() if isinstance(v, str)} if isinstance(info, dict) else {}
    app.id = text.get("CFBundleIdentifier", "")
    app.version = text.get("CFBundleShortVersionString", "")
    for key in ("CFBundleName", "CFBundleDisplayName", "CFBundleExecutable"):
        if text.get(key) and text[key] not in app.names:
            app.names.append(text[key])
    return app


def paths(folders=None) -> list[str]:
    """Every app in the Applications folders, and one folder deep in them.
    macOS's own apps live elsewhere, and its links to them are skipped."""
    found = []
    for folder in folders or FOLDERS:
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for e in entries:
            if e.is_symlink() or e.name.startswith("."):
                continue
            if e.name.endswith(".app"):
                found.append(e.path)
            elif e.is_dir(follow_symlinks=False):
                with contextlib.suppress(OSError), os.scandir(e.path) as inner:
                    found.extend(i.path for i in inner
                                 if i.name.endswith(".app") and not i.is_symlink())
    return sorted(p for p in found if os.path.isdir(p) and not _part_of_macos(p))


def _part_of_macos(path: str) -> bool:
    try:
        return bool(getattr(os.lstat(path), "st_flags", 0) & RESTRICTED)
    except OSError:
        return True


def _listing(folder: str) -> dict[str, str]:
    try:
        return {n.casefold(): os.path.join(folder, n) for n in os.listdir(folder)}
    except OSError:
        return {}


# Folder names that would match an app only by accident, or belong to everyone.
_EVERYONE = {"apple", "google", "adobe", "microsoft", "mozilla", "jetbrains", "caches", "logs",
             "crashreporter", "data", "default", "temp", "tmp", "shared", "app", "electron"}


def _wanted(app: App) -> list[tuple[str, ...]]:
    """The folder names that can only be this app's, most certain first: its
    identifier, its name, or its name inside its maker's folder (Google/Chrome)."""
    names: list[tuple[str, ...]] = []
    if app.id.count(".") >= 1:
        names += [(app.id,), (app.id + ".ShipIt",), (app.id + ".savedState",)]
        parts = app.id.split(".")
        if len(parts) >= 3:
            names.append((parts[1], ".".join(parts[2:])))
            names += [(parts[1], n) for n in app.names]
    for name in app.names:
        if len(norm(name)) >= 3 and name.casefold() not in _EVERYONE:
            names.append((name,))
        first, _, rest = name.partition(" ")
        if rest:
            names.append((first, rest))
    return list(dict.fromkeys(tuple(p.casefold() for p in n) for n in names))


def pieces(app: App, library: str | None = None, listings: dict | None = None) -> list[Piece]:
    """What the app keeps in your Library that can be read without asking."""
    library = library or LIBRARY
    listings = {} if listings is None else listings

    def inside(folder):
        if folder not in listings:
            listings[folder] = _listing(folder)
        return listings[folder]
    found: dict[str, Piece] = {}
    for place, kind in _PLACES:
        for want in _wanted(app):
            path = os.path.join(library, place)
            for part in want:
                path = inside(path).get(part, "") if path else ""
            if path and not os.path.islink(path):
                found.setdefault(path, Piece(path, kind))
    # A maker's folder can be named anything: BraveSoftware/Brave-Browser.
    whole = {norm(n) for n in app.names if len(norm(n)) >= 6}
    for place, kind in (("Application Support", DATA), ("Caches", CACHE)):
        for maker in inside(os.path.join(library, place)).values():
            if os.path.islink(maker) or os.path.basename(maker).startswith("com.apple"):
                continue
            for name, path in inside(maker).items():
                if norm(name) in whole and os.path.isdir(path) and not os.path.islink(path):
                    found.setdefault(path, Piece(path, kind))
    state = inside(os.path.join(library, "Saved Application State")).get(
        app.id.casefold() + ".savedstate", "") if app.id else ""
    if state:
        found.setdefault(state, Piece(state, CACHE))
    # A folder inside another one found is already counted with it.
    return [p for p in found.values()
            if not any(p.path.startswith(o + os.sep) for o in found if o != p.path)]


def walled(app: App, library: str | None = None) -> list[str]:
    """Data macOS keeps behind its privacy wall: named, never opened."""
    if not app.id:
        return []
    library = library or LIBRARY
    spot = os.path.join(library, "Containers", app.id)
    return [spot] if os.path.lexists(spot) else []


def _last_used(found: list[str]) -> dict[str, float]:
    """When Spotlight last saw each app opened."""
    if sys.platform != "darwin" or not found:
        return {}
    try:
        out = subprocess.run(["mdls", "-raw", "-name", "kMDItemLastUsedDate", *found],
                             capture_output=True, text=True, timeout=30).stdout.split("\0")
    except (OSError, subprocess.SubprocessError):
        return {}
    used = {}
    if len(out) >= len(found):
        for path, text in zip(found, out, strict=False):
            with contextlib.suppress(ValueError):
                used[path] = datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S %z").timestamp()
    return used


def _casks() -> dict[str, str]:
    """{app name: cask} for apps Homebrew installed."""
    found = {}
    for room in CASKS:
        for token in _listing(room).values():
            for version in _listing(token).values():
                for name in _listing(version):
                    if name.endswith(".app"):
                        found[name[:-4]] = os.path.basename(token)
    return found


def survey(measure=None, only: set[str] | None = None) -> list[App]:
    """Every app with what it keeps. `measure(paths)` sizes them all at once.
    With `only`, nothing is measured except those apps and their folders."""
    found = [read(p) for p in paths()]
    listings: dict = {}
    owners: dict[str, list[App]] = {}
    for app in found:
        app.pieces = pieces(app, listings=listings)
        for piece in app.pieces:
            owners.setdefault(piece.path, []).append(app)
    for app in found:
        for piece in app.pieces:
            others = [o for o in owners[piece.path] if o is not app]
            piece.counts = app is min(owners[piece.path], key=partial(_far, piece.path))
            if others:
                piece.shared = others[0].name if others[0].name != app.name else (
                    f"The copy in {tilde(os.path.dirname(others[0].path))}")
    if only is not None:
        found = [a for a in found if a.path in only or any(p.path in only for p in a.pieces)]
    used, casks, open_now = _last_used([a.path for a in found]), _casks(), compress.running_apps()
    for app in found:
        # Spotlight doesn't always know. The app's own files changing is the next best sign.
        app.used = used.get(app.path) or max(
            (leftovers.last_change(p.path, 1) for p in app.pieces if not p.shared), default=0.0)
        app.cask = casks.get(app.name.casefold(), "")
        app.walled = walled(app)
        app.blocked = why_not(app, open_now)
        app.open = _is_open(app, open_now)
    if measure:
        spots = list(dict.fromkeys([a.path for a in found] +
                                   [p.path for a in found for p in a.pieces]))
        sizes = dict(zip(spots, measure(spots), strict=True))
        for app in found:
            app.size = sizes[app.path]
            for piece in app.pieces:
                piece.size = sizes[piece.path]
    return found


def _far(path: str, app: App):
    """How far an app is from being the one a folder is named after."""
    name = norm(os.path.basename(path))
    return (name not in (norm(app.name), norm(app.id)),
            not app.path.startswith("/Applications/"), app.path)


def _is_open(app: App, open_now: set[str]) -> bool:
    return any(p == app.path or p.startswith(app.path + os.sep) for p in open_now)


def why_not(app: App, open_now: set[str]) -> str:
    if app.id.casefold() == EPURA:
        return "This is Epura. Drag it to the Trash yourself to remove it."
    if ignore.is_ignored(app.path):
        return "You excluded it in Settings"
    if ignore.holds(app.path):
        return "Something in it is excluded in Settings"
    if _is_open(app, open_now):
        return "Open right now. Quit it first."
    return ""


def piece_blocked(piece: Piece) -> str:
    if piece.shared:
        return f"{piece.shared} uses this too"
    if ignore.is_ignored(piece.path):
        return "You excluded it in Settings"
    ok, reason = safety.is_safe_to_trash(piece.path)
    return "" if ok else reason[:1].upper() + reason[1:]


def remove(app: App) -> str:
    """Move the app itself to the Trash, and say where it landed."""
    if app.path not in paths():
        raise ValueError("It isn’t in Applications any more.")
    if why := why_not(app, compress.running_apps()):
        raise ValueError(why)
    try:
        return safety.trash(app.path)
    except Exception as native:
        if not os.path.lexists(app.path):
            return safety._find_in_trash(app.path)
        # Apps from the App Store belong to the system, and macOS guards apps
        # against other apps. Finder may move them, and asks for a password.
        return _ask_finder(app.path, native)


def _ask_finder(path: str, native: Exception) -> str:
    if sys.platform != "darwin" or not safety._home_is_real():
        raise native
    try:
        result = subprocess.run(
            ["osascript", "-e", "on run argv", "-e",
             'tell application "Finder" to delete (POSIX file (item 1 of argv) as alias)',
             "-e", "end run", path], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(str(exc)) from exc
    if result.returncode != 0 or os.path.lexists(path):
        raise ValueError("macOS didn’t allow it. Drag the app to the Trash in Finder.")
    return safety._find_in_trash(path)


# ---- apps you removed yourself ----

def still_installed(bundle_id: str, found: list[App]) -> bool:
    """True when the app only moved: it's in another folder, or on a disk
    Spotlight knows. Something in the Trash doesn't count."""
    if any(a.id.casefold() == bundle_id.casefold() for a in found):
        return True
    if sys.platform != "darwin" or not leftovers.re.fullmatch(r"[\w.\-]+", bundle_id):
        return False
    try:
        out = subprocess.run(["mdfind", f"kMDItemCFBundleIdentifier == '{bundle_id}'"],
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return True         # can't tell: say nothing
    return any(p and "/.Trash" not in p for p in out.splitlines())


def left_behind(bundle_id: str, name: str, names: list[str], measure,
                found: list[App]) -> App:
    """What a removed app left in your Library, leaving out anything an app
    that's still here also uses."""
    gone = App("", bundle_id, list(names) or [name])
    taken = {p.path for a in found for p in pieces(a)}
    gone.pieces = [p for p in pieces(gone) if p.path not in taken and not piece_blocked(p)]
    for piece, size in zip(gone.pieces, measure([p.path for p in gone.pieces]), strict=True):
        piece.size = size
    return gone
