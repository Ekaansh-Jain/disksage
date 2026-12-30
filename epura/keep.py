"""Keep what coding agents delete, for a week. Off until you turn it on.

Claude Code and Codex can run a command of yours before each shell command
(a "hook"). Epura's looks at commands that delete or throw away files, and
first makes a copy of what they name. On APFS a copy is instant and shares its
bytes with the original, so it takes no space until the original is gone.

The hook never changes, delays for long, approves or refuses what the agent
does: it always ends quietly, whatever goes wrong. It sees `rm`, `unlink`,
`find -delete`, `git clean`, and Git commands that throw away changes. It
can't see what a script deletes by itself.

A copy whose original is still there afterwards is dropped again.
"""

from __future__ import annotations

import contextlib
import ctypes
import filecmp
import glob
import json
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(HOME, ".local/state"),
                         "epura")
SHELF = os.path.join(STATE_DIR, "kept")
SCRIPT = os.path.join(STATE_DIR, "keep.sh")
DAYS = 7
GB = 1_000_000_000
MOST = 10 * GB              # altogether; the oldest go first
MOST_FILES = 60_000         # more than this takes too long to copy
PATIENCE = 4.0              # seconds: an agent is waiting
# Comes back by itself, or was never worth anything.
SKIP = {"node_modules", ".venv", "venv", "target", "build", "dist", ".next", ".nuxt", ".gradle",
        ".turbo", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".parcel-cache",
        ".svelte-kit", "DerivedData", ".tox", ".nox", ".build", "Pods", ".DS_Store", "coverage",
        ".coverage", "htmlcov", ".cache"}
SKIP_ENDS = (".pyc", ".pyo", ".lock", ".tmp", ".log", ".egg-info")
_CLONE_NOFOLLOW = 1


@dataclass
class Kept:
    id: str
    kind: str                   # deleted | changes
    path: str                   # where it was; for changes, the project
    when: float
    tool: str = ""              # claude | codex
    session: str = ""
    call: str = ""              # the agent's number for that command
    file: str = ""              # the original's number on the disk
    size: int = 0
    count: int = 1
    settled: bool = False       # it's certain that the original is gone
    later: bool = False         # the command went on in the background
    names: list[str] = field(default_factory=list)      # the changed files

    @property
    def item(self) -> str:
        return os.path.join(SHELF, self.id, "item")


# ---- the shelf ----

def _write(k: Kept) -> None:
    path = os.path.join(SHELF, k.id, "about.json")
    with open(path + ".new", "w", encoding="utf-8") as fh:
        json.dump(asdict(k), fh)
    os.replace(path + ".new", path)


