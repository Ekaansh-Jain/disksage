"""~/Downloads: what's there, where it came from, and when you last opened it.

Downloads fill up with PDFs, slides and installers that are hard to find again
and harder to judge one by one. macOS remembers two things about each file
that make it easy:

  - where it was downloaded from (the kMDItemWhereFroms attribute, set by
    Chrome, Safari, Firefox, Mail, AirDrop, …), shown as the site's name only;
  - when you last opened it (the com.apple.lastuseddate#PS attribute, set by
    Finder and every app that opens documents).

Only loose files directly in ~/Downloads are offered. Folders are left alone:
they may be projects you work in or apps you unzipped. Everything goes to the
Trash. Only three kinds of file start ticked: exact copies (the contents match
a file that stays), installers for apps already in /Applications, and
downloads that never finished (Safari's "file.download" folders included).

Neither attribute is documented by Apple. The last-opened date is a 16-byte
timespec in practice, and it's only written when an app opens the file
through macOS: a PDF read in the browser leaves no record. So no record is
never treated as "never opened".
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import stat
import struct
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from . import dedup, xattrs
from .models import STATE_DIR
from .scan import dir_size, is_dataless, is_package, size_on_disk

HOME = os.path.expanduser("~")
DOWNLOADS = os.path.join(HOME, "Downloads")

# Downloads still in progress, or abandoned: Chrome, Firefox and others.
PARTIAL_SUFFIXES = (".crdownload", ".part", ".partial", ".opdownload")
# Safari keeps an unfinished download in a folder named "file.zip.download".
SAFARI_PARTIAL = ".download"
PARTIAL_AFTER = 86400   # older than a day: not a download that's still running

INSTALLER_SUFFIXES = (".dmg", ".pkg", ".mpkg")
APP_FOLDERS = ("/Applications", "/Applications/Utilities", os.path.join(HOME, "Applications"))

_KINDS = {
    "PDF": {".pdf"},
    "Document": {".doc", ".docx", ".pages", ".txt", ".rtf", ".odt", ".md"},
    "Slides": {".ppt", ".pptx", ".key", ".odp"},
    "Spreadsheet": {".xls", ".xlsx", ".csv", ".numbers", ".ods"},
    "Image": {".png", ".jpg", ".jpeg", ".heic", ".gif", ".webp", ".svg", ".tiff", ".bmp"},
    "Video": {".mp4", ".mov", ".mkv", ".avi", ".webm"},
    "Audio": {".mp3", ".wav", ".m4a", ".flac", ".aac"},
    "Archive": {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"},
    "Installer": {".dmg", ".pkg", ".mpkg", ".exe", ".msi", ".iso"},
}

# "report (1).pdf", "report (2).pdf": the browser's name for a second download.
_COPY_NAME = re.compile(r" \(\d+\)(\.[^.]*)?$")
# Any name a second copy gets: "report (1)" (browsers), "report 2" (Safari,
# Finder), "report copy" (Finder). Matched against the name without extension.
_SECOND_COPY = re.compile(r"( \(\d+\)| copy( \d+)?| \d+)$", re.IGNORECASE)

# Why a file is offered. The first three start ticked.
COPY, INSTALLED, PARTIAL, OTHER = "copy", "installed", "partial", "other"
TICKED = {COPY, INSTALLED, PARTIAL}


@dataclass
class DownloadFile:
    path: str
    size: int                    # length in bytes: identical files have equal lengths
    on_disk: int                 # what moving it to the Trash (then emptying it) frees
    added: float                 # when it arrived in Downloads
    opened: float | None = None  # last opened, if macOS recorded it
    origin: str = ""             # the site it came from, e.g. drive.google.com
    group: str = OTHER
    original: str = ""           # copies only: the identical file that stays
    app: str = ""                # installers only: the installed app it matches

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def kind(self) -> str:
        if self.group == PARTIAL:
            return "Unfinished"
        ext = os.path.splitext(self.name)[1].lower()
        return next((k for k, exts in _KINDS.items() if ext in exts), "File")

    @property
    def ticked(self) -> bool:
        return self.group in TICKED

    @property
    def last_seen(self) -> float:
        """When you last had anything to do with it: opened, or else downloaded."""
        return self.opened or self.added


def last_opened(path: str) -> float | None:
    """When the file was last opened, as a Unix time (two little-endian 64-bit
    numbers: seconds and nanoseconds), or None if macOS has no record."""
    raw = xattrs.read(path, b"com.apple.lastuseddate#PS")
    if not raw or len(raw) < 16:
        return None
    seconds, nanos = struct.unpack("<qq", raw[:16])
    return seconds + nanos / 1e9 if seconds > 0 else None


def origin_site(path: str) -> str:
    """The site a file was downloaded from (host name only), or ''."""
    raw = xattrs.read(path, b"com.apple.metadata:kMDItemWhereFroms")
    if not raw:
        return ""
    try:
        urls = plistlib.loads(raw)
    except Exception:
        return ""
    for url in urls if isinstance(urls, list) else []:
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            host = urlparse(url).hostname or ""
            return short_site(host.removeprefix("www."))
    return ""


_SECOND_LEVEL = {"ac", "co", "com", "edu", "gov", "net", "org"}


def short_site(host: str, limit: int = 28) -> str:
    """A host name short enough to read: long CDN names become the site
    (itchio-mirror.….r2.cloudflarestorage.com → cloudflarestorage.com)."""
    if len(host) <= limit or re.fullmatch(r"[\d.]+", host):
        return host
    labels = host.split(".")
    keep = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL else 2
    return ".".join(labels[-keep:])


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def installed_apps(folders=APP_FOLDERS) -> dict[str, str]:
    """Installed apps, as {normalised name: name}."""
    apps = {}
    for folder in folders:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if name.endswith(".app"):
                app = name[:-4]
                if len(_norm(app)) >= 4:      # "Code" would match too much
                    apps[_norm(app)] = app
    return apps


def installer_for(name: str, apps: dict[str, str]) -> str:
    """The installed app an installer's file name belongs to, or ''.
    Docker.dmg → Docker, googlechrome.dmg → Google Chrome,
    Cursor-darwin-arm64.dmg → Cursor."""
    stem, ext = os.path.splitext(name)
    if ext.lower() not in INSTALLER_SUFFIXES:
        return ""
    stem = _norm(_COPY_NAME.sub("", stem))
    best = ""
    for key, app in apps.items():
        if stem.startswith(key) and len(key) > len(_norm(best)):
            best = app
    return best


def collect(root: str = DOWNLOADS) -> tuple[list[DownloadFile], int]:
    """The loose files directly in `root`, and how many folders were left out."""
    files: list[DownloadFile] = []
    folders = 0
    try:
        entries = list(os.scandir(root))
    except OSError:
        return [], 0
    sorted_into = set(sorted_folders(root))
    for folder in sorted_into:
        try:
            entries.extend(os.scandir(folder))   # files disksage filed away still count
        except OSError:
            pass
    for entry in entries:
        if entry.name.startswith("."):
            continue                       # .DS_Store, .localized, hidden files
        if entry.path in sorted_into:
            continue
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode):
            partial = _safari_partial(entry.path, st) if entry.name.endswith(SAFARI_PARTIAL) else None
            if partial:
                files.append(partial)
            else:
                folders += 1               # a project, an unzipped app: not ours to judge
            continue
        if not stat.S_ISREG(st.st_mode) or is_package(entry.name) or is_dataless(st):
            continue                       # links, sockets, iCloud placeholders
        added = getattr(st, "st_birthtime", st.st_mtime)
        files.append(DownloadFile(entry.path, st.st_size, size_on_disk(st), added,
                                  last_opened(entry.path), origin_site(entry.path)))
    return files, folders


def _safari_partial(path: str, st: os.stat_result,
                    now: float | None = None) -> DownloadFile | None:
    """A Safari download that stopped more than a day ago, as one item; None
    while it may still be running. Its age is the last time anything inside
    it changed."""
    now = time.time() if now is None else now
    last = st.st_mtime
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    last = max(last, entry.stat(follow_symlinks=False).st_mtime)
                except OSError:
                    continue
    except OSError:
        return None
    if now - last <= PARTIAL_AFTER:
        return None
    # size 0: never compared for copies.
    return DownloadFile(path, 0, dir_size(path), last, group=PARTIAL)


def _keeper(paths: list[str], by_path: dict[str, DownloadFile]) -> str:
    """Which of several identical files stays: one whose name isn't a second
    copy's ("main.tex", not "main 2.tex", "main copy.tex" or "main (1).tex"),
    then the one downloaded first."""
    def second_copy(p):
        return bool(_SECOND_COPY.search(os.path.splitext(os.path.basename(p))[0]))
    return min(paths, key=lambda p: (second_copy(p), by_path[p].added, p))


def classify(files: list[DownloadFile], apps: dict[str, str] | None = None,
             now: float | None = None) -> list[DownloadFile]:
    """Sort each file into a group, and order the list: the groups that start
    ticked first (biggest first), then everything else, least recently used
    first."""
    now = time.time() if now is None else now
    apps = installed_apps() if apps is None else apps
    by_path = {f.path: f for f in files}

    for f in files:
        if f.name.lower().endswith(PARTIAL_SUFFIXES) and now - f.added > PARTIAL_AFTER:
            f.group = PARTIAL

    # Installers first: two copies of an installed app's installer can both
    # go, and neither may be called "the one that stays".
    for f in files:
        if f.group == OTHER:
            f.app = installer_for(f.name, apps)
            if f.app:
                f.group = INSTALLED

    whole = [(f.path, f.size) for f in files if f.group == OTHER]
    for group in dedup.find_duplicates(whole):
        keep = _keeper(group, by_path)
        for path in group:
            if path != keep:
                by_path[path].group = COPY
                by_path[path].original = keep

    order = {COPY: 0, INSTALLED: 1, PARTIAL: 2, OTHER: 3}
    return sorted(files, key=lambda f: (order[f.group],
                                        -f.on_disk if f.group != OTHER else f.last_seen))


def scan(root: str = DOWNLOADS) -> tuple[list[DownloadFile], int]:
    files, folders = collect(root)
    return classify(files), folders


def quick_count(root: str = DOWNLOADS) -> tuple[int, int]:
    """Loose files directly in `root` and their bytes on disk, without reading
    any attribute: for the hint at the end of `scan`."""
    count = total = 0
    for folder in [root, *sorted_folders(root)]:
        c, t = _quick_count_one(folder)
        count, total = count + c, total + t
    return count, total


def _quick_count_one(root: str) -> tuple[int, int]:
    count = total = 0
    try:
        with os.scandir(root) as it:
            for entry in it:
                if entry.name.startswith("."):
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(st.st_mode):
                    count += 1
                    total += size_on_disk(st)
    except OSError:
        pass
    return count, total


def last_copies(picked: list[DownloadFile], files: list[DownloadFile]) -> list[DownloadFile]:
    """The files in `picked` that are the one that stays of a set of exact
    copies, when every copy of them is picked too: moving all of them leaves
    no copy of the file at all (ticking "all" in the checklist does that)."""
    chosen = {f.path for f in picked}
    copies: dict[str, list[str]] = {}
    for f in files:
        if f.group == COPY and f.original:
            copies.setdefault(f.original, []).append(f.path)
    return [f for f in picked if f.path in copies and all(c in chosen for c in copies[f.path])]


# ---- sorting into folders, and back ----

SORT_FOLDERS = {
    "PDF": "PDFs", "Document": "Documents", "Slides": "Slides",
    "Spreadsheet": "Spreadsheets", "Image": "Images", "Video": "Videos",
    "Audio": "Audio", "Archive": "Archives", "Installer": "Installers",
}
SORT_LOG = os.path.join(STATE_DIR, "downloads-sort.json")
RECENT = 600   # a file changed in the last 10 minutes may still be downloading


def _load_log(log: str | None = None) -> dict:
    try:
        log = log or SORT_LOG
        with open(log) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _same_root(data: dict, root: str) -> bool:
    """True if the log is about `root`. (An empty root must never match:
    realpath("") is the current folder.)"""
    logged = data.get("root")
    return (isinstance(logged, str) and bool(logged)
            and os.path.realpath(logged) == os.path.realpath(root)
            and isinstance(data.get("moves"), list) and isinstance(data.get("folders"), list))


def sorted_folders(root: str, log: str | None = None) -> list[str]:
    """The folders `sort` created in `root` that still exist."""
    data = _load_log(log)
    if not _same_root(data, root):
        return []
    return [f for f in data.get("folders", []) if os.path.isdir(f)]


def _free_name(path: str, taken: set[str]) -> str:
    """`path`, or "name 2.ext", "name 3.ext", … if that's taken."""
    stem, ext = os.path.splitext(path)
    n, candidate = 1, path
    while candidate in taken or os.path.lexists(candidate):
        n += 1
        candidate = f"{stem} {n}{ext}"
    return candidate


