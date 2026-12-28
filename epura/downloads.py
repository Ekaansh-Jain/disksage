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

import contextlib
import ctypes
import errno
import json
import os
import plistlib
import re
import stat
import struct
import sys
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from . import dedup, rules, xattrs
from .models import STATE_DIR
from .scan import dir_size, is_dataless, is_package, size_on_disk

HOME = os.path.expanduser("~")
DOWNLOADS = os.path.join(HOME, "Downloads")

# Downloads still in progress, or abandoned: Chrome, Firefox and others.
PARTIAL_SUFFIXES = (".crdownload", ".part", ".partial", ".opdownload")
# Other programs' names for the same. Only sorting looks at these: they may be
# paused, so they're never offered for removal.
PAUSED_SUFFIXES = (".aria2", ".!ut", ".!qb", ".bc!", ".fdmdownload", ".xltd", ".dtapart",
                   ".ytdl", ".download", ".tmp")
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
    "Archive": {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst"},
    "Installer": {".dmg", ".pkg", ".mpkg", ".exe", ".msi", ".iso"},
    "Web page": {".html", ".htm", ".xhtml", ".mhtml", ".mht", ".webarchive", ".webloc", ".url"},
    "Code": {".py", ".ipynb", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".json", ".jsonl", ".xml",
             ".yaml", ".yml", ".toml", ".css", ".scss", ".sql", ".sh", ".zsh", ".command", ".tex",
             ".bib", ".sty", ".cls", ".c", ".h", ".cpp", ".hpp", ".cs", ".java", ".kt", ".go",
             ".rs", ".swift", ".rb", ".php", ".r", ".lua", ".dart", ".vue", ".patch", ".diff"},
    "Book": {".epub", ".mobi", ".azw3"},
    "Font": {".ttf", ".otf", ".ttc", ".woff", ".woff2"},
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
    hosts: tuple[str, ...] = ()  # every site macOS noted: the file's own and the page's
    group: str = OTHER
    original: str = ""           # copies only: the identical file that stays
    app: str = ""                # installers only: the installed app it matches
    changed: float = 0.0         # last written to: a slow download may have started days ago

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


def origins(path: str) -> list[str]:
    """Every site macOS noted for a download: where the file itself was (often
    a delivery network) and the page it was on."""
    raw = xattrs.read(path, b"com.apple.metadata:kMDItemWhereFroms")
    if not raw:
        return []
    try:
        urls = plistlib.loads(raw)
    except Exception:
        return []
    hosts = []
    for url in urls if isinstance(urls, list) else []:
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            try:
                host = (urlparse(url).hostname or "").removeprefix("www.")
            except ValueError:             # "http://[broken"
                continue
            if host and host not in hosts:
                hosts.append(host)
    return hosts


def origin_site(path: str) -> str:
    """The site a file was downloaded from (host name only), or ''."""
    hosts = origins(path)
    return short_site(hosts[0]) if hosts else ""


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


# What an installer's name adds to the app's own: which Mac, which version.
_INSTALLER_WORDS = {
    "mac", "macos", "macosx", "osx", "os", "darwin", "apple", "silicon", "intel", "arm", "aarch",
    "amd", "x", "m", "chip", "bit", "universal", "installer", "install", "setup", "desktop", "app",
    "full", "latest", "stable", "release", "final", "public", "production", "prod", "version",
    "ver", "v", "build", "for", "signed", "notarized", "dmg", "pkg", "en", "us", "gb", "intl",
}


def _rest(stem: str, key: str) -> str | None:
    """What follows an app's name in a file's name, or None if it isn't there."""
    left = len(key)
    for at, ch in enumerate(stem):
        if not left:
            return stem[at:]
        left -= bool(_norm(ch))
    return "" if not left else None


def installer_for(name: str, apps: dict[str, str]) -> str:
    """The installed app an installer's file name belongs to, or ''.
    Docker.dmg → Docker, googlechrome.dmg → Google Chrome,
    Cursor-darwin-arm64.dmg → Cursor. Only a version or a kind of Mac may
    follow the name: ZoomInfo.dmg isn't Zoom's, docker-machine.pkg isn't Docker's."""
    stem, ext = os.path.splitext(name)
    if ext.lower() not in INSTALLER_SUFFIXES:
        return ""
    stem = _COPY_NAME.sub("", stem)
    best = ""
    for key, app in apps.items():
        if not _norm(stem).startswith(key) or len(key) <= len(_norm(best)):
            continue
        # InstallerFull is two words, and so is macOS14.
        words = re.sub(r"([a-z])([A-Z])", r"\1 \2", _rest(stem, key) or "")
        if {w.lower() for w in re.findall(r"[^\W\d_]+", words)} <= _INSTALLER_WORDS:
            best = app
    return best


def _version(text: str) -> tuple[int, ...]:
    """The version in a file's name. "Firefox 151" has one too, but the 64 of
    arm64 or x86_64 isn't one, and neither is a second copy's (2)."""
    if found := re.search(r"\d+(?:\.\d+)+", text):
        return tuple(int(n) for n in found.group().split("."))
    text = _COPY_NAME.sub("", os.path.splitext(text)[0])
    alone = [int(n) for n in re.findall(r"(?:^|[ _-])v?(\d{1,4})(?=$|[ _-])", text)]
    return next(((n,) for n in alone if n not in (32, 64, 86)), ())


def installed_version(app: str, folders=APP_FOLDERS) -> str:
    """The version of an installed app, or ''."""
    for folder in folders:
        try:
            with open(os.path.join(folder, app + ".app", "Contents/Info.plist"), "rb") as fh:
                return str(plistlib.load(fh).get("CFBundleShortVersionString") or "")
        except Exception:
            continue
    return ""


def _is_update(name: str, app: str, version: str) -> bool:
    """True when the installer is for a newer version than the one installed:
    you may not have run it yet."""
    new, old = _version((_rest(name, _norm(app)) or "")), _version(version)
    return bool(new and old) and new > old + (0,) * (len(new) - len(old))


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
            entries.extend(os.scandir(folder))   # files epura filed away still count
        except OSError:
            pass
    for entry in entries:
        if entry.name.startswith("."):
            continue                       # .DS_Store, .localized, hidden files
        if entry.path in sorted_into or any(
                f.startswith(entry.path + os.sep) for f in sorted_into):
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
        hosts = tuple(origins(entry.path))
        files.append(DownloadFile(entry.path, st.st_size, size_on_disk(st), added,
                                  last_opened(entry.path), short_site(hosts[0]) if hosts else "",
                                  hosts, changed=st.st_mtime))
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
             now: float | None = None, version_of=None) -> list[DownloadFile]:
    """Sort each file into a group, and order the list: the groups that start
    ticked first (biggest first), then everything else, least recently used
    first."""
    now = time.time() if now is None else now
    if apps is None:
        apps, version_of = installed_apps(), version_of or installed_version
    by_path = {f.path: f for f in files}

    for f in files:
        if f.name.lower().endswith(PARTIAL_SUFFIXES) and now - max(f.added, f.changed) > PARTIAL_AFTER:
            f.group = PARTIAL

    # Installers first: two copies of an installed app's installer can both
    # go, and neither may be called "the one that stays".
    for f in files:
        if f.group == OTHER:
            f.app = installer_for(f.name, apps)
            if f.app and version_of and _is_update(f.name, f.app, version_of(f.app)):
                f.app = ""
            if f.app:
                f.group = INSTALLED

    whole = [(f.path, f.size) for f in files if f.group == OTHER]
    for group in dedup.find_duplicates(whole):
        keep = _keeper(group, by_path)
        for path in group:
            if path != keep:
                by_path[path].group = COPY
                by_path[path].original = keep
                by_path[path].on_disk = xattrs.frees(path, by_path[path].on_disk)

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
    "Web page": "Web Pages", "Code": "Code", "Book": "Books", "Font": "Fonts",
    "File": "Other",             # everything else, so nothing is left lying about
}
SORT_LOG = os.path.join(STATE_DIR, "downloads-sort.json")
RECENT = 600   # a file changed in the last 10 minutes may still be downloading