def shelf() -> list[Kept]:
    """Everything kept, newest first."""
    out = []
    for path in glob.glob(os.path.join(SHELF, "*", "about.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            k = Kept(**{n: data[n] for n in Kept.__dataclass_fields__ if n in data})
        except (OSError, ValueError, TypeError):
            continue
        if k.id == os.path.basename(os.path.dirname(path)) and os.path.lexists(k.item):
            out.append(k)
    return sorted(out, key=lambda k: -k.when)


def drop(k: Kept) -> None:
    folder = os.path.join(SHELF, k.id)
    if os.path.dirname(folder) != SHELF or not re.fullmatch(r"[0-9a-f-]{8,40}", k.id):
        return
    for at, dirs, _ in os.walk(folder):         # a read-only folder can't be emptied
        for d in dirs:
            with contextlib.suppress(OSError):
                sub = os.path.join(at, d)
                if not os.path.islink(sub):
                    os.chmod(sub, 0o700)
    shutil.rmtree(folder, ignore_errors=True)


def _id(path: str) -> str:
    try:
        st = os.lstat(path)
    except OSError:
        return ""
    return f"{st.st_dev}:{st.st_ino}"


def settle(k: Kept) -> bool:
    """After the command: is what was copied really gone? False when the copy
    wasn't needed and has been dropped."""
    if k.kind == "changes":
        left = [n for n in k.names if not _same(os.path.join(k.item, n), os.path.join(k.path, n))]
        if not left:
            drop(k)
            return False
        k.names, k.count = left, len(left)
        k.size = sum(_size(os.path.join(k.item, n))[0] for n in left)
    elif _id(k.path) == k.file:
        drop(k)
        return False
    k.settled = True
    with contextlib.suppress(OSError):
        _write(k)
    return True


def _same(a: str, b: str) -> bool:
    try:
        if os.path.islink(a) or os.path.islink(b):
            return os.path.islink(a) and os.path.islink(b) and os.readlink(a) == os.readlink(b)
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def tidy(now: float | None = None) -> list[Kept]:
    """What is worth showing. Settles commands nobody reported the end of, and
    lets go of what's old or too much."""
    now = now or time.time()
    out, total = [], 0
    for k in shelf():
        wait = 86400 if k.later else 600
        if now - k.when > DAYS * 86400:
            drop(k)
            continue
        if not k.settled:
            gone = k.kind == "deleted" and not os.path.lexists(k.path)
            if gone or now - k.when > wait:
                if not settle(k):
                    continue
            else:
                continue            # still running, or not allowed yet
        total += k.size
        if total > MOST:
            drop(k)
            continue
        out.append(k)
    # Half made, by a hook that was stopped.
    for path in glob.glob(os.path.join(SHELF, "*")):
        with contextlib.suppress(OSError):
            if not os.path.exists(os.path.join(path, "about.json")) \
                    and now - os.lstat(path).st_mtime > 3600:
                drop(Kept(os.path.basename(path), "", "", 0))
    return out


def put_back(k: Kept) -> str:
    """Back where it was. Never over something that's there now, except a file
    whose present contents Git has."""
    if k.kind == "deleted":
        if os.path.lexists(k.path):
            raise ValueError("Something else is there now")
        os.makedirs(os.path.dirname(k.path), exist_ok=True)
        os.rename(k.item, k.path)
        drop(k)
        return ""
    stayed = []
    for name in list(k.names):
        source, target = os.path.join(k.item, name), os.path.join(k.path, name)
        if os.path.lexists(target) and not _committed(k.path, name):
            stayed.append(name)
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        os.replace(source, target)
        k.names.remove(name)
    if k.names:
        k.count = len(k.names)
        _write(k)
        more = f" and {len(stayed) - 1} more" if len(stayed) > 1 else ""
        return f"{os.path.basename(stayed[0])}{more} changed again since, so Epura left what’s there"
    drop(k)
    return ""


def _committed(root: str, name: str) -> bool:
    code, out = _git(root, "status", "--porcelain", "--", ":(literal)" + name)
    return code == 0 and not out.strip()


# ---- making a copy ----

def _size(path: str) -> tuple[int, int]:
    """(bytes on disk, files). Raises TimeoutError when it's too much to copy
    while an agent waits."""
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        return st.st_blocks * 512, 1
    until, size, count, todo = time.monotonic() + PATIENCE / 2, 0, 0, [path]
    while todo:
        with os.scandir(todo.pop()) as it:
            for e in it:
                st = e.stat(follow_symlinks=False)
                if stat.S_ISDIR(st.st_mode):
                    todo.append(e.path)
                else:
                    size, count = size + st.st_blocks * 512, count + 1
        if count > MOST_FILES or size > MOST or time.monotonic() > until:
            raise TimeoutError
    return size, count


def _clone(source: str, target: str) -> None:
    """An APFS clone, file or whole folder. Fails rather than copying bytes."""
    lib = ctypes.CDLL(None, use_errno=True)
    if lib.clonefile(os.fsencode(source), os.fsencode(target), _CLONE_NOFOLLOW) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), source)


def _home(path: str) -> bool:
    """Inside your home folder, also when that is reached through a link."""
    return path.startswith((HOME + os.sep, os.path.realpath(HOME) + os.sep))