def plan_sort(files: list[DownloadFile], root: str,
              now: float | None = None) -> list[tuple[str, str]]:
    """(from, to) for each loose file directly in `root` with a kind to file it
    under. Unfinished downloads, files changed in the last few minutes and
    files of no known kind stay where they are."""
    now = time.time() if now is None else now
    moves, taken = [], set()
    for f in sorted(files, key=lambda f: f.name.lower()):
        if os.path.dirname(f.path) != root or f.group == PARTIAL:
            continue
        folder = SORT_FOLDERS.get(f.kind)
        if not folder:
            continue
        try:
            if now - os.lstat(f.path).st_mtime < RECENT:
                continue
        except OSError:
            continue
        target = _free_name(os.path.join(root, folder, f.name), taken)
        taken.add(target)
        moves.append((f.path, target))
    return moves


def apply_sort(moves: list[tuple[str, str]], root: str,
               log: str | None = None) -> list[tuple[str, str]]:
    """Move the files, never over an existing one, and add each move to the
    log `undo_sort` reads. Returns the moves that happened."""
    log = log or SORT_LOG
    data = _load_log(log)
    if not _same_root(data, root):
        data = {"root": root, "moves": [], "folders": []}
    done = []
    try:
        for src, dst in moves:
            folder = os.path.dirname(dst)
            if not os.path.isdir(folder):
                os.makedirs(folder)
            if folder not in data["folders"]:
                data["folders"].append(folder)
            if os.path.lexists(dst) or not os.path.lexists(src):
                continue
            # Logged before it happens, so a crash or power cut mid-sort can
            # always be undone: a logged move that never happened has no
            # file at `dst`, and undo skips it.
            data["moves"].append([src, dst])
            _save_log(data, log)
            try:
                os.rename(src, dst)
            except OSError:
                data["moves"].pop()
                raise
            done.append((src, dst))
    finally:
        _save_log(data, log)
    return done


