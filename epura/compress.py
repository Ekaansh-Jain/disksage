"""Store files that are only ever read compressed, the way macOS stores its own.

APFS can keep a file compressed on disk and unpack it as it's read. macOS does
this for its own apps. Nothing changes for whatever reads the file: same bytes,
name, permissions and dates. Toolchains, conda, pip packages, editor extensions
and app bundles take 30-55% less space this way, and nothing is deleted.

How one folder's files are compressed:
  1. `ditto --hfsCompression` copies them, compressed, into a hidden folder
     beside them. One ditto per batch of files: one per file is 100x slower.
  2. Each copy is checked. It must be compressed, byte for byte the same as the
     original, and the original must not have changed since it was looked at.
  3. The copy replaces the original with one rename, which is atomic: at every
     moment the path holds either the old file or the new one.

A file is left as it is if it isn't yours (the rename would make it yours), has
other hard links, changed in the last day, or is a kind that's written to
(databases, disk images, logs) or already compressed (archives, media, models).
A folder synced to iCloud Drive is skipped whole: every rewritten file there
would be uploaded again.

A file that's written to later is stored plain again. Run compress again then.
`--undo` stores a folder's files plain again the same way.
"""

from __future__ import annotations

import os
import random
import shutil
import stat
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import ignore
from .models import STATE_DIR
from .safety import in_synced_folder

HOME = os.path.expanduser("~")
COMPRESSED = getattr(stat, "UF_COMPRESSED", 0x20)
TMP_PREFIX = ".epura-compress-"
RECENT_SECONDS = 24 * 3600
MIN_SIZE = 8192             # smaller files never got smaller in trials
BATCH_FILES = 400
BATCH_BYTES = 512 * 1024 * 1024
MIN_FREE = 2 * 1024 ** 3
SAMPLE = 240
WORKERS = 4

# Kinds that are written to while in use: compressing them would be undone
# at the next write, and a database must never be swapped under its app.
WRITTEN = {".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".wal", ".shm", ".ldb",
           ".log", ".lock", ".pid", ".sock", ".journal", ".tmp", ".part", ".crdownload",
           ".img", ".raw", ".dmg", ".iso", ".qcow2", ".vmdk", ".vdi", ".vhd", ".vhdx",
           ".sparseimage", ".asif"}
# Kinds already compressed, or models that don't compress (measured: 2%).
PACKED = {".zip", ".gz", ".tgz", ".bz2", ".xz", ".zst", ".7z", ".rar", ".lz4", ".br",
          ".whl", ".jar", ".aar", ".apk", ".ipa", ".xip", ".pkg", ".conda",
          ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".avif", ".icns",
          ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".mp4", ".mov", ".m4v",
          ".mkv", ".webm", ".avi", ".woff", ".woff2",
          ".gguf", ".safetensors", ".pt", ".pth", ".ckpt", ".onnx", ".npz", ".mlpackage"}
SYSTEM = ("/System", "/usr", "/bin", "/sbin", "/private", "/Library", "/cores", "/dev",
          "/Volumes/Recovery")


@dataclass
class Place:
    path: str
    label: str
    files: int = 0           # files that could be compressed
    bytes: int = 0           # their space on disk
    already: int = 0         # space of files already stored compressed
    saving: int = 0          # estimated
    skipped: list[str] = field(default_factory=list)   # why parts are left out


def _conda_roots() -> list[str]:
    names = ("anaconda3", "miniconda3", "miniforge3", "mambaforge")
    return [os.path.join(base, n) for base in ("/opt", HOME, "/opt/homebrew/Caskroom")
            for n in names]


def default_places() -> list[Place]:
    """Folders of files that are read far more than written, where they exist."""
    h = HOME
    known = [
        (os.path.join(h, ".pyenv/versions"), "pyenv's Pythons"),
        (os.path.join(h, ".local/share/uv/python"), "uv's Pythons"),
        (os.path.join(h, "Library/Python"), "pip --user packages"),
        *[(r, "conda") for r in _conda_roots()],
        (os.path.join(h, ".rustup/toolchains"), "Rust toolchains"),
        (os.path.join(h, ".nvm/versions"), "nvm's Node versions"),
        (os.path.join(h, ".volta/tools"), "Volta's tools"),
        (os.path.join(h, ".sdkman/candidates"), "SDKMAN's JDKs and tools"),
        (os.path.join(h, ".gradle/wrapper/dists"), "Gradle versions"),
        (os.path.join(h, ".platformio/packages"), "PlatformIO toolchains"),
        (os.path.join(h, "Library/Android/sdk"), "Android SDK"),
        (os.path.join(h, ".vscode/extensions"), "VS Code extensions"),
        (os.path.join(h, ".cursor/extensions"), "Cursor extensions"),
        (os.path.join(h, ".windsurf/extensions"), "Windsurf extensions"),
        ("/opt/homebrew/Cellar", "Homebrew packages"),
        ("/usr/local/Cellar", "Homebrew packages"),
        ("/Applications", "Apps"),
        (os.path.join(h, "Applications"), "Apps in your home folder"),
    ]
    seen, out = set(), []
    for path, label in known:
        real = os.path.realpath(path)
        if os.path.isdir(real) and real not in seen:
            seen.add(real)
            out.append(Place(path, label))
    return out