def worth(path: str) -> bool:
    real = os.path.realpath(path)
    name = os.path.basename(path.rstrip("/"))
    parts = path.split(os.sep)
    if name in SKIP or name.endswith(SKIP_ENDS) or any(p in SKIP for p in parts[:-1]):
        return False
    # Inside .git are locks and Git's own business. All of .git is a history.
    if ".git" in parts[:-1] or not _home(real):
        return False
    own = (SHELF, os.path.join(HOME, ".Trash"), os.path.join(HOME, "Library/Caches"))
    if (real + os.sep).startswith(tuple(os.path.realpath(p) + os.sep for p in own)):
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISREG(st.st_mode):
        return st.st_size > 0
    return stat.S_ISDIR(st.st_mode) and any(os.scandir(path))


def keep(path: str, **about) -> Kept | None:
    path = os.path.normpath(path)
    if not worth(path):
        return None
    try:
        size, count = _size(path)
    except (OSError, TimeoutError):
        return None
    # Kept space isn't free space. On a nearly full disk that matters more.
    if size > max(0, shutil.disk_usage(HOME).free) / 2:
        return None
    k = Kept(_new(), "deleted", path, time.time(), file=_id(path), size=size, count=count, **about)
    return _put(k, lambda: _clone(path, k.item))


def keep_changes(root: str, names: list[str], **about) -> Kept | None:
    names = [n for n in names if os.path.isfile(os.path.join(root, n))][:500]
    if not names:
        return None
    k = Kept(_new(), "changes", root, time.time(), count=len(names), names=names, **about)

    def copy():
        for n in names:
            os.makedirs(os.path.dirname(os.path.join(k.item, n)), exist_ok=True)
            _clone(os.path.join(root, n), os.path.join(k.item, n))
            k.size += _size(os.path.join(k.item, n))[0]
    return _put(k, copy)


def _new() -> str:
    return f"{int(time.time()):x}-{secrets.token_hex(6)}"


def _put(k: Kept, copy) -> Kept | None:
    os.makedirs(os.path.join(SHELF, k.id), mode=0o700)
    try:
        copy()
        _write(k)
    except OSError:
        drop(k)
        return None
    return k


# ---- reading a command ----

def _words(command: str) -> list[list[str]]:
    """A command line as simple commands. Not a shell: what it can't follow
    (loops over results, $(…)) is left alone."""
    command = re.sub(r"\\\n", " ", command).replace("\n", " ; ")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    lexer.commenters = ""
    out, now = [], []
    try:
        for word in lexer:
            if word and set(word) <= set(";&|()"):
                out.append(now)
                now = []
            else:
                now.append(word)
    except ValueError:              # an open quote
        return []
    return [w for w in [*out, now] if w]


_PREFIX = {"sudo", "command", "env", "nohup", "time", "exec", "then", "do", "else", "{", "!", "if"}


