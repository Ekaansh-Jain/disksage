"""Where you keep your projects, when it isn't one of the usual places.

epura finds projects anywhere in your home folder, and looks for big files in
~/Desktop, ~/Documents, ~/Projects, ~/code and other common names (scan.PROJECT_ROOTS). `epura roots --add ~/clients`
adds a folder of your own, one per line in ~/.config/epura/roots.
"""

from __future__ import annotations

import contextlib
import os

from .config import CONFIG_DIR

ROOTS_PATH = os.path.join(CONFIG_DIR, "roots")
HOME = os.path.expanduser("~")


def _full(path: str) -> str:
    return os.path.abspath(os.path.expanduser(path.strip()))


def _tilde(path: str) -> str:
    return "~" + path[len(HOME):] if path.startswith(HOME + os.sep) else path


def extra() -> list[str]:
    """The folders you added, as absolute paths."""
    try:
        with open(ROOTS_PATH, encoding="utf-8") as f:
            return [_full(x) for x in f if x.strip() and not x.lstrip().startswith("#")]
    except (OSError, UnicodeDecodeError):
        return []


def why_not(path: str) -> str:
    """Why a folder can't be added, or "" if it can."""
    real, home = os.path.realpath(_full(path)), os.path.realpath(HOME)
    if not os.path.isdir(real):
        return "it isn't a folder"
    if real == home:
        return "it's your whole home folder; add the folder your projects are in"
    if not real.startswith(home + os.sep):
        return "epura only ever cleans inside your home folder"
    if real == os.path.join(home, "Library") or real.startswith(
            os.path.join(home, "Library") + os.sep):
        return "~/Library holds apps' data, not projects"
    return ""


def _write(paths: list[str]) -> None:
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    tmp = f"{ROOTS_PATH}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("# Folders epura looks for projects in, besides the usual ones.\n"
                    + "".join(f"{_tilde(p)}\n" for p in paths))
        os.replace(tmp, os.path.realpath(ROOTS_PATH))
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def add(path: str) -> bool:
    """Add a folder. False if it was already there."""
    now = extra()
    if _full(path) in now:
        return False
    _write([*now, _full(path)])
    return True


def remove(path: str) -> bool:
    """Take a folder off the list. False if it wasn't on it."""
    now = extra()
    if _full(path) not in now:
        return False
    _write([p for p in now if p != _full(path)])
    return True
