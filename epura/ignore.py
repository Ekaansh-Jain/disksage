"""Things you told epura to stop showing you.

One path per line in ~/.config/epura/ignore. `~` is your home folder, and a
line may be a glob (`~/Projects/*/data`). Lines starting with # are comments.
An ignored folder is never listed, never offered for cleaning, and the scan
doesn't look inside it. Edit the file by hand, or use `epura ignore`.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from fnmatch import fnmatchcase

from .config import CONFIG_DIR

IGNORE_PATH = os.path.join(CONFIG_DIR, "ignore")
HOME = os.path.expanduser("~")

_cache: tuple[float, list[str]] | None = None
_rules_cache: tuple[list[str], tuple[dict[str, str], list[str]]] | None = None


def _expand(line: str) -> str:
    line = line.strip()
    if line == "~" or line.startswith("~/"):
        line = HOME + line[1:]
    return os.path.normpath(line)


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


def _same(path: str) -> str:
    """One spelling for a path. To a Mac, Data and data are one folder, and an é
    is the same whether it's stored as one letter or as e and an accent."""
    if sys.platform != "darwin":
        return path
    return unicodedata.normalize("NFC", path).casefold()


def _rules() -> tuple[dict[str, str], list[str]]:
    """What to compare with: the paths, also where the links in them lead, and
    the globs. A name can have brackets in it, so a glob is a path as well."""
    global _rules_cache
    pats = patterns()
    if not _rules_cache or _rules_cache[0] is not pats:
        paths = {_same(q): q for p in pats for q in (p, os.path.realpath(p))}
        _rules_cache = (pats, (paths, [_same(p) for p in pats if any(c in p for c in "*?[")]))
    return _rules_cache[1]


def is_ignored(path: str) -> bool:
    """True for an ignored path, and for anything inside one."""
    if not patterns():
        return False
    paths, globs = _rules()
    parts = _same(path.rstrip(os.sep)).split(os.sep)
    # what's inside a folder on the list, or one that a glob matches, is too
    ancestors = [os.sep.join(parts[:i]) for i in range(2, len(parts) + 1)]
    return (os.sep in paths or any(a in paths for a in ancestors)
            or any(fnmatchcase(a, g) for g in globs for a in ancestors))


def holds(path: str) -> bool:
    """True when something you excluded is inside `path`: removing the whole
    folder would take that with it."""
    if not patterns():
        return False
    paths, globs = _rules()
    folders = {_same(p.rstrip(os.sep) + os.sep) for p in (path, os.path.realpath(path))}
    if any(p.startswith(f) and os.path.lexists(real) for f in folders for p, real in paths.items()):
        return True
    near = []
    for g in globs:
        start = g[:next(i for i, ch in enumerate(g) if ch in "*?[")]
        if any(start.startswith(f) or f.startswith(start) for f in folders):
            near.append(g)
    if not near:
        return False
    return any(fnmatchcase(_same(os.path.join(top, name)), g)
               for start in {path, os.path.realpath(path)}
               for top, dirs, files in os.walk(start)
               for name in (*dirs, *files) for g in near)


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
    if _same(full) in {_same(p) for p in current}:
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
