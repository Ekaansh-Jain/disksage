"""Deterministic disk scanning — the `du`/`find` layer, in Python.

We don't scan the whole disk blindly. We look where space actually hides:
  - cache/support containers (each child is a candidate),
  - project roots (find node_modules/.venv/build dirs, without descending into
    them),
  - a handful of known heavy singletons.

Only items at or above `min_size` are returned, so the report stays readable.

A ScanProgress object counts files and bytes as we go (for the live display)
and lets the caller stop the walk (Ctrl+C).

Folders are sized one at a time by default. Measured on a warm disk cache,
threads made sizing 3-4x *slower*: the per-file work is Python code, and
Python runs it on one core however many threads wait for it. On a cold cache
(the first scan after a restart) the disk may be the bottleneck instead, and
threads could help there; set EPURA_SCAN_WORKERS=4 to measure it.
"""

from __future__ import annotations

import contextlib
import os
import re
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import ignore, kinds, roots

HOME = os.path.expanduser("~")


def _workers_from_env() -> int:
    try:
        return max(1, min(32, int(os.environ.get("EPURA_SCAN_WORKERS", "1"))))
    except ValueError:
        return 1


# How many folders to size at once (see the module docstring).
SCAN_WORKERS = _workers_from_env()

# macOS <sys/stat.h>: the file's contents live in iCloud / a File Provider, not on
# this disk. Python 3.13+ exposes it as stat.SF_DATALESS.
SF_DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)

# Each immediate child of these is a candidate.
CONTAINER_DIRS = [
    os.path.join(HOME, "Library/Caches"),
    os.path.join(HOME, "Library/Application Support"),
    os.path.join(HOME, "Library/Logs"),
    os.path.join(HOME, ".cache"),
]

# Where developer cruft accumulates. We walk these to find the dirs below.
PROJECT_ROOTS = [
    os.path.join(HOME, d)
    for d in ("Desktop", "Documents", "Developer", "Projects", "projects",
              "code", "Code", "src", "git", "repos", "work", "dev", "Dev",
              "workspace", "Workspace", "workspaces", "Sites", "github", "GitHub",
              "repositories", "source", "go/src")
]


def project_roots() -> list[str]:
    """The usual places that exist here, plus the ones you added (`epura roots`).

    On a case-insensitive disk (the macOS default) ~/Projects answers to
    ~/projects too: keep the name the folder really has."""
    try:
        real_names = set(os.listdir(HOME))
    except OSError:
        real_names = set()
    usual = [r for r in PROJECT_ROOTS if os.path.isdir(r)
             and (os.path.dirname(r) != HOME or os.path.basename(r) in real_names)]
    return once_each([*usual, *(r for r in roots.extra() if os.path.isdir(r))],
                     follow_symlinks=True)

# Directory names that are reclaimable wherever they appear in a project.
CRUFT_DIR_NAMES = {
    "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".turbo", "target", "dist", "build",
    ".next", ".nuxt", ".gradle", ".svelte-kit", ".angular", ".parcel-cache",
    ".dart_tool", ".tox", ".nox", ".build", "Pods", ".terraform",
    # ML leftovers: often big, but they can hold results you can't regenerate,
    # so they're always REVIEW and never pre-ticked (see knowledge.py).
    "wandb", "mlruns", "lightning_logs", ".ipynb_checkpoints",
}

# Files that change when you work on a project. Their newest mtime is a good
# stand-in for "when did I last work on this".
PROJECT_MARKERS = (*(m for m in kinds.MARKERS if m != ".git"), ".git/index", ".git/HEAD")

