"""Folders in ~/Library left behind by apps you no longer have.

Dragging an app to the Trash removes the app, not its folder in
~/Library/Application Support. Those folders are KEEP by default (an app's
settings, saves, profiles), but when nothing on this Mac uses a folder any
more it's only taking space.

A folder counts as a leftover only when every check agrees, and any doubt
keeps it:

- No installed app matches it: not by bundle id, name, executable name, or a
  word of either (so "BraveSoftware" matches Brave Browser and "Code" matches
  Visual Studio Code). Apps are found with Spotlight, wherever they are
  (~/Applications, ~/Downloads, a game launcher's folder), plus the usual
  Applications folders in case Spotlight is off.
- No command-line tool, Homebrew formula or cask, audio plug-in, launch agent
  or folder in /Library/Application Support carries its name: plenty of tools
  keep data there without an app (pipx, plug-in vendors).
- It isn't Apple's, and nothing inside it changed for STALE_DAYS.

Even then it's CHECK, never pre-ticked, and goes to the Trash.
"""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import time

HOME = os.path.expanduser("~")
STALE_DAYS = 60

# Words too common to say two names belong together.
_GENERIC = {
    "com", "org", "net", "io", "app", "apps", "mac", "macos", "osx", "desktop", "helper",
    "agent", "launcher", "browser", "editor", "studio", "the", "inc", "llc", "ltd", "free",
    "pro", "lite", "beta", "update", "updater", "support", "data", "user", "shared",
    "service", "services", "client", "player", "manager", "tools", "apple", "software",
    "system", "setup", "audio", "video", "music", "photo", "sound", "midi", "game", "games",
    "online", "cloud", "sync", "files", "file", "open", "code", "chat", "mail", "news",
}
_APP_DIRS = ["/Applications", "/Applications/Utilities", os.path.join(HOME, "Applications"),
             "/System/Applications", "/System/Applications/Utilities"]
_EVIDENCE_DIRS = [
    "/Library/Application Support", "/Library/Audio/Plug-Ins/Components",
    "/Library/Audio/Plug-Ins/VST", "/Library/Audio/Plug-Ins/VST3",
    os.path.join(HOME, "Library/Audio/Plug-Ins/Components"),
    os.path.join(HOME, "Library/Audio/Plug-Ins/VST3"),
    "/Library/LaunchAgents", "/Library/LaunchDaemons", os.path.join(HOME, "Library/LaunchAgents"),
    "/opt/homebrew/Caskroom", "/opt/homebrew/Cellar", "/usr/local/Caskroom", "/usr/local/Cellar",
]


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _words(text: str) -> set[str]:
    """Distinctive words of a name: split on punctuation and camelCase
    ("UnityHub" is unity + hub), at least 4 letters, not common words."""
    parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+", text)
    words = {p.lower() for p in parts} | set(re.split(r"[^a-z0-9]+", text.lower()))
    return {w for w in words if len(w) >= 4 and w not in _GENERIC and not w.isdigit()}


class Installed:
    """What's installed on this Mac, in the forms a Library folder might use."""

    def __init__(self, bundle_ids=(), names=()):
        self.bundle_ids = {b.lower() for b in bundle_ids if b}
        self.exact: set[str] = {norm(n) for n in names if n} | {norm(b) for b in self.bundle_ids}
        self.words: set[str] = set()
        for n in list(names) + list(self.bundle_ids):
            self.words |= _words(n or "")
        self.exact.discard("")

    def add_names(self, names) -> None:
        """Command-line tools and other evidence: matched by their whole name
        only. Their words are too ordinary (open, launch, code) to link two
        names."""
        self.exact.update(norm(n) for n in names if n)
        self.exact.discard("")

    def uses(self, folder_name: str) -> bool:
        low = folder_name.lower()
        n = norm(folder_name)
        if not n or n in self.exact:
            return True
        parts = low.split(".")
        if any(".".join(parts[:i]) in self.bundle_ids for i in range(2, len(parts) + 1)):
            return True     # com.vendor.app.ShipIt belongs to com.vendor.app
        mine = _words(folder_name)
        if mine & self.words or any(w in self.exact for w in mine):
            return True                                 # a whole word in common
        # A distinctive app word inside the folder's name: Brave → BraveSoftware.
        return any(len(w) >= 5 and w in n for w in self.words)


