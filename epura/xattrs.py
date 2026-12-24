"""Reading macOS extended attributes, with the standard library only.

Python's os.getxattr exists on Linux only, so this calls getxattr(2) through
ctypes. Every function returns None (or False) off macOS or on any error.
"""

from __future__ import annotations

import os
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
_getattrlist = None


def clone_info(path: str) -> tuple[int, int] | None:
    """(private bytes, clone id) for a file on APFS: the bytes deleting it
    would free, and an id that clones of one another share. None off macOS
    or when the file system can't say."""
    global _getattrlist
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        import struct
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
        request = attr_list(5, 0, 0, 0, 0, 0, _ATTR_CMNEXT_PRIVATESIZE | _ATTR_CMNEXT_CLONEID)
        buf = ctypes.create_string_buffer(32)
        if call(os.fsencode(path), ctypes.byref(request), buf, 32,
                _FSOPT_NOFOLLOW | _FSOPT_ATTR_CMN_EXTENDED) != 0:
            return None
        length, private, clone_id = struct.unpack_from("<IqQ", buf.raw)
        return (private, clone_id) if length >= 20 else None
    except (OSError, AttributeError, ValueError):
        return None