def refuse(path: str) -> str:
    """Why `path` must not be compressed, or "" if it may be."""
    real = os.path.realpath(path)
    if not os.path.isdir(real):
        return "isn't a folder"
    if real == "/" or real == os.path.realpath(HOME):
        return "is too broad: name the folders of tools or apps inside it"
    if any(real == s or real.startswith(s + "/") for s in SYSTEM) \
            and not real.startswith("/private/tmp") and not real.startswith("/private/var/folders"):
        return "belongs to macOS"
    if in_synced_folder(real) or "/Library/Mobile Documents" in real \
            or "/Library/CloudStorage" in real:
        return "is synced to the cloud, which would upload every file again"
    if ignore.is_ignored(path) or ignore.is_ignored(real):
        return "is on your list of exclusions"
    return ""


def running_apps() -> set[str]:
    """Bundles of the apps open right now, e.g. /Applications/Firefox.app."""
    try:
        out = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    apps = set()
    for line in out.splitlines():
        i = line.find(".app/")
        if i > 0:
            apps.add(line[:i + 4])
    return apps


def _wanted(name: str, st: os.stat_result, uid: int, now: float) -> bool:
    if not stat.S_ISREG(st.st_mode) or st.st_size <= MIN_SIZE or st.st_nlink > 1:
        return False
    if st.st_uid != uid or st.st_flags & COMPRESSED:
        return False
    if now - st.st_mtime < RECENT_SECONDS or now - st.st_ctime < RECENT_SECONDS:
        return False
    low = name.lower()
    ext = os.path.splitext(low)[1]
    if ext in WRITTEN or ext in PACKED or low.endswith(("-wal", "-shm", "-journal")):
        return False
    return not name.startswith(TMP_PREFIX)


def walk(root: str, skip_dirs: set[str] = frozenset(), undo: bool = False, *, cleanup=False):
    """Yield (folder, [(name, stat)]) for the files that can be compressed
    (with `undo`: the ones stored compressed), folder by folder."""
    uid, now = os.getuid(), time.time()
    excluded = ignore.is_ignored if ignore.patterns() else lambda path: False
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        files = []
        with it:
            for e in it:
                try:
                    if e.is_symlink() or excluded(e.path):
                        continue
                    if e.is_dir():
                        if e.name.startswith(TMP_PREFIX):
                            if cleanup:
                                _clear_leftover(e.path)
                        elif e.path not in skip_dirs:
                            stack.append(e.path)
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if undo:
                    if (stat.S_ISREG(st.st_mode) and st.st_flags & COMPRESSED
                            and st.st_uid == uid and st.st_nlink == 1):
                        files.append((e.name, st))
                elif _wanted(e.name, st, uid, now):
                    files.append((e.name, st))
        if files and os.access(d, os.W_OK | os.X_OK):
            yield d, files


def _clear_leftover(path: str) -> None:
    """A hidden work folder left by a run that was stopped: it holds only
    copies, as each copy was renamed over its original or not at all."""
    try:
        if time.time() - os.lstat(path).st_mtime > 3600:
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


def _blocks(st) -> int:
    return st.st_blocks * 512


# ---- estimate ----

def measure(place: Place, skip_dirs: set[str] = frozenset(), sample: int = SAMPLE) -> Place:
    """Count what could be compressed, then compress a sample of it (picked in
    proportion to size) into a scratch folder to see how much it saves."""
    files, total = [], 0
    for d, entries in walk(place.path, skip_dirs):
        for name, st in entries:
            files.append((os.path.join(d, name), _blocks(st)))
            total += _blocks(st)
    place.files, place.bytes = len(files), total
    if not files or not total:
        return place
    rng = random.Random(len(files))
    picks = rng.choices(range(len(files)), weights=[b or 1 for _, b in files],
                        k=min(sample, len(files) * 3))
    ratios = {}
    os.makedirs(STATE_DIR, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="compress-sample-", dir=STATE_DIR) as tmp:
        def one(i: int):
            src, size = files[i]
            dst = os.path.join(tmp, f"{i}")
            try:
                subprocess.run(["ditto", "--hfsCompression", src, dst], check=True,
                               capture_output=True, timeout=120)
                new = _blocks(os.lstat(dst))
                os.unlink(dst)
            except (OSError, subprocess.SubprocessError):
                return i, 1.0
            return i, min(1.0, new / size) if size else 1.0
        with ThreadPoolExecutor(8) as pool:
            for i, r in pool.map(one, sorted(set(picks))):
                ratios[i] = r
    mean = sum(ratios[i] for i in picks) / len(picks)
    place.saving = int(total * (1 - mean))
    return place