MOST = 4000    # moves remembered; the oldest are forgotten first
FORGET = 90 * 86400   # a file you moved on yourself is forgotten after this


@contextlib.contextmanager
def _alone(log: str):
    """One process at a time: the window and the automatic run share the log."""
    import fcntl
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log + ".lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def _load_log(log: str | None = None) -> dict:
    try:
        log = log or SORT_LOG
        with open(log) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _usable(data: dict) -> bool:
    return (isinstance(data.get("root"), str) and bool(data["root"])
            and isinstance(data.get("moves"), list) and isinstance(data.get("folders"), list))


def _book(data: dict, root: str | None) -> dict:
    """The part of the log about `root` (the one sorted last when None), ready
    to add to. Sorting another folder keeps the first one's moves under
    "others", so both can still be undone. Logs from before Epura 3 have only
    root, moves and folders; those keys keep their meaning."""
    if _usable(data) and (root is None or os.path.realpath(data["root"])
                          == os.path.realpath(root)):
        found = data
    elif root is None:
        return {}
    else:
        others = data.get("others") if isinstance(data.get("others"), dict) else {}
        found = next((dict(v) for v in others.values() if isinstance(v, dict) and _usable(v)
                      and os.path.realpath(v["root"]) == os.path.realpath(root)),
                     {"root": root, "moves": [], "folders": [], "made": []})
        rest = {k: v for k, v in others.items() if k != found["root"]}
        if _usable(data):
            rest[data["root"]] = {k: v for k, v in data.items() if k != "others"}
        found["others"] = rest
    found["moves"] = [m[:2] for m in found["moves"] if isinstance(m, list) and len(m) >= 2
                      and all(isinstance(p, str) for p in m[:2])]
    found["folders"] = [f for f in found["folders"] if isinstance(f, str)]
    # Before "made", every folder in the log was taken for one sort created.
    made = found.get("made")
    found["made"] = ([f for f in made if isinstance(f, str)] if isinstance(made, list)
                     else list(found["folders"]))
    for key in ("about", "kept"):
        if not isinstance(found.get(key), dict):
            found[key] = {}
    return found