# Known heavy singletons worth surfacing directly.
SINGLETONS = [
    # Inside app folders that are otherwise kept: the part that downloads again.
    os.path.join(HOME, "Library/Application Support/Spotify/PersistentCache/Update"),
    *(os.path.join(HOME, "Library/Application Support/minecraft", d)
      for d in ("assets", "libraries", "versions", "runtime")),
    *(os.path.join(HOME, "Library/Application Support/PrismLauncher", d)
      for d in ("assets", "libraries", "meta")),
    os.path.join(HOME, "Library/Arduino15/staging"),
    os.path.join(HOME, "Library/Arduino15/packages"),
    os.path.join(HOME, "Library/Developer/Xcode/DerivedData"),
    os.path.join(HOME, "Library/Developer/Xcode/iOS DeviceSupport"),
    os.path.join(HOME, "Library/Developer/Xcode/watchOS DeviceSupport"),
    os.path.join(HOME, "Library/Developer/Xcode/Archives"),
    # (~/.Trash is deliberately not here: it can't be moved into itself, and
    #  `epura clean` offers to empty it at the end instead.)
    os.path.join(HOME, ".m2/repository"),
    os.path.join(HOME, ".gradle/caches"),
    os.path.join(HOME, ".npm/_cacache"),
    os.path.join(HOME, ".npm/_npx"),
    # conda's package cache, wherever the installer put it
    *(os.path.join(HOME, d, "pkgs") for d in (
        "miniconda3", "anaconda3", "miniforge3", "mambaforge",
        "opt/miniconda3", "opt/anaconda3")),
    # local model stores — big, outside the usual cache/support dirs
    os.path.join(HOME, ".lmstudio/models"),
    os.path.join(HOME, ".ollama/models"),
    os.path.join(HOME, ".keras"),
    # other languages' package caches
    os.path.join(HOME, ".cargo/registry"),
    os.path.join(HOME, ".cargo/git"),
    os.path.join(HOME, "go/pkg/mod"),
    os.path.join(HOME, ".pub-cache"),
    os.path.join(HOME, ".bun/install/cache"),
    os.path.join(HOME, ".gradle/wrapper/dists"),
    os.path.join(HOME, "Library/pnpm/store"),
    os.path.join(HOME, ".pnpm-store"),
    os.path.join(HOME, ".yarn/berry/cache"),
    os.path.join(HOME, ".composer/cache"),
    os.path.join(HOME, ".nuget/packages"),
    os.path.join(HOME, ".ivy2/cache"),
    os.path.join(HOME, ".terraform.d/plugin-cache"),
    # Virtual machine images: Vagrant boxes, minikube's downloads
    os.path.join(HOME, ".vagrant.d/boxes"),
    os.path.join(HOME, ".minikube/cache"),
    # Android: emulator disks and the system images they boot from
    os.path.join(HOME, ".android/avd"),
    os.path.join(HOME, "Library/Android/sdk/system-images"),
]

# Folders that hold several separately-reclaimable things. Instead of offering
# the whole folder, each child is its own candidate — e.g. Hugging Face keeps
# models, datasets, a download cache and your login token side by side.
NESTED_CONTAINERS = [
    os.path.join(HOME, ".cache/huggingface"),
]

# Directories never descended into when hunting for big loose files.
FILE_WALK_SKIP = CRUFT_DIR_NAMES | {".git"}

# macOS packages: folders Finder shows as a single file. Their insides are an
# app's data (a Photos library, an app bundle, a Final Cut library, a VM), so we
# never descend into them and the safety floor never lets anything inside go.
PACKAGE_SUFFIXES = (
    ".app", ".bundle", ".framework", ".plugin", ".kext",
    ".photoslibrary", ".photolibrary", ".aplibrary", ".migratedphotolibrary",
    ".fcpbundle", ".imovielibrary", ".logicx", ".band", ".musiclibrary", ".tvlibrary",
    ".lrlibrary", ".xcarchive", ".xcodeproj", ".xcworkspace", ".playground",
    ".pages", ".numbers", ".key", ".rtfd", ".scriv",
    ".sparsebundle", ".pvm", ".vmwarevm", ".utm",
)


# Libraries that macOS guards with a question of its own ("Epura would like to
# access your photos"). Nothing in them can be cleaned, so they're never opened,
# not even to measure them. Kept in step with Scanner.guarded in Scanner.swift.
GUARDED_SUFFIXES = (
    ".photoslibrary", ".photolibrary", ".aplibrary", ".migratedphotolibrary",
    ".musiclibrary", ".tvlibrary",
)
GUARDED_NAMES = {"Photo Booth Library"}
GUARDED_FOLDERS = (
    # The Music and TV apps' own folders: macOS guards all of them, not just the library.
    "/Music/Music", "/Music/iTunes", "/Movies/TV",
    "/Library/Caches/com.apple.Music", "/Library/Caches/com.apple.TV", "/Library/Photos",
    *("/Library/Application Support/" + name
      for name in ("AddressBook", "CallHistoryDB", "CallHistoryTransactions")),
)


