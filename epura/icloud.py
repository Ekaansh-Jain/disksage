"""Look at files in iCloud Drive without downloading them.

With "Optimize Mac Storage" on, macOS moves files you haven't opened lately to
iCloud and leaves a placeholder. Reading one downloads it again: `git status`
in such a project can wait minutes, and fills the disk epura is meant to free.

macOS has a switch for exactly this (setiopolicy_np). While it's on, reading a
placeholder fails at once instead of downloading it, for epura and for every
program it starts (git).
"""

from __future__ import annotations

import ctypes
import sys
import threading
from contextlib import contextmanager

# <sys/resource.h>
_MATERIALIZE_DATALESS_FILES = 3
_SCOPE_PROCESS = 0
_OFF = 1

# What a program prints when it hits a placeholder with the switch on (EDEADLK).
NOT_DOWNLOADED = "Resource deadlock avoided"

_lock = threading.Lock()
_depth = 0
_before = 0


def _policy():
    if sys.platform != "darwin":
        return None
    try:
        lib = ctypes.CDLL(None)
        return lib.getiopolicy_np, lib.setiopolicy_np
    except (OSError, AttributeError):
        return None


@contextmanager
def no_downloads():
    """Never download an iCloud placeholder inside this block. The switch is
    for the whole process, so blocks may nest and overlap across threads: the
    first one in turns it on, the last one out puts it back."""
    global _depth, _before
    calls = _policy()
    if calls is None:
        yield
        return
    get, put = calls
    with _lock:
        if _depth == 0:
            _before = max(0, get(_MATERIALIZE_DATALESS_FILES, _SCOPE_PROCESS))
            put(_MATERIALIZE_DATALESS_FILES, _SCOPE_PROCESS, _OFF)
        _depth += 1
    try:
        yield
    finally:
        with _lock:
            _depth -= 1
            if _depth == 0:
                put(_MATERIALIZE_DATALESS_FILES, _SCOPE_PROCESS, _before)
