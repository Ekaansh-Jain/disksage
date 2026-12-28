"""Reading macOS extended attributes, with the standard library only.

Python's os.getxattr exists on Linux only, so this calls getxattr(2) through
ctypes. Every function returns None (or False) off macOS or on any error.
"""

from __future__ import annotations

import os
import stat
import struct
import sys

_XATTR_NOFOLLOW = 0x0001
_libc = None


def _getxattr():
    global _libc
    if _libc is None:
        import ctypes
        import ctypes.util
        _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        _libc.getxattr.restype = ctypes.c_ssize_t
        _libc.getxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p,
                                   ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
    return _libc.getxattr


def has(path: str, name: bytes) -> bool:
    """True if `path` carries the attribute `name` (not following symlinks)."""
    if sys.platform != "darwin":
        return False
    try:
        return _getxattr()(os.fsencode(path), name, None, 0, 0, _XATTR_NOFOLLOW) >= 0
    except (OSError, AttributeError):
        return False


def read(path: str, name: bytes, limit: int = 64 * 1024) -> bytes | None:
    """The attribute's value, or None if it's missing or bigger than `limit`."""
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        get = _getxattr()
        size = get(os.fsencode(path), name, None, 0, 0, _XATTR_NOFOLLOW)
        if size < 0 or size > limit:
            return None
        buf = ctypes.create_string_buffer(max(size, 1))
        got = get(os.fsencode(path), name, buf, size, 0, _XATTR_NOFOLLOW)
        return buf.raw[:got] if got >= 0 else None
    except (OSError, AttributeError, ValueError):
        return None


# ---- APFS clone information (getattrlist) ----

_FSOPT_NOFOLLOW = 0x1
_FSOPT_ATTR_CMN_EXTENDED = 0x20
_ATTR_CMNEXT_PRIVATESIZE = 0x8     # bytes only this file uses (not shared by clones)
_ATTR_CMNEXT_CLONEID = 0x100       # the same for a file and its clones
_ATTR_CMNEXT_CLONE_REFCNT = 0x1000  # how many files share its bytes
_ATTR_CMN_ADDEDTIME = 0x10000000   # when the file arrived in its folder
_getattrlist = None


def _attrs(path: str, common: int, extended: int, options: int) -> bytes | None:
    """getattrlist(2)'s answer for one path, or None."""
    global _getattrlist
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        if _getattrlist is None:
            import ctypes.util

            class _AttrList(ctypes.Structure):
                _fields_ = [("bitmapcount", ctypes.c_ushort), ("reserved", ctypes.c_uint16),
                            ("commonattr", ctypes.c_uint32), ("volattr", ctypes.c_uint32),
                            ("dirattr", ctypes.c_uint32), ("fileattr", ctypes.c_uint32),
                            ("forkattr", ctypes.c_uint32)]
            libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
            _getattrlist = (libc.getattrlist, _AttrList)
        call, attr_list = _getattrlist
        request = attr_list(5, 0, common, 0, 0, 0, extended)
        buf = ctypes.create_string_buffer(32)
        ok = call(os.fsencode(path), ctypes.byref(request), buf, 32, _FSOPT_NOFOLLOW | options)
        return buf.raw if ok == 0 else None
    except (OSError, AttributeError, ValueError):
        return None


def added_time(path: str) -> float | None:
    """When a file arrived in the folder it's in (Finder's "Date Added"). A file
    made years ago and dropped in today arrived today."""
    raw = _attrs(path, _ATTR_CMN_ADDEDTIME, 0, 0)
    if raw is None:
        return None
    length, seconds, nanos = struct.unpack_from("<Iqq", raw)
    return seconds + nanos / 1e9 if length >= 20 and seconds > 0 else None


def frees(path: str, size: int) -> int:
    """What removing one file gives back: `size`, its space on disk, unless
    other files share its bytes (APFS clones). A copy that was changed since
    only shares the rest, and macOS no longer counts who with."""
    raw = _attrs(path, 0, _ATTR_CMNEXT_PRIVATESIZE | _ATTR_CMNEXT_CLONE_REFCNT,
                 _FSOPT_ATTR_CMN_EXTENDED)
    if raw is None:
        return size
    length, private, sharing = struct.unpack_from("<IqI", raw)
    if length < 16 or (sharing <= 1 and _compressed(path)):
        return size
    return min(size, max(0, private))


def _compressed(path: str) -> bool:
    """macOS says a compressed file has no bytes of its own, shared or not."""
    try:
        return bool(getattr(os.lstat(path), "st_flags", 0) & stat.UF_COMPRESSED)
    except OSError:
        return True


def clone_info(path: str) -> tuple[int, int] | None:
    """(private bytes, clone id) for a file on APFS: the bytes deleting it
    would free, and an id that clones of one another share. None off macOS
    or when the file system can't say."""
    raw = _attrs(path, 0, _ATTR_CMNEXT_PRIVATESIZE | _ATTR_CMNEXT_CLONEID,
                 _FSOPT_ATTR_CMN_EXTENDED)
    if raw is None:
        return None
    length, private, clone_id = struct.unpack_from("<IqQ", raw)
    return (private, clone_id) if length >= 20 else None