def is_guarded(path: str) -> bool:
    path = path.rstrip(os.sep)
    name = os.path.basename(path)
    return (name.lower().endswith(GUARDED_SUFFIXES) or name in GUARDED_NAMES
            or path.endswith(GUARDED_FOLDERS))


def is_package(name_or_path: str) -> bool:
    return name_or_path.rstrip(os.sep).lower().endswith(PACKAGE_SUFFIXES)


def is_package_at(path: str) -> bool:
    """`is_package` for something on disk. ~/Library/Caches/com.example.app is a
    cache named after an app's identifier, not an app: nothing an app needs is
    in it."""
    if not is_package(path):
        return False
    name = os.path.basename(path.rstrip(os.sep)).lower()
    return not (name.endswith(".app") and name.count(".") >= 2 and os.path.isdir(path)
                and not any(os.path.lexists(os.path.join(path, part))
                            for part in ("Contents", "Info.plist")))


MAX_WALK_DEPTH = 6  # don't spelunk forever inside project roots

# Reclaimable sub-folders that hide INSIDE otherwise-keep app folders
# (Application Support/<app>/...). We drill in and surface these separately so
# a big mixed folder isn't reported as one opaque "keep" blob.
BURIED_CACHE_NAMES = {
    "vm_bundles",            # Claude sandbox images
    "Service Worker",        # browser/electron per-site cache
    "Code Cache", "GPUCache", "ShaderCache", "GrShaderCache",
    "Cache", "Cache_Data", "CachedData", "Crashpad",
    "Component Crx Cache", "component_crx_cache",
    "CachedExtensionVSIXs",  # VS Code's copies of extension installers
    # Chrome's on-device AI models (Gemini Nano, the page classifier, OCR)
    "OptGuideOnDeviceModel", "OptGuideOnDeviceClassifierModel", "screen_ai",
}
# A buried folder offered by its parts: a Service Worker folder's Database holds
# sites' registrations (web-app notifications), so only its caches are offered.
BURIED_BY_PARTS = {"Service Worker": ("CacheStorage", "ScriptCache")}
# Where to look for them, and how deep (Chrome nests them under profiles).
DRILL_ROOTS = [os.path.join(HOME, "Library/Application Support")]
DRILL_DEPTH = 5


@dataclass
class Item:
    path: str
    size: int
    kind: str = "dir"          # "dir" | "file" | "duplicate"
    # filled in later by classify.py
    tier: str = "review"
    label: str = ""
    why: str = ""
    source: str = ""
    # filled in by the CLI for project folders
    tracked: int = 0           # files under this path that git tracks (source, not output)
    touched: float = 0.0       # when the project around it was last worked on (Unix time)
    # duplicates only: the identical copy that stays
    original: str = ""
    # kind "command" only: what to run (empty means Docker's own prune)
    command: tuple = ()
    # the app that owns this cache and is open right now ("" if none)
    in_use: str = ""
    # a language version only: the project whose .nvmrc, .python-version, … asks for it
    pinned: str = ""


class ScanProgress:
    """Counts files looked at and bytes counted while a scan runs, for the live
    display, and lets the caller stop all workers at once.

    Workers count locally and add their totals every FLUSH files, so keeping
    count costs almost nothing even across millions of files."""

    FLUSH = 2000

    def __init__(self) -> None:
        self.files = 0
        self.bytes = 0
        self.started = time.monotonic()
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def add(self, files: int, nbytes: int) -> None:
        if files or nbytes:
            with self._lock:
                self.files += files
                self.bytes += nbytes

    def cancel(self) -> None:
        self._stop.set()

    @property
    def cancelled(self) -> bool:
        return self._stop.is_set()

    @property
    def seconds(self) -> float:
        return time.monotonic() - self.started


def size_on_disk(st: os.stat_result) -> int:
    """Bytes a file really occupies.

    st_size is the file's *length*. Sparse files (VM images), cloud placeholders
    and compressed files take far less space on disk, so totals built from
    st_size promise space that deleting will never free."""
    blocks = getattr(st, "st_blocks", None)
    return blocks * 512 if blocks is not None else st.st_size