def _save_log(data: dict, log: str) -> None:
    """Write the log whole or not at all (a half-written log can't be undone)."""
    os.makedirs(os.path.dirname(log), exist_ok=True)
    tmp = f"{log}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, log)


def undo_sort(log: str | None = None) -> tuple[int, list[str]]:
    """Put every sorted file back where it was. Returns how many moved back,
    and the names of the ones that couldn't (moved or renamed since, or a
    new file took the old name). Empty folders `sort` made are removed."""
    log = log or SORT_LOG
    data = _load_log(log)
    back, stuck = 0, []
    for src, dst in reversed(data.get("moves", [])):
        if not os.path.lexists(dst):
            continue                          # gone since: deleted or moved by you
        if os.path.lexists(src):
            stuck.append(os.path.basename(dst))
            continue
        try:
            os.rename(dst, src)
            back += 1
        except OSError:
            stuck.append(os.path.basename(dst))
    for folder in data.get("folders", []):
        try:
            leftovers = [n for n in os.listdir(folder) if n != ".DS_Store"]
            if not leftovers:
                for junk in os.listdir(folder):
                    os.remove(os.path.join(folder, junk))
                os.rmdir(folder)
        except OSError:
            pass
    if not stuck:
        try:
            os.remove(log)
        except OSError:
            pass
    return back, stuck