def _app_paths() -> set[str]:
    found: set[str] = set()
    try:
        out = subprocess.run(["mdfind", "kMDItemContentType == 'com.apple.application-bundle'"],
                             capture_output=True, text=True, timeout=20).stdout
        found.update(p for p in out.splitlines() if p.endswith(".app"))
    except (OSError, subprocess.SubprocessError):
        pass
    for d in _APP_DIRS:
        try:
            for e in os.scandir(d):
                if e.name.endswith(".app"):
                    found.add(e.path)
                elif e.is_dir(follow_symlinks=False):          # one level of folders
                    with os.scandir(e.path) as inner:
                        found.update(i.path for i in inner if i.name.endswith(".app"))
        except OSError:
            continue
    library = os.path.join(os.path.realpath(HOME), "Library") + os.sep
    # An app inside another app, or inside ~/Library (an updater's staging copy,
    # a wrapper template in the very folder we're judging), proves nothing.
    return {p for p in found if ".app/" not in p[:-4] and
            not os.path.realpath(p).startswith(library)}


def _read_app(path: str) -> tuple[str, list[str]]:
    names = [os.path.basename(path)[:-4]]
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except Exception:       # broken plists exist in real apps (expat errors, junk bytes)
        return "", names
    for key in ("CFBundleName", "CFBundleDisplayName", "CFBundleExecutable"):
        if isinstance(info.get(key), str):
            names.append(info[key])
    bid = info.get("CFBundleIdentifier")
    return bid if isinstance(bid, str) else "", names


def _tool_names() -> list[str]:
    names = []
    dirs = os.environ.get("PATH", "").split(os.pathsep) + [
        "/opt/homebrew/bin", "/usr/local/bin", os.path.join(HOME, ".local/bin")]
    for d in dict.fromkeys(dirs + _EVIDENCE_DIRS):
        try:
            names.extend(os.listdir(d))
        except OSError:
            continue
    return [os.path.splitext(n)[0] for n in names]


_cache: Installed | None = None


def installed() -> Installed:
    """Everything installed, found once per run (Spotlight answers in well
    under a second)."""
    global _cache
    if _cache is None:
        ids, names = [], []
        for p in _app_paths():
            bid, n = _read_app(p)
            ids.append(bid)
            names.extend(n)
        _cache = Installed(ids, names)
        _cache.add_names(_tool_names())
    return _cache


def running() -> Installed:
    """The apps open right now, from the process list."""
    try:
        out = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return Installed()
    apps = {line.split(".app/Contents/")[0] + ".app" for line in out.splitlines()
            if ".app/Contents/MacOS/" in line}
    ids, names = [], []
    for p in apps:
        if ".app/" in p:          # a helper inside an app: count the outer app
            p = p.split(".app/")[0] + ".app"
        bid, n = _read_app(p)
        ids.append(bid)
        names.extend(n)
    return Installed(ids, names)


# Apple's own folders in Application Support whose names don't say so.
_APPLE_NAMES = {"AddressBook", "Animoji", "CallHistoryDB", "CallHistoryTransactions",
                "CloudDocs", "ControlCenter", "CrashReporter", "DifferentialPrivacy",
                "DiskImages", "Dock", "FaceTime", "FileProvider", "Knowledge", "MobileSync",
                "SESStorage", "Spotlight", "SyncServices", "iCloud", "Music", "TV",
                "Podcasts", "Books", "Maps", "Wallet", "NotificationCenter", "Shortcuts",
                "default.store", "default.store-shm", "default.store-wal"}


def _is_system(name: str) -> bool:
    """Apple's folders, and lowercase names ending in d (contactsd, tipsd):
    macOS daemons keep data here with no app to match."""
    if name.lower().startswith(("com.apple", "apple")) or name in _APPLE_NAMES:
        return True
    return name == name.lower() and name.endswith("d") and "." not in name


def last_change(path: str, depth: int = 3) -> float:
    """The newest modification time in the top few levels of a folder."""
    newest = 0.0
    stack = [(path, 0)]
    while stack:
        p, level = stack.pop()
        try:
            st = os.lstat(p)
        except OSError:
            continue
        newest = max(newest, st.st_mtime)
        if level < depth and os.path.isdir(p) and not os.path.islink(p):
            try:
                with os.scandir(p) as it:
                    stack.extend((e.path, level + 1) for e in it)
            except OSError:
                pass
    return newest


def is_leftover(path: str, apps: Installed | None = None, now: float | None = None) -> float:
    """When a folder looks left behind, the time it last changed; otherwise 0."""
    name = os.path.basename(path.rstrip(os.sep))
    if _is_system(name):
        return 0.0
    apps = apps if apps is not None else installed()
    if apps.uses(name):
        return 0.0
    changed = last_change(path)
    now = time.time() if now is None else now
    if not changed or now - changed < STALE_DAYS * 86400:
        return 0.0
    return changed


def ago(ts: float, now: float | None = None) -> str:
    days = int(((time.time() if now is None else now) - ts) // 86400)
    if days >= 730:
        return f"{days // 365} years ago"
    if days >= 60:
        return f"{days // 30} months ago"
    return f"{days} days ago"