def is_dataless(st: os.stat_result) -> bool:
    """True for iCloud / Dropbox / OneDrive placeholders whose contents aren't on
    this Mac. Deleting one frees nothing locally, and reading one (to hash it)
    makes macOS download it."""
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)


# Several folders are sized at once, and a hard-linked file can appear in two
# of them; this lock keeps "have we counted this inode yet?" exact.
_seen_lock = threading.Lock()


def _count_once(st: os.stat_result, seen: set[tuple[int, int]]) -> int:
    """Bytes on disk for one file, counting a hard-linked file only the first
    time we meet it (the same bytes can have several names)."""
    if st.st_nlink > 1:
        key = (st.st_dev, st.st_ino)
        with _seen_lock:
            if key in seen:
                return 0
            seen.add(key)
    return size_on_disk(st)


def dir_size(path: str, stop: set[str] | None = None,
             seen: set[tuple[int, int]] | None = None,
             progress: ScanProgress | None = None) -> int:
    """Bytes on disk under path, not following symlinks.

    `stop` is a set of paths NOT to descend into — used so a parent folder
    doesn't double-count bytes that belong to a separately-listed child
    (e.g. Application Support/Claude excludes its own vm_bundles). `path`
    itself may be in it.

    `seen` is shared across one whole scan so a hard-linked file is only
    counted for the first candidate that reaches it.

    `progress` gets running counts, and stops the walk early if cancelled."""
    stop = stop or set()
    seen = set() if seen is None else seen
    if is_guarded(path):
        return 0
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if stat.S_ISLNK(st.st_mode):
        return 0
    if not stat.S_ISDIR(st.st_mode):
        size = _count_once(st, seen)
        if progress:
            progress.add(1, size)
        return size
    total = 0
    pending_files = pending_bytes = 0
    stack = [path]
    while stack:
        if progress and progress.cancelled:
            break
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if entry.path in stop or is_guarded(entry.path):
                                continue  # belongs to a deeper candidate, or off limits
                            stack.append(entry.path)
                        else:
                            size = _count_once(entry.stat(follow_symlinks=False), seen)
                            total += size
                            pending_files += 1
                            pending_bytes += size
                            if progress and pending_files >= ScanProgress.FLUSH:
                                progress.add(pending_files, pending_bytes)
                                pending_files = pending_bytes = 0
                    except OSError:
                        continue
        except OSError:
            continue
    if progress:
        progress.add(pending_files, pending_bytes)
    return total


def once_each(paths, follow_symlinks: bool) -> list[str]:
    """`paths` without the ones that are another name for an earlier one.

    On a case-insensitive disk (the macOS default) ~/Projects and ~/projects
    are the same folder, and a symlink can alias another root. Walking both
    listed every project folder twice and counted its size twice.

    Roots are compared following symlinks (an alias of a root *is* that root);
    candidates are compared without following them, so a symlink is never
    mistaken for the folder it points to."""
    seen: set[tuple[int, int]] = set()
    out = []
    for p in paths:
        try:
            st = os.stat(p) if follow_symlinks else os.lstat(p)
        except OSError:
            continue
        key = (st.st_dev, st.st_ino)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


is_project_output = kinds.is_output


def project_last_touched(cruft_dir: str) -> float:
    """When the project around a cruft folder (its parent) was last worked on,
    as a Unix timestamp; 0.0 if unknown.

    The project files (package.json, .git/index, …) only change when you add a
    dependency or commit, so the files at the top of the project count too: a
    project you edit every day without committing isn't stale."""
    project = os.path.dirname(os.path.realpath(cruft_dir).rstrip(os.sep))
    times = []
    for marker in PROJECT_MARKERS:
        try:
            times.append(os.stat(os.path.join(project, marker)).st_mtime)
        except OSError:
            pass
    try:
        with os.scandir(project) as it:
            for entry in it:
                with contextlib.suppress(OSError):
                    if entry.is_file(follow_symlinks=False):
                        times.append(entry.stat(follow_symlinks=False).st_mtime)
    except OSError:
        pass
    if not times:
        try:
            times.append(os.stat(project).st_mtime)
        except OSError:
            return 0.0
    return max(times)


