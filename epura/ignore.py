"""Things you told epura to stop showing you.

One path per line in ~/.config/epura/ignore. `~` is your home folder, and a
line may be a glob (`~/Projects/*/data`). Lines starting with # are comments.
An ignored folder is never listed, never offered for cleaning, and the scan
doesn't look inside it. Edit the file by hand, or use `epura ignore`.
"""

from __future__ import annotations

import os
from fnmatch import fnmatch

from .config import CONFIG_DIR

IGNORE_PATH = os.path.join(CONFIG_DIR, "ignore")
HOME = os.path.expanduser("~")

_cache: tuple[float, list[str]] | None = None


def _expand(line: str) -> str:
    line = line.strip()
    if line == "~" or line.startswith("~/"):
        line = HOME + line[1:]
    return line.rstrip(os.sep) or os.sep


def _tilde(path: str) -> str:
    if path == HOME or path.startswith(HOME + os.sep):
        return "~" + path[len(HOME):]
    return path


def patterns() -> list[str]:
    """Every ignored path or glob, with ~ expanded. Re-read when the file changes."""
    global _cache
    try:
        mtime = os.stat(IGNORE_PATH).st_mtime
    except OSError:
        return []
    if _cache and _cache[0] == mtime:
        return _cache[1]
    try:
        with open(IGNORE_PATH, encoding="utf-8") as f:
            lines = [_expand(x) for x in f if x.strip() and not x.lstrip().startswith("#")]
    except OSError:
        return []
    _cache = (mtime, lines)
    return lines


def is_ignored(path: str) -> bool:
    """True for an ignored path, and for anything inside one."""
    pats = patterns()
    if not pats:
        return False
    path = path.rstrip(os.sep) or os.sep
    parts = path.split(os.sep)
    ancestors = [os.sep.join(parts[:i]) for i in range(2, len(parts) + 1)]
    for p in pats:
        if any(ch in p for ch in "*?["):
            # a glob also covers what's inside the folders it matches
            if any(fnmatch(a, p) for a in ancestors):
                return True
        elif path == p or path.startswith(p.rstrip(os.sep) + os.sep):
            return True
    return False


def holds(path: str) -> bool:
    """True when something you excluded is inside `path`: removing the whole
    folder would take that with it."""
    pats = patterns()
    if not pats:
        return False
    folders = {p.rstrip(os.sep) + os.sep for p in (path, os.path.realpath(path))}
    globs = []
    for p in pats:
        wild = next((i for i, ch in enumerate(p) if ch in "*?["), None)
        if wild is None:
            if os.path.lexists(p) and any(
                    q.startswith(f) for f in folders for q in (p, os.path.realpath(p))):
                return True
        elif any(p[:wild].startswith(f) or f.startswith(p[:wild]) for f in folders):
            globs.append(p)
    if not globs:
        return False
    return any(fnmatch(os.path.join(folder, name), g)
               for folder, dirs, files in os.walk(path)
               for name in (*dirs, *files) for g in globs)


def listed() -> list[str]:
    """The lines as you wrote them (with ~), for showing back."""
    return [_tilde(p) for p in patterns()]


def _write(lines: list[str]) -> None:
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    body = ("# Paths epura never shows or cleans. One per line; ~ and globs work.\n"
            + "".join(f"{x}\n" for x in lines))
    tmp = f"{IGNORE_PATH}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(body)
    os.replace(tmp, IGNORE_PATH)


def add(path: str) -> bool:
    """Ignore a path. False if it was already ignored."""
    full = _expand(path) if path.startswith("~") or any(c in path for c in "*?[") \
        else os.path.abspath(os.path.expanduser(path))
    current = patterns()
    if full in current:
        return False
    _write([_tilde(p) for p in current] + [_tilde(full)])
    return True


def remove(path: str) -> bool:
    """Stop ignoring a path. False if it wasn't on the list."""
    full = _expand(path) if path.startswith("~") or any(c in path for c in "*?[") \
        else os.path.abspath(os.path.expanduser(path))
    current = patterns()
    if full not in current:
        return False
    _write([_tilde(p) for p in current if p != full])
    return True