def sorted_folders(root: str, log: str | None = None) -> list[str]:
    """The folders inside `root` that sorting files things in."""
    data = _book(_load_log(log), root)
    inside = root.rstrip(os.sep) + os.sep
    return [f for f in data.get("folders", []) if f.startswith(inside)
            and os.path.isdir(f) and not os.path.islink(f)]


def _free_name(path: str, taken: set[str]) -> str:
    """`path`, or "name 2.ext", "name 3.ext", … if that's taken."""
    stem, ext = os.path.splitext(path)
    n, candidate = 1, path
    while rules.plain(candidate) in taken or os.path.lexists(candidate):
        n += 1
        candidate = f"{stem} {n}{ext}"
    return candidate


def still_arriving(f: DownloadFile, now: float, quiet: float = RECENT) -> bool:
    """A download that isn't finished: by its name, by the unfinished half a
    browser keeps beside it, or because it changed in the last few minutes."""
    if f.group == PARTIAL or f.name.lower().endswith((*PARTIAL_SUFFIXES, *PAUSED_SUFFIXES)):
        return True
    if any(os.path.lexists(f.path + s) for s in (*PARTIAL_SUFFIXES, *PAUSED_SUFFIXES)):
        return True
    try:
        return now - os.lstat(f.path).st_mtime < quiet
    except OSError:
        return True


def plan_sort(files: list[DownloadFile], root: str, now: float | None = None,
              book: rules.Book | None = None, quiet: float = RECENT) -> list[tuple[str, str]]:
    """(from, to) for each loose file directly in `root`: where your rules say,
    or else the folder for its kind. Unfinished downloads, files changed in the
    last few minutes and kinds you've switched off stay where they are."""
    now = time.time() if now is None else now
    book = rules.load() if book is None else book
    moves, taken, folders = [], set(), {}
    for f in sorted(files, key=lambda f: f.name.lower()):
        if os.path.dirname(f.path) != root or still_arriving(f, now, quiet):
            continue
        name = book.folder_for(f, SORT_FOLDERS)
        if not name:
            continue
        if name not in folders:
            folders[name] = rules.target(name, root)
        folder = folders[name]
        if _in_the_way(folder, root):
            continue
        target = _free_name(os.path.join(folder, f.name), taken)
        taken.add(rules.plain(target))
        moves.append((f.path, target))
    return moves