@dataclass(frozen=True)
class FileInfo:
    path: str
    size: int      # length in bytes: identical files have equal lengths, so group duplicates by this
    on_disk: int   # bytes allocated: what deleting the file frees; show and total this


@dataclass
class ProjectWalk:
    """What one pass over the project folders found."""
    cruft: list[str] = field(default_factory=list)       # node_modules, .venv, build, …
    files: list[FileInfo] = field(default_factory=list)  # big loose files, if asked for
    cloud_only_files: int = 0
    cloud_only_bytes: int = 0
    pins: list[str] = field(default_factory=list)        # .nvmrc, .python-version, …


def _map(fn, items: list, progress: ScanProgress | None = None) -> list:
    """`[fn(x) for x in items]`, on SCAN_WORKERS threads when that's more than
    one. Ctrl+C cancels the other workers instead of waiting for them."""
    if SCAN_WORKERS <= 1 or len(items) < 2:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(max_workers=SCAN_WORKERS) as pool:
        try:
            return list(pool.map(fn, items))
        except BaseException:
            if progress:
                progress.cancel()
            raise


def _walk_project_root(root: str, file_min: int | None, seen: set[tuple[int, int]],
                       progress: ScanProgress | None) -> ProjectWalk:
    found = ProjectWalk()
    base_depth = root.rstrip(os.sep).count(os.sep)
    pending = 0
    for dirpath, dirnames, filenames in os.walk(root):
        if progress and progress.cancelled:
            break
        if dirpath.count(os.sep) - base_depth >= MAX_WALK_DEPTH:
            dirnames[:] = []
            continue
        if dirpath != root and kinds.is_env(dirpath):
            found.cruft.append(dirpath)  # a virtualenv, whatever it's called
            dirnames[:] = []
            continue
        made = kinds.made_here({*dirnames, *filenames})
        descend = []
        for name in dirnames:
            if is_package(name) or name == ".git":
                continue  # an app's data, or git's internals: never ours to judge
            if ignore.is_ignored(os.path.join(dirpath, name)):
                continue  # you asked never to see it
            if name in CRUFT_DIR_NAMES or name in made:
                found.cruft.append(os.path.join(dirpath, name))
                continue  # listed (and sized) as a folder of its own
            descend.append(name)
        dirnames[:] = descend
        found.pins.extend(os.path.join(dirpath, n) for n in filenames if n in PIN_FILES)
        if file_min is None:
            continue
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            pending += 1
            if progress and pending >= ScanProgress.FLUSH:
                progress.add(pending, 0)
                pending = 0
            if not stat.S_ISREG(st.st_mode) or st.st_size < file_min:
                continue  # symlinks, sockets, small files
            if ignore.is_ignored(path):
                continue
            if is_dataless(st):
                found.cloud_only_files += 1
                found.cloud_only_bytes += st.st_size
                continue
            key = (st.st_dev, st.st_ino)
            with _seen_lock:
                if key in seen:
                    continue  # another name for a file we already have
                seen.add(key)
            found.files.append(FileInfo(path, st.st_size, size_on_disk(st)))
    if progress:
        progress.add(pending, 0)
    return found


def walk_projects(roots: list[str], file_min: int | None = None,
                  progress: ScanProgress | None = None) -> ProjectWalk:
    """One pass over the project folders that finds both the cruft folders
    (without descending into them) and, when `file_min` is given, the big loose
    files. Each root is walked in its own thread.

    Never returns the same bytes twice: symlinks are skipped, and only the first
    name of a hard-linked file is kept, so a file can't be offered as a
    "duplicate" of itself. Cloud placeholders are skipped and counted (they free
    nothing, and reading them downloads them)."""
    roots = [r for r in once_each(roots, follow_symlinks=True) if os.path.isdir(r)]
    seen: set[tuple[int, int]] = set()
    parts = _map(lambda r: _walk_project_root(r, file_min, seen, progress), roots, progress)
    out = ProjectWalk()
    for part in parts:
        out.cruft.extend(part.cruft)
        out.files.extend(part.files)
        out.cloud_only_files += part.cloud_only_files
        out.cloud_only_bytes += part.cloud_only_bytes
        out.pins.extend(part.pins)
    # A root you added may sit inside one of the usual ones.
    out.cruft = list(dict.fromkeys(out.cruft))
    out.pins = list(dict.fromkeys(out.pins))
    return out