def targets(command: str, folder: str, depth: int = 0) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """(paths it would delete, Git commands that throw things away, each with
    the folder it runs in)."""
    paths: list[str] = []
    gits: list[tuple[str, list[str]]] = []
    known: dict[str, str] = {"HOME": HOME, "PWD": folder}

    def full(word: str) -> str | None:
        word = re.sub(r"\$(\w+)|\$\{(\w+)\}",
                      lambda m: known.get(m.group(1) or m.group(2), m.group(0)), word)
        if "$" in word or "`" in word:
            return None
        return os.path.normpath(os.path.join(folder, os.path.expanduser(word)))

    for words in _words(command):
        while words and (words[0] in _PREFIX or re.match(r"\w+=", words[0])):
            m = re.match(r"(\w+)=(.*)", words.pop(0), re.S)
            if m:
                value = full(m.group(2)) if m.group(2)[:1] in "~/$" else m.group(2)
                known.pop(m.group(1), None)
                if value is not None and "$" not in value:
                    known[m.group(1)] = value
        if not words:
            continue
        name, rest = os.path.basename(words[0].lstrip("\\")), words[1:]
        if ">" in "".join(rest):            # `2>/dev/null` isn't something to delete
            cut = next(i for i, w in enumerate(rest) if ">" in w)
            rest = [w for w in rest[:cut] if not (w.isdigit() and w == rest[cut - 1])]
        plain = [w for i, w in enumerate(rest)
                 if not w.startswith("-") or "--" in rest[:i]]
        if name in ("cd", "pushd") and plain:
            to = full(plain[0])
            if to is None:
                return paths, gits          # from here on it's anywhere
            folder = known["PWD"] = to
        elif name in ("rm", "unlink", "rmdir"):
            for word in plain:
                path = full(word)
                if path is None:
                    continue
                paths += glob.glob(path) if glob.has_magic(path) and not os.path.lexists(path) \
                    else [path]
        elif name == "find" and "-delete" in rest or (
                name == "find" and any(r in ("rm", "/bin/rm") for r in rest)):
            asks = [w for w in rest if w != "-delete"]
            stop = next((i for i, w in enumerate(asks) if w in ("-exec", "-execdir", "-ok")), len(asks))
            paths += _find(folder, asks[:stop])
        elif name == "git":
            at = folder
            while len(rest) > 1 and rest[0] in ("-C", "-c"):
                if rest[0] == "-C":
                    at = full(rest[1]) or at
                rest = rest[2:]
            if rest and _throws(rest):
                gits.append((at, rest))
        elif name in ("sh", "bash", "zsh") and depth < 2:
            flag = next((i for i, w in enumerate(rest) if re.fullmatch(r"-\w*c", w)), None)
            if flag is not None and flag + 1 < len(rest):
                p, g = targets(rest[flag + 1], folder, depth + 1)
                paths += p
                gits += g
    return list(dict.fromkeys(paths)), gits


def _find(folder: str, asks: list[str]) -> list[str]:
    """What that `find` would delete. Only with tests that merely look."""
    looks = {"-name", "-iname", "-path", "-ipath", "-type", "-mtime", "-mmin", "-size", "-maxdepth",
             "-mindepth", "-not", "!", "-o", "-a", "-or", "-and", "-newer", "-empty", "-depth",
             "-prune", "-print", "-print0", "-regex", "-E", "-L", "-H", "-P", "-x", "-xdev"}
    if any(w.startswith("-") and w not in looks and not w[1:2].isdigit() or "$" in w or "`" in w
           for w in asks):
        return []
    try:
        out = subprocess.run(["/usr/bin/find", *(w for w in asks if w not in ("-print", "-print0")),
                              "-print0"], cwd=folder, capture_output=True, text=True,
                             timeout=PATIENCE / 2).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    found = [os.path.join(folder, p) for p in out.split("\0") if p]
    return found if len(found) <= 200 else []


def _throws(rest: list[str]) -> bool:
    what, flags = rest[0], rest[1:]
    return (what == "clean" and "-n" not in flags and "--dry-run" not in flags
            or what == "reset" and "--hard" in flags
            or what == "checkout" and any(f in ("--", ".", "-f", "--force") for f in flags)
            or what == "restore" and ("--staged" not in flags or "--worktree" in flags)
            or what == "switch" and any(f in ("-f", "--force", "--discard-changes") for f in flags))


