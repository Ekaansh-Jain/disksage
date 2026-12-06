"""Moving to the Trash the way macOS apps do: FileManager.trashItem(at:).

send2trash, without the optional pyobjc package, uses FSMoveObjectToTrashSync,
a Carbon function Apple deprecated years ago. This calls the current API
through the Objective-C runtime with ctypes, so it needs nothing installed.
safety.trash() falls back to send2trash if this isn't available or fails.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from functools import lru_cache

_id = ctypes.c_void_p


class Unavailable(OSError):
    """Not macOS, or the Objective-C runtime couldn't be loaded."""


@lru_cache(maxsize=1)
def _runtime():
    if sys.platform != "darwin":
        raise Unavailable("not macOS")
    objc_path = ctypes.util.find_library("objc")
    foundation_path = ctypes.util.find_library("Foundation")
    if not objc_path or not foundation_path:
        raise Unavailable("Objective-C runtime not found")
    objc = ctypes.CDLL(objc_path)
    ctypes.CDLL(foundation_path)                   # registers NSFileManager, NSURL, …
    objc.objc_getClass.restype = _id
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = _id
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    objc.objc_autoreleasePoolPush.restype = _id
    objc.objc_autoreleasePoolPop.argtypes = [_id]

    def send(restype, *argtypes):
        # objc_msgSend must be called through the exact prototype of each
        # method (it isn't really variadic, and arm64 cares).
        return ctypes.CFUNCTYPE(restype, _id, _id, *argtypes)(("objc_msgSend", objc))

    return objc, send


def trash(path: str) -> str:
    """Move `path` to the Trash and return where it ended up there.
    Raises Unavailable off macOS, OSError with macOS's reason on failure."""
    objc, send = _runtime()
    cls, sel = objc.objc_getClass, objc.sel_registerName
    pool = objc.objc_autoreleasePoolPush()
    try:
        string = send(_id, ctypes.c_char_p)(cls(b"NSString"), sel(b"stringWithUTF8String:"),
                                            os.fsencode(os.path.abspath(path)))
        url = send(_id, _id)(cls(b"NSURL"), sel(b"fileURLWithPath:"), string)
        manager = send(_id)(cls(b"NSFileManager"), sel(b"defaultManager"))
        if not (string and url and manager):
            raise Unavailable("Foundation classes not available")
        landed, error = _id(), _id()
        ok = send(ctypes.c_byte, _id, ctypes.POINTER(_id), ctypes.POINTER(_id))(
            manager, sel(b"trashItemAtURL:resultingItemURL:error:"), url,
            ctypes.byref(landed), ctypes.byref(error))
        if not ok:
            raise OSError(_describe(send, sel, error) or "macOS couldn't move it to the Trash")
        where = send(_id)(landed, sel(b"path")) if landed else None
        text = send(ctypes.c_char_p)(where, sel(b"UTF8String")) if where else None
        return os.fsdecode(text) if text else ""
    finally:
        objc.objc_autoreleasePoolPop(pool)


def _describe(send, sel, error) -> str:
    if not error:
        return ""
    text = send(_id)(error, sel(b"localizedDescription"))
    raw = send(ctypes.c_char_p)(text, sel(b"UTF8String")) if text else None
    return raw.decode("utf-8", "replace") if raw else ""