def _parts(path: str) -> list[str]:
    parts = BURIED_BY_PARTS.get(os.path.basename(path))
    if not parts:
        return [path]
    return [os.path.join(path, p) for p in parts if os.path.isdir(os.path.join(path, p))]


def _drill_one(top: str, base_depth: int) -> list[str]:
    """Buried caches inside one app's folder in Application Support."""
    name = os.path.basename(top)
    if is_package_at(top):
        return []
    if name in BURIED_CACHE_NAMES:
        return _parts(top)
    found = []
    for dirpath, dirnames, _ in os.walk(top):
        if dirpath.count(os.sep) - base_depth >= DRILL_DEPTH:
            dirnames[:] = []
            continue
        for d in list(dirnames):
            if is_package_at(os.path.join(dirpath, d)):
                dirnames.remove(d)
            elif d in BURIED_CACHE_NAMES:
                found.extend(_parts(os.path.join(dirpath, d)))
                dirnames.remove(d)  # don't descend further into it
    return found


def _drill_for_buried() -> list[str]:
    tops: list[tuple[str, int]] = []
    for root in DRILL_ROOTS:
        try:
            names = os.listdir(root)
        except OSError:
            continue
        depth = root.rstrip(os.sep).count(os.sep)
        tops.extend((os.path.join(root, n), depth) for n in names
                    if os.path.isdir(os.path.join(root, n)))
    return [p for part in _map(lambda t: _drill_one(*t), tops) for p in part]


# ---- installed language versions (nvm, pyenv, rustup) ----
# Each version is its own candidate, except the one you use now. Old versions
# are CHECK, never pre-ticked: a project may pin one (.nvmrc, .python-version,
# rust-toolchain.toml), and reinstalling takes a while.

def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _on_path(folder: str) -> bool:
    """True when a version's bin/ folder is on PATH: it's the one in use now."""
    bin_dir = os.path.realpath(os.path.join(folder, "bin"))
    return any(os.path.realpath(p) == bin_dir
               for p in os.environ.get("PATH", "").split(os.pathsep) if p)


def _nvm_versions() -> list[str]:
    root = os.path.join(HOME, ".nvm/versions/node")
    try:
        names = sorted(n for n in os.listdir(root) if n.startswith("v"))
    except OSError:
        return []
    default = _read(os.path.join(HOME, ".nvm/alias/default")).lstrip("v")

    def key(n: str) -> tuple[int, ...]:
        return tuple(int(x) if x.isdigit() else 0 for x in n.lstrip("v").split("."))

    names.sort(key=key)
    keep = set()
    matching = [n for n in names if default and (n.lstrip("v") == default
                                                 or n.lstrip("v").startswith(default + "."))]
    if matching:
        keep.add(matching[-1])           # nvm picks the newest that matches
    elif names:
        keep.add(names[-1])              # lts/*, node, stable: assume the newest
    keep.update(n for n in names if _on_path(os.path.join(root, n)))
    return [os.path.join(root, n) for n in names if n not in keep]


def _pyenv_versions() -> list[str]:
    root = os.path.join(HOME, ".pyenv/versions")
    try:
        names = sorted(n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n)))
    except OSError:
        return []
    keep = set(_read(os.path.join(HOME, ".pyenv/version")).split())
    keep.update(os.environ.get("PYENV_VERSION", "").split(":"))
    keep.update(n for n in names if _on_path(os.path.join(root, n)))
    return [os.path.join(root, n) for n in names if n not in keep]


def _rustup_toolchains() -> list[str]:
    root = os.path.join(HOME, ".rustup/toolchains")
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    settings = _read(os.path.join(HOME, ".rustup/settings.toml"))
    default = ""
    for line in settings.splitlines():
        if line.strip().startswith("default_toolchain"):
            default = line.split("=", 1)[1].strip().strip('"')
    keep = {n for n in names if default and (n == default or n.startswith(default + "-"))}
    if not keep:
        keep = {n for n in names if n.startswith("stable")}
    return [os.path.join(root, n) for n in names if n not in keep]