# ---- compress ----

@dataclass
class Result:
    files: int = 0          # files now stored compressed (or plain, with undo)
    before: int = 0
    after: int = 0
    left: int = 0           # changed while it ran, or the copy didn't match: untouched
    no_gain: int = 0        # wouldn't get smaller: untouched
    errors: list[str] = field(default_factory=list)

    @property
    def saved(self) -> int:
        return self.before - self.after


def _same(a: str, b: str) -> bool:
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                x, y = fa.read(1 << 20), fb.read(1 << 20)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def _keep_dates_and_group(path: str, st) -> None:
    """ditto keeps the modified date but sets the created date to it, and the
    group to the folder's: put both back. Setting the modified date earlier
    than the created date moves the created date with it."""
    try:
        birth = getattr(st, "st_birthtime", 0)
        if birth and birth < st.st_mtime:
            os.utime(path, (st.st_atime, birth), follow_symlinks=False)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns), follow_symlinks=False)
        if os.lstat(path).st_gid != st.st_gid:
            os.chown(path, -1, st.st_gid, follow_symlinks=False)
    except OSError:
        pass


def _batches(entries):
    batch, size = [], 0
    for name, st in entries:
        if batch and (len(batch) >= BATCH_FILES or size + st.st_size > BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append((name, st))
        size += st.st_size
    if batch:
        yield batch


def _do_folder(d: str, entries, undo: bool) -> Result:
    res = Result()
    try:
        dst_st = os.stat(d)
    except OSError:
        return res
    for batch in _batches(entries):
        try:
            tmp = tempfile.mkdtemp(prefix=TMP_PREFIX, dir=d)
        except OSError as e:
            res.errors.append(f"{d}: {e.strerror}")
            return res
        try:
            # `cp -p` writes the bytes plain and keeps mode, dates, flags,
            # ACLs and extended attributes; ditto keeps compression.
            tool = ["cp", "-p"] if undo else ["ditto", "--hfsCompression"]
            subprocess.run([*tool, *[os.path.join(d, n) for n, _ in batch], tmp],
                           check=True, capture_output=True, timeout=3600)
            for name, st in batch:
                orig, copy = os.path.join(d, name), os.path.join(tmp, name)
                try:
                    new = os.lstat(copy)
                    now = os.lstat(orig)
                except OSError:
                    res.left += 1
                    continue
                stored_right = (not new.st_flags & COMPRESSED) if undo \
                    else bool(new.st_flags & COMPRESSED)
                unchanged = (now.st_ino, now.st_size, now.st_mtime_ns) \
                    == (st.st_ino, st.st_size, st.st_mtime_ns)
                if not stored_right or (not undo and _blocks(new) >= _blocks(st)):
                    res.no_gain += 1
                    continue
                if not (unchanged and _same(orig, copy)):
                    res.left += 1
                    continue
                _keep_dates_and_group(copy, st)
                os.replace(copy, orig)
                res.files += 1
                res.before += _blocks(st)
                res.after += _blocks(new)
        except (OSError, subprocess.SubprocessError) as e:
            res.errors.append(f"{d}: {getattr(e, 'strerror', None) or e}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    try:   # the folder's own dates, as they were
        os.utime(d, ns=(dst_st.st_atime_ns, dst_st.st_mtime_ns))
    except OSError:
        pass
    return res


def compress(path: str, skip_dirs: set[str] = frozenset(), undo: bool = False,
             progress=None) -> Result:
    """Compress (or with `undo`, store plain) the files under `path`."""
    res = Result()

    def add(part: Result) -> None:
        res.files += part.files
        res.before += part.before
        res.after += part.after
        res.left += part.left
        res.no_gain += part.no_gain
        res.errors += part.errors

    with ThreadPoolExecutor(WORKERS) as pool:
        futures = []
        for d, entries in walk(path, skip_dirs, undo, cleanup=True):
            futures.append(pool.submit(_do_folder, d, entries, undo))
            if len(futures) > 64:
                add(futures.pop(0).result())
                if progress:
                    progress(res)
        for f in futures:
            add(f.result())
    if progress:
        progress(res)
    return res


def free_space(path: str = HOME) -> int:
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize


def app_skips(place: Place, running: set[str]) -> set[str]:
    """In an Applications folder: leave out apps that are open, and apps that
    aren't yours (Apple's and the App Store's belong to the system)."""
    skips = set()
    if not os.path.basename(place.path.rstrip("/")) == "Applications":
        return skips
    uid = os.getuid()
    try:
        names = sorted(os.listdir(place.path))
    except OSError:
        return skips
    for n in names:
        p = os.path.join(place.path, n)
        if not n.endswith(".app") or os.path.islink(p):
            continue
        if p in running:
            skips.add(p)
            place.skipped.append(f"{n[:-4]} (open now)")
        else:
            try:
                if os.lstat(p).st_uid != uid:
                    skips.add(p)
            except OSError:
                skips.add(p)
    return skips
