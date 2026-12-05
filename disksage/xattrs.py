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