# Files that say which version a project needs. The first three hold a bare
# version; asdf and mise list "tool version" lines; rust-toolchain may be TOML.
PIN_FILES = {".nvmrc": "node", ".node-version": "node", ".python-version": "python",
             ".tool-versions": "", "rust-toolchain": "rust", "rust-toolchain.toml": "rust"}
_VERSION_DIRS = {"node": os.path.join(HOME, ".nvm/versions/node"),
                 "python": os.path.join(HOME, ".pyenv/versions"),
                 "rust": os.path.join(HOME, ".rustup/toolchains")}
_ASDF_TOOLS = {"nodejs": "node", "node": "node", "python": "python", "rust": "rust"}


def _pins_in(path: str) -> list[tuple[str, str]]:
    """(tool, version) for each version a pin file asks for."""
    name, text = os.path.basename(path), _read(path)
    lines = [x.split("#")[0].strip() for x in text.splitlines()]
    lines = [x for x in lines if x]
    if name == ".tool-versions":
        return [(_ASDF_TOOLS[w[0]], v) for w in map(str.split, lines)
                if w[0] in _ASDF_TOOLS for v in w[1:]]
    if name.startswith("rust-toolchain"):
        channel = re.search(r'''^\s*channel\s*=\s*["\']([^"\']+)''', text, re.MULTILINE)
        if channel:
            return [("rust", channel.group(1))]
        return [("rust", lines[0])] if lines and "[" not in lines[0] else []
    return [(PIN_FILES[name], x) for x in (lines if name == ".python-version" else lines[:1])]


def _installed_for(tool: str, wanted: str) -> list[str]:
    """The installed versions `wanted` picks: "20" is the newest 20.x."""
    root = _VERSION_DIRS[tool]
    try:
        names = os.listdir(root)
    except OSError:
        return []
    if tool == "rust":      # a toolchain's folder adds the Mac's architecture
        return [os.path.join(root, n) for n in names
                if n == wanted or n.startswith(wanted + "-")]
    if tool == "node":
        for _ in range(2):  # nvm's alias lts/* names another alias, lts/iron
            if wanted.startswith("lts/"):
                wanted = _read(os.path.join(HOME, ".nvm/alias", wanted))
    newest = tool == "node" and wanted in ("node", "stable")
    wanted = wanted.lstrip("v")
    if not wanted:
        return []
    match = [n for n in names if newest or n.lstrip("v") == wanted
             or n.lstrip("v").startswith(wanted + ".")]
    match.sort(key=lambda n: [int(x) if x.isdigit() else 0 for x in n.lstrip("v").split(".")])
    return [os.path.join(root, match[-1])] if match else []


def pinned_versions(pins: list[str]) -> dict[str, str]:
    """{installed version's folder: the project that asks for it}."""
    out: dict[str, str] = {}
    for path in pins:
        for tool, wanted in _pins_in(path):
            for folder in _installed_for(tool, wanted):
                out.setdefault(folder, os.path.dirname(path))
    return out


def _python_of(env: str) -> list[str]:
    """Where the Python a virtualenv runs on is: what its pyvenv.cfg says, and
    where its own link leads."""
    found = [os.path.realpath(os.path.join(env, "bin", "python"))]
    for line in _read(os.path.join(env, "pyvenv.cfg")).splitlines():
        key, _, value = line.partition("=")
        if key.strip() in ("home", "executable", "base-prefix") and value.strip():
            found.append(value.strip())
    return found


def used_versions(envs: list[str]) -> dict[str, str]:
    """{installed Python's folder: the project whose virtualenv runs on it}.
    Without that Python the virtualenv doesn't start."""
    out: dict[str, str] = {}
    versions = {v: os.path.realpath(v) + os.sep for v in _pyenv_versions()}
    for env in envs if versions else []:
        spots = _python_of(env)
        for folder, real in versions.items():
            if any(s.startswith((real, folder + os.sep)) for s in spots):
                own = os.path.basename(os.path.dirname(env)) in ("venvs", "envs", "tools")
                out.setdefault(folder, env if own else os.path.dirname(env))
    return out