def _in_the_way(folder: str, root: str) -> bool:
    """True when something that isn't an ordinary folder has the folder's name:
    a file called "PDFs", or a link that leads somewhere else."""
    path = folder
    while path not in (root, os.sep, HOME, ""):
        if os.path.islink(path) or (os.path.lexists(path) and not os.path.isdir(path)):
            return True
        path = os.path.dirname(path)
    return False


def _move(src: str, dst: str) -> None:
    """Rename, and never onto an existing file, even one that appeared a moment
    ago: macOS checks and moves in one step."""
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.renamex_np(os.fsencode(src), os.fsencode(dst), 0x4) == 0:   # RENAME_EXCL
            return
        code = ctypes.get_errno()
        if code not in (errno.ENOTSUP, errno.EINVAL):
            why = "that folder is on another disk" if code == errno.EXDEV else os.strerror(code)
            raise OSError(code, why, src, None, dst)
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), src, None, dst)
    os.rename(src, dst)


def apply_sort(moves: list[tuple[str, str]], root: str, log: str | None = None, *,
               auto: bool = False, batch: str = "", problems: list[str] | None = None,
               step=None) -> list[tuple[str, str]]:
    """Move the files, never over an existing one, and add each move to the
    log `put_back` reads. Returns the moves that happened. With `problems`,
    one file that can't move doesn't stop the others. `step` hears of each."""
    log = log or SORT_LOG
    done: list[tuple[str, str]] = []
    with _alone(log):
        data = _book(_load_log(log), root)
        _forget(data)
        before, about = list(data["moves"]), dict(data["about"])
        going, when = [], time.time()
        for src, dst in moves:
            if os.path.lexists(dst) or not os.path.lexists(src):
                continue
            going.append((src, dst))
            data["about"][dst] = {"when": when, "auto": auto, "batch": batch}
        # Logged before anything moves, all at once: a crash or power cut
        # mid-sort can always be undone, because a logged move that never
        # happened has no file at `dst`, and putting back skips it.
        new = {dst for _, dst in going}
        data["moves"] = [m for m in before if m[1] not in new] + [list(m) for m in going]
        try:
            _make_folders(data, {os.path.dirname(dst) for _, dst in going}, problems)
            _save_log(data, log)
            for src, dst in going:
                try:
                    _move(src, dst)
                    done.append((src, dst))
                except OSError as exc:
                    if problems is None:
                        raise
                    problems.append(f"{os.path.basename(src)}: {exc.strerror or exc}")
                if step:
                    step(os.path.basename(src))
        finally:
            moved = {dst for _, dst in done}
            data["moves"] = [m for m in before if m[1] not in moved] + [list(m) for m in done]
            data["about"] = {k: v for k, v in data["about"].items() if k in moved} | {
                k: v for k, v in about.items() if k not in moved}
            _save_log(data, log)
    return done


def _make_folders(data: dict, folders: set[str], problems: list[str] | None) -> None:
    """Make what's missing, and remember which ones are ours to remove again."""
    for folder in sorted(folders):
        missing, up = [], folder
        while not os.path.isdir(up) and up != os.path.dirname(up):
            missing.append(up)
            up = os.path.dirname(up)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            if problems is None:
                raise
            continue                       # each file that was going there says why
        data["made"].extend(f for f in reversed(missing) if f not in data["made"])
        if folder not in data["folders"]:
            data["folders"].append(folder)


def _forget(data: dict) -> None:
    """Drop what can't be put back any more, so the log can't grow for ever."""
    now, about = time.time(), data["about"]
    data["moves"] = [m for m in data["moves"] if os.path.lexists(m[1])
                     or now - about.get(m[1], {}).get("when", 0) < FORGET][-MOST:]
    left = {m[1] for m in data["moves"]}
    data["about"] = {k: v for k, v in about.items() if k in left}
    data["kept"] = {p: ino for p, ino in data["kept"].items() if _inode(p) == ino}


def _inode(path: str) -> int:
    try:
        return os.lstat(path).st_ino
    except OSError:
        return 0


def _save_log(data: dict, log: str) -> None:
    """Write the log whole or not at all (a half-written log can't be undone)."""
    os.makedirs(os.path.dirname(log), exist_ok=True)
    tmp = f"{log}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh:
        fh.write(json.dumps(data))       # not dump(): that one is ten times slower
    os.replace(tmp, log)