def _git(root: str, *args: str) -> tuple[int, str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
    try:
        r = subprocess.run(["git", "-C", root, "-c", "core.fsmonitor=false", "-c",
                            "core.quotepath=off", *args], capture_output=True, text=True,
                           timeout=PATIENCE, env=env)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 1, ""
    return r.returncode, r.stdout


def _before_git(folder: str, words: list[str], about: dict) -> None:
    if words[0] == "clean":
        flags = [re.sub(r"[fqi]", "", w) if re.fullmatch(r"-\w+", w) else w for w in words[1:]]
        flags = [w for w in flags if w not in ("-", "--force", "--quiet", "--interactive")]
        code, out = _git(folder, "clean", "-n", *flags)
        for line in out.splitlines() if code == 0 else ():
            path = line.removeprefix("Would remove ")
            if path != line and not path.startswith('"'):
                keep(os.path.join(folder, path), **about)
        return
    code, root = _git(folder, "rev-parse", "--show-toplevel")
    root = root.strip()
    if code != 0 or not _home(root):
        return
    code, out = _git(root, "diff", "--name-only", "--diff-filter=d", "-z", "HEAD")
    if code == 0:
        keep_changes(root, [n for n in out.split("\0") if n], **about)


# ---- the hook ----

def before(event: dict, tool: str) -> int:
    call = event.get("tool_input")
    command = call.get("command") if isinstance(call, dict) else ""
    if isinstance(command, list):
        command = shlex.join(map(str, command))
    folder = (call.get("workdir") if isinstance(call, dict) else "") or event.get("cwd") or HOME
    if not isinstance(command, str) or len(command) > 200_000 or not os.path.isdir(str(folder)):
        return 0
    about = dict(tool=tool, session=str(event.get("session_id") or ""),
                 call=str(event.get("tool_use_id") or ""),
                 later=bool(call.get("run_in_background")))
    paths, gits = targets(command, str(folder))
    until, made = time.monotonic() + PATIENCE, 0
    for path in paths[:200]:
        # Inside something that was just copied whole.
        if time.monotonic() > until:
            break
        made += keep(path, **about) is not None
    for at, words in gits:
        if os.path.isdir(at):
            _before_git(at, words, about)
    return made


def after(event: dict) -> None:
    call = str(event.get("tool_use_id") or "")
    for k in shelf():
        if call and k.call == call and not k.settled and not k.later:
            settle(k)
    tidy()


def main(argv: list[str] | None = None) -> int:
    """`keep.sh` starts this. Whatever happens, the agent goes on as if it
    weren't there."""
    words = sys.argv[1:] if argv is None else argv
    with contextlib.suppress(Exception):
        event = json.load(sys.stdin)
        if words[:1] == ["before"]:
            before(event, words[1] if len(words) > 1 else "")
        elif words[:1] == ["after"]:
            after(event)
    return 0


# ---- turning it on and off ----

def _tools() -> dict[str, tuple[str, str, tuple[str, ...]]]:
    """Each agent on this Mac: its folder, its settings file, its events."""
    claude = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
    codex = os.environ.get("CODEX_HOME") or os.path.join(HOME, ".codex")
    all_ = {
        "claude": (claude, os.path.join(claude, "settings.json"),
                   ("PostToolUse", "PostToolUseFailure")),
        # Codex lists no event for a command that failed.
        "codex": (codex, os.path.join(codex, "hooks.json"), ("PostToolUse",)),
    }
    return {name: t for name, t in all_.items() if os.path.isdir(t[0])}


def _read(path: str) -> dict:
    """Those settings, or an error: a file Epura can't read is never rewritten."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return {}
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError
    return data


def _save(path: str, data: dict) -> None:
    real = os.path.realpath(path)               # some people keep settings as links
    mode = stat.S_IMODE(os.stat(real).st_mode) if os.path.exists(real) else 0o600
    fd, new = tempfile.mkstemp(dir=os.path.dirname(real), prefix=".epura-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.chmod(new, mode)
        os.replace(new, real)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(new)
        raise


def _command(when: str, tool: str) -> str:
    script = shlex.quote(SCRIPT)
    # Epura may be gone one day, and its script with it.
    return f"[ ! -f {script} ] || /bin/sh {script} {when} {tool}"


def _ours(hook) -> bool:
    return isinstance(hook, dict) and SCRIPT in str(hook.get("command") or "")


def _without(data: dict) -> dict:
    """The same settings with Epura's hooks taken out, and nothing else."""
    hooks = {}
    for event, groups in (data.get("hooks") or {}).items():
        if not isinstance(groups, list):
            hooks[event] = groups
            continue
        left = []
        for g in groups:
            inner = g.get("hooks") if isinstance(g, dict) else None
            if isinstance(inner, list) and any(map(_ours, inner)):
                inner = [h for h in inner if not _ours(h)]
                if not inner:
                    continue
                g = {**g, "hooks": inner}
            left.append(g)
        if left or not groups:
            hooks[event] = left
    out = {**data, "hooks": hooks}
    if not hooks and data.get("hooks"):
        del out["hooks"]
    return out


def _has(data: dict) -> bool:
    return any(_ours(h) for groups in (data.get("hooks") or {}).values() if isinstance(groups, list)
               for g in groups if isinstance(g, dict) for h in g.get("hooks") or ())


def _program() -> str:
    from . import watch
    python = shlex.quote(watch.stable_python())
    if getattr(sys, "frozen", False):
        return f"{python} --keep"
    root = shlex.quote(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    return (f"{python} -I -B -c 'import sys;sys.path.insert(0,sys.argv.pop(1));"
            f"from epura.keep import main;main()' {root}")


def write_script() -> None:
    """Most commands delete nothing, and for those this ends in a few
    thousandths of a second, before Python starts."""
    text = f"""#!/bin/sh
# Made by Epura: Agents, "Keep what agents delete". Turn it off there.
# It copies what a command is about to delete, and never stops the command.
body=$(cat)
case "$body" in
  *"rm "*|*"unlink "*|*"rmdir "*|*"-delete"*) ;;
  *git*clean*|*git*reset*|*git*checkout*|*git*restore*|*git*switch*) ;;
  *) exit 0 ;;
esac
printf '%s' "$body" | {_program()} "$1" "$2" >/dev/null 2>&1
exit 0
"""
    with contextlib.suppress(OSError), open(SCRIPT, encoding="utf-8") as fh:
        if fh.read() == text:
            return
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(SCRIPT + ".new", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(SCRIPT + ".new", 0o700)
    os.replace(SCRIPT + ".new", SCRIPT)


def status() -> dict:
    """{on, tools: [{name, on, problem}]} as the window shows it."""
    from .agents import NAMES
    out = []
    for name, (_, path, _) in _tools().items():
        about = dict(id=name, name=NAMES[name], on=False, problem="")
        try:
            data = _read(path)
            about["on"] = _has(data)
            if data.get("disableAllHooks"):
                about["problem"] = f"Hooks are turned off in {NAMES[name]}’s settings"
        except (OSError, ValueError):
            about["problem"] = f"Epura can’t read {NAMES[name]}’s settings"
        out.append(about)
    on = any(t["on"] for t in out)
    if on:
        with contextlib.suppress(OSError):
            write_script()              # Python or Epura may have moved in an update
    return dict(on=on, tools=out)


def change(on: bool) -> None:
    found = _tools()
    if on and not found:
        raise ValueError("Epura found no Claude Code or Codex on this Mac")
    if on:
        os.makedirs(SHELF, mode=0o700, exist_ok=True)
        write_script()
    failed, worked = [], 0
    for name, (_, path, ends) in found.items():
        try:
            data = _read(path)
            if not on and not _has(data):
                worked += 1
                continue
            new = _without(data)
            if on:
                hooks = dict(new.get("hooks") or {})
                for event in ("PreToolUse", *ends):
                    when = "before" if event == "PreToolUse" else "after"
                    hooks[event] = [*(hooks.get(event) or []), {
                        "matcher": "Bash",
                        "hooks": [{"type": "command", "command": _command(when, name),
                                   "timeout": 15}]}]
                new["hooks"] = hooks
            if new != data:
                _save(path, new)
            worked += 1
        except (OSError, ValueError):
            failed.append(name)
    if failed and not worked:
        raise ValueError("Epura can’t read the agents’ settings, so it changed nothing")