def old_language_versions() -> list[str]:
    """Installed Node, Python and Rust versions other than the ones in use."""
    return _nvm_versions() + _pyenv_versions() + _rustup_toolchains()


def collect_candidates(root: str | None = None, cruft: list[str] | None = None) -> list[str]:
    """Every folder worth sizing. Pass `cruft` from an earlier walk_projects()
    call to avoid walking the project folders a second time."""
    if cruft is None:
        cruft = walk_projects([root] if root else project_roots()).cruft

    # Custom-root mode: just this folder's cruft dirs (node_modules, .venv,
    # build, …). Big loose files and duplicates inside it are surfaced
    # separately by the file scan, so we deliberately do NOT list every
    # subfolder as a blob — that would double-count the files within them.
    if root:
        return once_each(sorted(p for p in set(cruft) if not ignore.is_ignored(p)),
                          follow_symlinks=False)

    paths: set[str] = set()

    for container in CONTAINER_DIRS:
        if os.path.isdir(container):
            try:
                for name in os.listdir(container):
                    paths.add(os.path.join(container, name))
            except OSError:
                pass

    for nested in NESTED_CONTAINERS:
        if nested in paths and os.path.isdir(nested):
            paths.discard(nested)
            try:
                for name in os.listdir(nested):
                    paths.add(os.path.join(nested, name))
            except OSError:
                pass

    paths.update(cruft)
    paths.update(_drill_for_buried())

    for s in SINGLETONS:
        if os.path.exists(s):
            paths.add(s)

    paths.update(old_language_versions())

    return once_each(sorted(p for p in paths if not ignore.is_ignored(p)),
                      follow_symlinks=False)


def scan_dirs(min_size: int = 20 * 1024 * 1024, root: str | None = None,
              cruft: list[str] | None = None,
              progress: ScanProgress | None = None,
              only: set[str] | None = None, measure=None,
              shared: dict[str, int] | None = None) -> list[Item]:
    """Return directory candidates >= min_size, largest first.

    `only` sizes just those folders (and candidates inside them), to check a
    few again without a whole scan. `measure(paths, stop, progress)` may size
    them faster than Python can, or return None to leave it to dir_size. What
    it left out of a size, because files elsewhere share it, is in `shared`: a
    big folder is still worth listing when little of it is its own.

    Sizes are NON-OVERLAPPING: when one candidate lives inside another, the
    parent's size excludes the child, so the same bytes are never counted
    twice and every folder shows its own reclaimable weight. Sizes are bytes
    on disk, and a hard-linked file counts once across the whole scan."""
    candidates = collect_candidates(root, cruft=cruft)
    stop = set(candidates)  # no folder descends into another candidate
    seen: set[tuple[int, int]] = set()

    if only is not None:
        candidates = [p for p in candidates
                      if p in only or any(p.startswith(o + os.sep) for o in only)]
    sizes = measure(candidates, stop, progress) if measure and candidates else None
    if sizes is None:
        sizes = _map(lambda p: dir_size(p, stop=stop, seen=seen, progress=progress),
                     candidates, progress)

    # A cache you reviewed may have shrunk since; it's still the one you picked.
    items = [Item(path=p, size=s, kind="dir")
             for p, s in zip(candidates, sizes, strict=True)
             if s + (shared or {}).get(p, 0) >= min_size or (only and p in only)]
    items.sort(key=lambda i: i.size, reverse=True)
    return items


def collect_files(file_min: int, roots: list[str] | None = None,
                  stats: dict | None = None) -> list[FileInfo]:
    """All regular files >= file_min bytes inside the given roots (default:
    project roots), skipping cruft/.git dirs (already accounted for as
    directories). See walk_projects(); pass a `stats` dict to get how many
    cloud-only files were skipped."""
    walk = walk_projects(roots if roots is not None else project_roots(), file_min=file_min)
    if stats is not None:
        stats["cloud_only_files"] = stats.get("cloud_only_files", 0) + walk.cloud_only_files
        stats["cloud_only_bytes"] = stats.get("cloud_only_bytes", 0) + walk.cloud_only_bytes
    return walk.files


# Backwards-compatible alias.
def scan(min_size: int = 20 * 1024 * 1024) -> list[Item]:
    return scan_dirs(min_size)
