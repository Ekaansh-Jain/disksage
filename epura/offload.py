"""Files that are safely in iCloud, and could be only there.

macOS can remove its own copy of an iCloud Drive file and download it again
when you open it ("Remove Download" in Finder). This finds the big ones and
asks macOS to do exactly that. Nothing is deleted: the file keeps its place
and its name.

A file counts only when macOS says it has finished uploading, nobody is
changing it, and you haven't opened it lately. Projects, app packages and
files you marked Keep Downloaded are left alone.
"""

from __future__ import annotations

import ctypes
import os
import time
from dataclasses import dataclass

from . import icloud, ignore, mactrash, safety, xattrs
from .downloads import last_opened
from .scan import FILE_WALK_SKIP, is_dataless, is_package, size_on_disk

HOME = os.path.expanduser("~")
DRIVE = os.path.join(HOME, "Library/Mobile Documents/com~apple~CloudDocs")
LEAST = 50_000_000
QUIET = 30 * 86400
_PINNED = (b"com.apple.fileprovider.pinned", b"com.apple.fileprovider.pinned#PX")


@dataclass
class CloudFile:
    path: str
    size: int
    opened: float


def places() -> list[str]:
    """iCloud Drive, and Desktop and Documents when they're kept there."""
    found = [DRIVE] if os.path.isdir(DRIVE) else []
    for name in ("Desktop", "Documents"):
        path = os.path.join(HOME, name)
        if os.path.isdir(path) and not os.path.islink(path) and safety.in_synced_folder(path):
            found.append(path)
    return found


def _bridge():
    objc, send = mactrash._runtime()
    cls, sel, ident = objc.objc_getClass, objc.sel_registerName, ctypes.c_void_p

    def string(text: str):
        return send(ident, ctypes.c_char_p)(cls(b"NSString"), sel(b"stringWithUTF8String:"),
                                            os.fsencode(text))

    def url(path: str):
        return send(ident, ident)(cls(b"NSURL"), sel(b"fileURLWithPath:"), string(path))

    def value(where, key: str):
        out, error = ident(), ident()
        ok = send(ctypes.c_byte, ident, ident, ident)(
            where, sel(b"getResourceValue:forKey:error:"), ctypes.byref(out), string(key),
            ctypes.byref(error))
        return out if ok and out else None

    def true(where, key: str) -> bool:
        got = value(where, key)
        return bool(got and send(ctypes.c_byte)(got, sel(b"boolValue")))
    return objc, send, sel, cls, url, true


def in_cloud(path: str) -> bool:
    """True only when macOS says iCloud has the whole current file."""
    try:
        objc, _, _, _, url, true = _bridge()
    except OSError:
        return False
    pool = objc.objc_autoreleasePoolPush()
    try:
        where = url(path)
        return bool(where and true(where, "NSURLIsUbiquitousItemKey")
                    and true(where, "NSURLUbiquitousItemIsUploadedKey")
                    and not true(where, "NSURLUbiquitousItemIsUploadingKey")
                    and not true(where, "NSURLUbiquitousItemHasUnresolvedConflictsKey"))
    finally:
        objc.objc_autoreleasePoolPop(pool)


def _big_files(root: str, least: int):
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            continue
        if any(e.name == ".git" for e in entries):
            continue                    # a project: builds would download it all again
        for e in entries:
            if e.name.startswith(".") or e.is_symlink() or is_package(e.name):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name not in FILE_WALK_SKIP and not ignore.is_ignored(e.path):
                        stack.append(e.path)
                    continue
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if size_on_disk(st) >= least and not is_dataless(st):
                yield e.path, st


def find(least: int = LEAST, now: float | None = None, only: set[str] | None = None,
         check=in_cloud) -> list[CloudFile]:
    now = time.time() if now is None else now
    found = []
    with icloud.no_downloads():
        for root in places():
            for path, st in _big_files(root, least):
                if only is not None and path not in only:
                    continue
                used = max(last_opened(path) or 0, st.st_mtime, xattrs.added_time(path) or 0)
                if now - used < QUIET or ignore.is_ignored(path):
                    continue
                if any(xattrs.has(path, name) for name in _PINNED):
                    continue
                if check(path):
                    found.append(CloudFile(path, size_on_disk(st), used))
    return found


def evict(path: str) -> None:
    """Remove this Mac's copy; iCloud keeps the file. Raises OSError with
    macOS's own reason when it won't."""
    if not in_cloud(path):
        raise OSError("iCloud doesn’t have the latest version yet")
    objc, send, sel, cls, url, _ = _bridge()
    pool = objc.objc_autoreleasePoolPush()
    try:
        manager = send(ctypes.c_void_p)(cls(b"NSFileManager"), sel(b"defaultManager"))
        error = ctypes.c_void_p()
        if not send(ctypes.c_byte, ctypes.c_void_p, ctypes.c_void_p)(
                manager, sel(b"evictUbiquitousItemAtURL:error:"), url(path),
                ctypes.byref(error)):
            raise OSError(mactrash._describe(send, sel, error) or "macOS kept its copy")
    finally:
        objc.objc_autoreleasePoolPop(pool)
