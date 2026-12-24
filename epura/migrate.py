"""Carry over what disksage, epura's name until 0.6, kept on this Mac.

Settings (~/.config/disksage) and history (~/.local/state/disksage) move to
epura's folders the first time epura runs, so your AI choice, ignore list,
`undo` and `grew` go on as before. A link stays at each old path: a disksage
that's still installed, or its monthly reminder, then reads and writes the
same files instead of starting over.

Nothing is ever merged or overwritten. If epura already has the folder, the old
one is left where it is.
"""

from __future__ import annotations

import contextlib
import os

from .config import CONFIG_DIR
from .models import STATE_DIR

OLD_NAME = "disksage"
OLD_PREFIX, PREFIX = "DISKSAGE_", "EPURA_"


def _move(old: str, new: str) -> bool:
    if os.path.islink(old) or not os.path.isdir(old) or os.path.lexists(new):
        return False
    try:
        os.rename(old, new)
    except OSError:
        return False        # epura starts fresh, and the old folder is intact
    with contextlib.suppress(OSError):
        os.symlink(new, old)
    return True


def folders() -> list[str]:
    """Move the old folders. Returns the new paths of those that moved."""
    moved = []
    for new in (CONFIG_DIR, STATE_DIR):
        if _move(os.path.join(os.path.dirname(new), OLD_NAME), new):
            moved.append(new)
    return moved


def variables() -> None:
    """Let DISKSAGE_X, in a settings file or the shell, count as EPURA_X."""
    for name, value in list(os.environ.items()):
        if name.startswith(OLD_PREFIX):
            os.environ.setdefault(PREFIX + name[len(OLD_PREFIX):], value)