@dataclass
class Move:
    """One sorted file, for listing and putting back."""
    src: str
    dst: str
    when: float = 0.0       # 0: sorted before Epura kept dates
    auto: bool = False
    batch: str = ""

    @property
    def here(self) -> bool:
        return os.path.lexists(self.dst)


def sorted_moves(root: str | None = None, log: str | None = None) -> list[Move]:
    """Every sorted file epura remembers, newest first."""
    data = _book(_load_log(log), root)
    about = data.get("about", {})
    moves = [Move(src, dst, float(about.get(dst, {}).get("when", 0) or 0),
                  bool(about.get(dst, {}).get("auto")), str(about.get(dst, {}).get("batch", "")))
             for src, dst in data.get("moves", [])]
    return sorted(reversed(moves), key=lambda m: -m.when)


def kept_loose(root: str, log: str | None = None) -> set[str]:
    """Files you put back yourself. Automatic sorting leaves them alone."""
    kept = _book(_load_log(log), root).get("kept", {})
    return {p for p, ino in kept.items() if _inode(p) == ino}


def put_back(chosen: set[str] | None = None, root: str | None = None, log: str | None = None,
             remember: bool = False, step=None) -> tuple[int, list[str]]:
    """Put sorted files (named by where they are now; all of them when None)
    back where they were. Returns how many moved back and the names of the ones
    that couldn't. A file whose old name is taken comes back as "name 2".
    Folders sort made are removed once empty; nothing is ever deleted.

    With `remember`, automatic sorting won't move these files again."""
    log = log or SORT_LOG
    if not os.path.exists(log):
        return 0, []
    with _alone(log):
        data = _book(_load_log(log), root)
        if not data:
            return 0, []
        back, stuck, left = 0, [], []
        for src, dst in reversed(data["moves"]):
            if chosen is not None and dst not in chosen:
                left.append([src, dst])
                continue
            if not os.path.lexists(dst):
                data["about"].pop(dst, None)
                continue                      # gone since: deleted or moved by you
            try:
                home = _free_name(src, set())
                _move(dst, home)
            except OSError:
                stuck.append(os.path.basename(dst))
                left.append([src, dst])
                continue
            back += 1
            if step:
                step(os.path.basename(dst))
            data["about"].pop(dst, None)
            if remember:
                data["kept"][home] = _inode(home)
        data["moves"] = left[::-1]
        for folder in sorted(data["made"], key=len, reverse=True):
            _remove_if_empty(folder)
        used = {os.path.dirname(dst) for _, dst in data["moves"]}
        data["made"] = [f for f in data["made"] if os.path.isdir(f)]
        data["folders"] = [f for f in data["folders"] if os.path.isdir(f) or f in used]
        if data["moves"] or data["kept"] or data.get("others"):
            _save_log(data, log)
        else:
            with contextlib.suppress(OSError):
                os.remove(log)
    return back, stuck


def _remove_if_empty(folder: str) -> None:
    try:
        names = os.listdir(folder)
        if os.path.islink(folder) or any(n not in (".DS_Store", ".localized") for n in names):
            return
        for junk in names:
            os.remove(os.path.join(folder, junk))
        os.rmdir(folder)
    except OSError:
        pass


def undo_sort(log: str | None = None) -> tuple[int, list[str]]:
    """Put every sorted file back where it was."""
    return put_back(log=log)


def suggest(files: list[DownloadFile], book: rules.Book, least: int = 5) -> tuple[str, int]:
    """A site enough of your downloads came from to deserve its own folder, and
    how many did. ("", 0) when there's none, or a rule already covers it."""
    counts: dict[str, int] = {}
    for f in files:
        if any(r.by == "site" and r.fits(f) for r in book.rules):
            continue
        # The page you were on, when macOS noted it: the file itself often
        # comes from a delivery network nobody has heard of.
        if f.hosts and not re.fullmatch(r"[\d.:]+|localhost", f.hosts[-1]):
            counts[f.hosts[-1]] = counts.get(f.hosts[-1], 0) + 1
    turned_down = {rules.plain(s) for s in book.no_thanks}
    best = max((h for h in counts if rules.plain(h) not in turned_down),
               key=lambda h: (counts[h], h), default="")
    return (best, counts[best]) if best and counts[best] >= least else ("", 0)
