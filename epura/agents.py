"""What your coding agents are doing, and what they leave behind.

Claude Code and Codex keep a log of every session on this Mac. This reads
those logs and Git, never the network, and never changes them. It shows no
more than they say: when a log doesn't tell, neither does Epura.

  - who is working, who waits for you, who has finished (Claude Code writes
    its state down; for Codex it follows from tasks begun and ended);
  - which files a session made, changed or deleted, also through commands;
  - two agents at work in one folder, where one can undo the other's work;
  - copies of a project (git worktrees) agents made and left. One can go only
    when nothing in it would be lost.
"""

from __future__ import annotations

import contextlib
import glob
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

from . import projects, safety, scan

HOME = scan.HOME
CLAUDE = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
CODEX = os.environ.get("CODEX_HOME") or os.path.join(HOME, ".codex")
NAMES = {"claude": "Claude Code", "codex": "Codex"}
DAYS = 14               # older sessions are history, not something to look after
MOST = 60
HEAD, TAIL = 64 * 1024, 256 * 1024
MB = 1024 * 1024
# A task that began and never ended, with nothing written for this long, was
# cut off: nobody writes that down.
SILENT = 30 * 60
TEMPORARY = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")


@dataclass
class Session:
    id: str
    tool: str                   # claude | codex
    title: str = ""
    named: bool = False         # a title it was given, not just its first message
    folder: str = ""            # where it works
    root: str = ""              # the project (or copy of it) that folder is in
    project: str = ""           # the project's name
    copy: str = ""              # the copy's name, when it works in one
    branch: str = ""
    state: str = "finished"     # waiting | working | open | finished
    since: float = 0.0          # when that state began
    started: float = 0.0
    pid: int = 0
    why: str = ""               # what it waits for
    shares: list[str] = field(default_factory=list)   # others at work in the same folder
    log: str = ""
    earlier: list[str] = field(default_factory=list)  # logs of the same work, before this one

    @property
    def live(self) -> bool:
        return self.state != "finished"


# ---- reading logs ----

def moment(text) -> float:
    if isinstance(text, (int, float)):
        return float(text) / (1000 if text > 1e11 else 1)
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _objects(data: bytes) -> list[dict]:
    out = []
    for line in data.split(b"\n"):
        if not line.startswith(b"{"):
            continue
        with contextlib.suppress(ValueError):    # half a line, or one still being written
            made = json.loads(line)
            if isinstance(made, dict):
                out.append(made)
    return out


def ends(path: str) -> tuple[list[dict], list[dict]]:
    """The first and last entries of a log. Some are hundreds of megabytes, and
    a single line can be several, so the end grows until it says something."""
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        head = fh.read(HEAD)
        if b"\n" not in head:
            head += fh.readline(8 * MB)
        first = _objects(head)
        tail = TAIL
        while True:
            start = max(0, size - tail)
            fh.seek(start)
            last = _objects(fh.read())
            if start == 0 or tail >= 16 * MB or any("timestamp" in o for o in last):
                return first, last
            tail *= 8


def temporary(path: str) -> bool:
    return (path + "/").startswith(TEMPORARY) and not (
        _under(path, HOME) or _under(path, os.path.realpath(HOME)))


def _content(entry: dict):
    message = entry.get("message")
    return message.get("content") if isinstance(message, dict) else None


def _said(entry: dict) -> str:
    """What you typed, if this entry is that."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain"):
        return ""
    if entry.get("isCompactSummary"):
        return ""
    return _plain(_content(entry))


def _plain(content) -> str:
    if isinstance(content, list):
        content = next((c.get("text") for c in content
                        if isinstance(c, dict) and c.get("type") in ("text", "input_text")), "")
    text = (content or "").strip() if isinstance(content, str) else ""
    # Instructions a tool puts in front of what you typed.
    return "" if text.startswith(("<", "# AGENTS", "Caveat:", "[Request interrupted")) else text


def brief(text: str, most: int = 80) -> str:
    line = " ".join(text.split())
    return line if len(line) <= most else line[:most].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def place(folder: str) -> tuple[str, str, str]:
    """(root, project, copy) for the folder an agent works in, from Git's own
    files. A linked worktree has a file where the project has a folder."""
    if not folder:
        return "", "", ""
    at = folder
    while at not in ("/", "") and at != HOME:
        git = os.path.join(at, ".git")
        if os.path.isdir(git):
            return at, os.path.basename(at), ""
        if os.path.isfile(git):
            with contextlib.suppress(OSError), open(git, encoding="utf-8") as fh:
                m = re.match(r"gitdir:\s*(.+?)/\.git/worktrees/[^/]+/?\s*$", fh.read(4096))
                if m:
                    return at, os.path.basename(m.group(1)), os.path.basename(at)
            return at, os.path.basename(at), ""
        at = os.path.dirname(at)
    # Gone since, but the path still tells which project it was a copy of.
    m = re.match(r"(.+?)/\.claude/worktrees/([^/]+)", folder)
    if m:
        return "", os.path.basename(m.group(1)), m.group(2)
    return ("", "" if folder == HOME else os.path.basename(folder), "")


# ---- Claude Code ----

def _running() -> dict[int, tuple[str, str]]:
    """Every process: its start, in UTC like the logs, and its program."""
    try:
        out = subprocess.run(["/bin/ps", "-axo", "pid=,lstart=,comm="], capture_output=True,
                             text=True, timeout=10,
                             env={**os.environ, "TZ": "UTC", "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for line in out.splitlines():
        parts = line.split(None, 6)
        if len(parts) == 7 and parts[0].isdigit():
            found[int(parts[0])] = (" ".join(parts[1:6]), os.path.basename(parts[6]))
    return found


def claude_live(running: dict[int, tuple[str, str]]) -> dict[str, dict]:
    """The sessions that are open now, by id. A record outlives a crash, and its
    process number may be another program's by now."""
    live = {}
    for path in glob.glob(os.path.join(CLAUDE, "sessions", "*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                record = json.load(fh)
            pid, name = int(record["pid"]), str(record["sessionId"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if pid not in running:
            continue
        began = " ".join(str(record.get("procStart") or "").split())
        if began and began != running[pid][0]:
            continue
        old = live.get(name)
        if not old or moment(record.get("updatedAt") or 0) >= moment(old.get("updatedAt") or 0):
            live[name] = record
    return live


def _asking(entries: list[dict]) -> str:
    """A question put to you that has no answer yet."""
    open_calls: dict[str, str] = {}
    for e in entries:
        content = _content(e) if e.get("type") in ("assistant", "user") \
            and not e.get("isSidechain") else None
        for part in content if isinstance(content, list) else ():
            if not isinstance(part, dict):
                continue
            if part.get("type") == "tool_use" and part.get("name") in (
                    "AskUserQuestion", "ExitPlanMode"):
                open_calls[part.get("id")] = part["name"]
            elif part.get("type") == "tool_result":
                open_calls.pop(part.get("tool_use_id"), None)
    if not open_calls:
        return ""
    return "Has a plan for you to approve" if "ExitPlanMode" in open_calls.values() \
        else "Asked you a question"


def claude_session(path: str, record: dict | None = None) -> Session | None:
    first, last = ends(path)
    s = Session(os.path.splitext(os.path.basename(path))[0], "claude", log=path)
    both = first + last
    for key in ("customTitle", "aiTitle", "agentName"):
        s.title = next((e[key] for e in reversed(both) if e.get(key)), "")
        if s.title:
            break
    prompt = next((t for e in both if (t := _said(e))), "")
    if not s.title and not prompt and not record:
        return None                 # opened and closed again, or not a conversation
    s.named = bool(s.title)
    s.title = brief(s.title or prompt or "New session")
    talk = [e for e in last if e.get("type") in ("user", "assistant") and e.get("timestamp")]
    s.folder = next((e["cwd"] for e in reversed(both) if e.get("cwd")), "")
    s.branch = next((e["gitBranch"] for e in reversed(both) if e.get("gitBranch")), "")
    s.started = next((moment(e["timestamp"]) for e in first if e.get("timestamp")), 0.0)
    s.since = moment(talk[-1]["timestamp"]) if talk else os.path.getmtime(path)
    if record:
        status = str(record.get("status") or "").lower()
        s.pid = int(record["pid"])
        s.folder = str(record.get("cwd") or s.folder)
        asked = _asking(last)
        if record.get("waitingFor") or "wait" in status or asked:
            s.state = "waiting"
            s.why = asked or _waits(str(record.get("waitingFor") or ""))
        else:
            s.state = "working" if status == "busy" else "open"
        s.since = moment(record.get("statusUpdatedAt") or 0) or s.since
    return s


def _waits(why: str) -> str:
    low = why.lower()
    if "permission" in low or "approv" in low:
        return "Needs your OK to go on"
    return brief(why[:1].upper() + why[1:], 60) if why else "Waits for your answer"


def claude_sessions(running, oldest: float) -> list[Session]:
    live = claude_live(running)
    out = []
    for path in _newest(glob.glob(os.path.join(CLAUDE, "projects", "*", "*.jsonl")), oldest,
                        keep=live):
        name = os.path.splitext(os.path.basename(path))[0]
        with contextlib.suppress(OSError):
            if s := claude_session(path, live.pop(name, None)):
                out.append(s)
    # Just opened: nothing has been written about it yet.
    for name, record in live.items():
        out.append(Session(name, "claude", "New session", str(record.get("cwd") or ""),
                           state="open", pid=int(record["pid"]),
                           since=moment(record.get("startedAt") or 0),
                           started=moment(record.get("startedAt") or 0)))
    return out


def _newest(paths, oldest: float, keep=(), most: int = 0) -> list[str]:
    dated = []
    for path in paths:
        with contextlib.suppress(OSError):
            when = os.path.getmtime(path)
            if when >= oldest or os.path.splitext(os.path.basename(path))[0] in keep:
                dated.append((when, path))
    return [p for _, p in sorted(dated, reverse=True)[:most or None]]


# ---- Codex ----

def _codex_titles() -> dict[str, str]:
    titles = {}
    with contextlib.suppress(OSError), open(os.path.join(CODEX, "session_index.jsonl"), "rb") as fh:
        for e in _objects(fh.read()):
            if e.get("id") and e.get("thread_name"):
                titles[e["id"]] = str(e["thread_name"])
    return titles


def codex_session(path: str, titles: dict[str, str], running: bool, now: float) -> Session | None:
    first, last = ends(path)
    first, last = ([e for e in part if isinstance(e.get("payload"), dict)] for part in (first, last))
    meta = next((e["payload"] for e in first if e.get("type") == "session_meta"), None)
    # Its reviewers and helpers have logs of their own.
    if not meta or meta.get("parent_thread_id") or isinstance(meta.get("source"), dict) \
            or meta.get("thread_source") not in (None, "user"):
        return None
    s = Session(str(meta.get("id") or meta.get("session_id") or ""), "codex", log=path)
    if not s.id:
        return None
    prompt = ""
    for e in first + last:
        p = e["payload"]
        if e.get("type") == "turn_context" and p.get("cwd"):
            s.folder = p["cwd"]
        if not prompt and p.get("type") == "message" and p.get("role") == "user":
            prompt = _plain(p.get("content"))
    s.folder = s.folder or str(meta.get("cwd") or "")
    s.named = bool(titles.get(s.id))
    s.title = brief(titles.get(s.id) or prompt)
    if not s.title:
        return None
    s.branch = str(meta["git"].get("branch") or "") if isinstance(meta.get("git"), dict) else ""
    s.started = moment(meta.get("timestamp") or 0)
    s.since = next((moment(e["timestamp"]) for e in reversed(last) if e.get("timestamp")),
                   os.path.getmtime(path))
    begun = 0.0
    for e in last:
        kind = e["payload"].get("type")
        if kind == "task_started":
            begun = moment(e.get("timestamp") or 0) or s.since
        elif kind in ("task_complete", "turn_aborted"):
            begun = 0.0
    if running and begun and now - os.path.getmtime(path) < SILENT:
        s.state, s.since = "working", begun
    return s


def codex_sessions(running, oldest: float, now: float) -> list[Session]:
    titles = _codex_titles()
    alive = any(name == "codex" for _, name in running.values())
    out = []
    logs = glob.glob(os.path.join(CODEX, "sessions", "*", "*", "*", "*.jsonl"))
    for path in _newest(logs, oldest):
        with contextlib.suppress(OSError):
            if s := codex_session(path, titles, alive, now):
                out.append(s)
    return out


# ---- everything together ----

ORDER = ("waiting", "working", "open", "finished")


def sessions(now: float | None = None, days: int = DAYS) -> list[Session]:
    now = now or time.time()
    running = _running()
    oldest = now - days * 86400
    out = claude_sessions(running, oldest) + codex_sessions(running, oldest, now)
    for s in out:
        s.root, s.project, s.copy = place(s.folder)
        s.branch = "" if s.branch == "HEAD" else s.branch
    out = _together(sorted(out, key=lambda s: (ORDER.index(s.state), -s.since)))
    if days == DAYS:
        # Runs that scripts start in temporary folders aren't yours to look after.
        out = [s for s in out if s.live or not temporary(s.folder)][:MOST]
    for s in out:
        # In the home folder everybody "shares" everything, which says nothing.
        if s.state in ("working", "waiting") and s.root:
            s.shares = [o.id for o in out if o is not s and o.root == s.root
                        and o.state in ("working", "waiting")]
    return out


def _together(found: list[Session]) -> list[Session]:
    """Going on with a session starts another log with the same title. The
    newest one stands for all of them. Two that only begin with the same words
    are two."""
    seen: dict[tuple, Session] = {}
    out = []
    for s in found:
        key = (s.tool, s.title, s.project)
        first = seen.get(key) if s.named else None
        if first and not s.live:
            first.earlier.append(s.log)
            first.started = min(first.started or s.started, s.started or first.started)
            continue
        if s.named:
            seen.setdefault(key, s)
        out.append(s)
    return out


def find(name: str, days: int = 3650) -> Session | None:
    """One session by its id. Never a path the window made up."""
    if not re.fullmatch(r"[\w-]{8,80}", name or ""):
        return None
    return next((s for s in sessions(days=days) if s.id == name), None)


# ---- what one session did ----

_EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_TESTS = re.compile(
    r"(?:^|[\s;&|(/])(?:pytest|py\.test|jest|vitest|rspec|tox|nox|xcodebuild\s[^;&|]*\btest"
    r"|(?:npm|yarn|pnpm|bun)\s+(?:run\s+)?test|(?:go|cargo|swift)\s+test|make\s+(?:test|check)"
    r"|python[\d.]*\s+-m\s+unittest)(?=$|[\s;&|):])")


@dataclass
class Work:
    files: dict[str, tuple[str, float]] = field(default_factory=dict)   # made|changed|deleted
    more: int = 0           # files its log only counts
    tests: int = 0
    tested: float = 0.0
    failed: bool = False    # the last test run reported an error

    def note(self, path: str, what: str, when: float) -> None:
        old = self.files.get(path)
        if old and what == "changed" and old[0] == "made":
            what = "made"                   # made here, then worked on
        if old and what == "deleted" and old[0] == "made":
            del self.files[path]            # came and went
            return
        self.files.pop(path, None)
        self.files[path] = (what, when)


def work(s: Session) -> Work:
    done = Work()
    if not s.log:
        return done
    logs = []
    for log in [*reversed(s.earlier), s.log]:
        logs.append(log)
        if s.tool == "claude":          # its helpers write logs of their own
            logs += sorted(glob.glob(os.path.join(os.path.splitext(log)[0], "**", "*.jsonl"),
                                     recursive=True))
    for log in logs:
        with contextlib.suppress(OSError), open(log, "rb") as fh:
            (_claude_work if s.tool == "claude" else _codex_work)(fh, done, s.folder)
    return done


def _full(path, folder: str) -> str:
    return os.path.normpath(os.path.join(folder or "/", str(path)))


def _claude_work(lines, done: Work, folder: str) -> None:
    edits: dict[str, tuple[str, str, float]] = {}
    tests: set[str] = set()
    for line in lines:
        # Most of a log is what was read and said. Only these can matter.
        if not (b'"tool_use"' in line or b'"tool_result"' in line or b'"bashEditDiff"' in line):
            continue
        if b'"tool_use"' not in line and b'"bashEditDiff"' not in line and not (edits or tests):
            continue
        with contextlib.suppress(ValueError):
            e = json.loads(line)
            if not isinstance(e, dict):
                continue
            when, at = moment(e.get("timestamp") or 0), e.get("cwd") or folder
            shell = e.get("bashEditDiff")
            if isinstance(shell, dict):
                new, gone = set(shell.get("createdFiles") or ()), set(shell.get("deletedFiles") or ())
                for path in dict.fromkeys([*(shell.get("changedFiles") or ()), *new, *gone]):
                    done.note(_full(path, at),
                              "made" if path in new else "deleted" if path in gone else "changed",
                              when)
                more = shell.get("moreFiles")
                done.more += more if isinstance(more, int) else 0
            content = _content(e)
            for part in content if isinstance(content, list) else ():
                if not isinstance(part, dict):
                    continue
                call = part.get("input") if isinstance(part.get("input"), dict) else {}
                if part.get("type") == "tool_use":
                    path = call.get("file_path") or call.get("notebook_path")
                    if part.get("name") in _EDITS and path:
                        edits[part.get("id")] = (_full(path, at), part["name"], when)
                    elif part.get("name") == "Bash" and _TESTS.search(str(call.get("command") or "")):
                        tests.add(part.get("id"))
                        done.tests, done.failed = done.tests + 1, False
                        done.tested = when or done.tested       # some entries have no time
                elif part.get("type") == "tool_result":
                    name = part.get("tool_use_id")
                    if name in edits:
                        path, how, began = edits.pop(name)
                        if not part.get("is_error"):
                            result = e.get("toolUseResult")
                            made = how == "Write" and isinstance(result, dict) \
                                and result.get("type") == "create"
                            done.note(path, "made" if made else "changed", began)
                    elif name in tests:
                        tests.discard(name)
                        done.failed = bool(part.get("is_error"))


def _codex_work(lines, done: Work, folder: str) -> None:
    kinds = {"add": "made", "delete": "deleted"}
    for line in lines:
        if not (b'"FileChange"' in line or b'"patch_apply_end"' in line
                or b'"CommandExecution"' in line):
            continue
        with contextlib.suppress(ValueError):
            e = json.loads(line)
            p = e.get("payload") if isinstance(e, dict) else None
            if not isinstance(p, dict):
                continue
            when = moment(e.get("timestamp") or 0)
            item = p.get("item") if isinstance(p.get("item"), dict) else p
            if item.get("type") in ("FileChange", "patch_apply_end"):
                if str(item.get("status") or "").lower() in ("failed", "declined") \
                        or item.get("success") is False:
                    continue
                changes = item.get("changes")
                if isinstance(changes, dict):
                    changes = [{**(c if isinstance(c, dict) else {}), "path": path}
                               for path, c in changes.items()]
                for c in changes if isinstance(changes, list) else ():
                    if isinstance(c, dict) and c.get("path"):
                        kind = c.get("type") or c.get("kind")
                        if isinstance(kind, dict):
                            kind = kind.get("type")
                        if not kind:            # {"add": {…}}
                            kind = next((k for k in ("add", "delete", "update") if k in c), "")
                        done.note(_full(c["path"], folder), kinds.get(kind, "changed"), when)
            elif item.get("type") == "CommandExecution" and p.get("type") == "item_completed":
                command = item.get("command")
                command = " ".join(map(str, command)) if isinstance(command, list) else str(command)
                if _TESTS.search(command):
                    done.tests, done.tested = done.tests + 1, when or done.tested
                    code = item.get("exit_code", item.get("exitCode"))
                    done.failed = str(item.get("status") or "").lower() == "failed" \
                        or isinstance(code, int) and code != 0


def _under(path: str, folder: str) -> bool:
    return bool(folder) and path.startswith(folder.rstrip(os.sep) + os.sep)


def details(s: Session) -> dict:
    """Everything about one session that takes a moment to find out."""
    done = work(s)
    inside, outside = [], []
    for path, (what, when) in reversed(done.files.items()):
        # Its scratch files, and its own notes about you, aren't your files.
        if temporary(path) or _under(path, CLAUDE) or _under(path, CODEX):
            continue
        home = s.root or (s.folder if s.folder != HOME else "")
        (inside if not home or _under(path, home) else outside).append(
            dict(path=path, name=os.path.relpath(path, home) if home and _under(path, home)
                 else path, what=what, when=when))
    both = []
    for other in s.shares:
        if o := find(other):
            theirs = work(o).files
            both += [f["name"] for f in inside if f["path"] in theirs]
    return dict(id=s.id, files=inside, outside=outside, more=done.more, tests=done.tests,
                tested=done.tested, failed=done.failed, both=sorted(set(both)), git=standing(s.root))


# ---- Git ----

def _git(root: str, *args: str, timeout: float = 20) -> tuple[int, str]:
    # A project can name programs for Git to run. Looking must not run them.
    return projects._git(root, "-c", "core.fsmonitor=false", *args, timeout=timeout)


def standing(root: str) -> dict | None:
    """Whether the work in a folder is anywhere else yet."""
    if not root or not os.path.exists(os.path.join(root, ".git")):
        return None
    code, status = _git(root, "status", "--porcelain", "-z", "--untracked-files=normal", timeout=60)
    if code != 0:
        return None
    code, names = _git(root, "remote")
    remote = code == 0 and bool(names.strip())
    code, ahead = _git(root, "rev-list", "--count", "HEAD", "--not", "--remotes")
    _, branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    return dict(uncommitted=len(_status(status)), remote=remote, branch=branch.strip(),
                unpushed=int(ahead) if code == 0 and ahead.strip().isdigit() else 0)


def _status(text: str) -> list[tuple[str, str]]:
    """`git status --porcelain -z`: (what, path). A rename has its old name in
    a field of its own."""
    parts, out = text.split("\0"), []
    while parts:
        part = parts.pop(0)
        if len(part) < 4:
            continue
        if part[0] in "RC" and parts:
            parts.pop(0)
        out.append((part[:2], part[3:]))
    return out


EMPTY = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"     # Git's name for "no files at all"


def base(root: str) -> tuple[str, str]:
    """What "changed" is measured from, and that in words: where this branch
    left the main one, or the last commit when it is the main one."""
    code, head = _git(root, "rev-parse", "--verify", "-q", "HEAD")
    if code != 0:
        return EMPTY, "Nothing is committed yet"
    head = head.strip()
    code, name = _git(root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    for main in ([name.strip()] if code == 0 and name.strip() else []) + [
            "origin/main", "origin/master", "main", "master"]:
        code, fork = _git(root, "merge-base", "HEAD", main)
        if code == 0 and fork.strip():
            if fork.strip() == head:
                break
            return fork.strip(), f"Since it left {main.removeprefix('origin/')}"
    return head, "Not committed yet"


def changes(root: str) -> dict:
    """Every file that differs from `base`, committed or not, and new ones."""
    start, words = base(root)
    out = {}
    code, text = _git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--numstat",
                      "-z", start, timeout=60)
    if code != 0:
        raise ValueError("Git couldn’t read this project")
    for line in text.split("\0"):
        added, _, rest = line.partition("\t")
        gone, _, path = rest.partition("\t")
        if path:
            out[path] = dict(path=path, what="changed", added=int(added) if added.isdigit() else -1,
                             removed=int(gone) if gone.isdigit() else -1)
    _, text = _git(root, "diff", "--no-ext-diff", "--no-renames", "--name-status", "-z", start,
                   timeout=60)
    parts = text.split("\0")
    for mark, path in zip(parts[::2], parts[1::2], strict=False):
        if path in out:
            out[path]["what"] = {"A": "made", "D": "deleted"}.get(mark[:1], "changed")
    _, text = _git(root, "ls-files", "--others", "--exclude-standard", "-z", timeout=60)
    for path in filter(None, text.split("\0")):
        out[path] = dict(path=path, what="made", removed=0, added=_lines(os.path.join(root, path)))
    return dict(since=words, files=sorted(out.values(), key=lambda f: f["path"].lower()))


def _lines(path: str) -> int:
    """How long a new file is, or -1 for one that isn't text."""
    try:
        if os.path.islink(path) or os.path.getsize(path) > 5 * MB:
            return -1
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return -1
    return -1 if b"\0" in data[:8000] else data.count(b"\n") + (not data.endswith(b"\n") and bool(data))


MOST_LINES = 3000


def diff(root: str, path: str) -> dict:
    """The changed lines of one file on the list above, and nothing else."""
    listed = next((f for f in changes(root)["files"] if f["path"] == path), None)
    if not listed:
        raise ValueError("That file isn’t changed any more")
    start, _ = base(root)
    options = ("diff", "--no-ext-diff", "--no-textconv", "--no-color")
    code, text = _git(root, *options, "--no-renames", start, "--", ":(literal)" + path)
    if not text.strip() and listed["what"] == "made":
        # Exit status 1 only says that they differ.
        code, text = _git(root, *options, "--no-index", "--", "/dev/null", path)
        code = 0 if code == 1 else code
    if code != 0:
        raise ValueError("Git couldn’t read this file")
    lines = text.splitlines()
    begin = next((i for i, line in enumerate(lines) if line.startswith("@@")), None)
    if begin is None:
        return dict(path=path, lines=[], cut=False)      # not text, or only its permissions
    lines = [line[:2000] for line in lines[begin:]]
    return dict(path=path, lines=lines[:MOST_LINES], cut=len(lines) > MOST_LINES)


# ---- copies of a project ----

@dataclass
class Copy:
    path: str
    project: str
    main: str
    branch: str = ""
    size: int = 0
    used: float = 0.0
    blocked: str = ""       # why it stays

    @property
    def name(self) -> str:
        return os.path.basename(self.path)


def _worktrees(main: str) -> list[dict]:
    code, text = _git(main, "worktree", "list", "--porcelain", "-z")
    if code != 0:                       # -z needs Git 2.36
        code, text = _git(main, "worktree", "list", "--porcelain")
        text = text.replace("\n", "\0")
    out = []
    for block in text.split("\0\0") if code == 0 else ():
        entry = {}
        for line in block.strip("\0").split("\0"):
            key, _, value = line.partition(" ")
            entry[key] = value or True
        if isinstance(entry.get("worktree"), str):
            out.append(entry)
    return out[1:]                      # the first is the project itself


def _made_by_agent(path: str, used: dict[str, float]) -> bool:
    return "/.claude/worktrees/" in path or _under(path, os.path.join(CODEX, "worktrees")) \
        or path in used


def _keeps(path: str, entry: dict, live: set[str]) -> str:
    """Why a copy can't go, or "" when nothing in it would be lost. Its commits
    are in the project; what isn't committed is only here."""
    if any(f == path or _under(f, path) for f in live):
        return "An agent has it open"
    if "locked" in entry:
        return "It’s locked in Git"
    state = projects.git_state(path)
    if state is None or state.error:
        return state.error if state else "Git couldn’t read it"
    if state.uncommitted:
        n = state.uncommitted
        return f"{n} change{'s aren’t' if n != 1 else ' isn’t'} committed"
    if state.not_in_git:
        name = state.not_in_git[0].rstrip("/")
        more = len(state.not_in_git) - 1
        return f"Git doesn’t have {name}" + (f" and {more} more" if more else "")
    if "detached" in entry:
        code, kept = _git(path, "for-each-ref", "--contains", "HEAD", "--count=1",
                          "refs/heads", "refs/remotes", "refs/tags")
        if code != 0 or not kept.strip():
            return "Its commits aren’t on any branch"
    if safety.in_synced_folder(path):
        return "Synced across devices"
    ok, reason = safety.is_safe_to_trash(path)
    return "" if ok else reason


def _open_folders() -> set[str]:
    """The folder every one of your programs is in, so a copy with a terminal,
    a server or an agent in it stays."""
    try:
        out = subprocess.run(["/usr/sbin/lsof", "-w", "-a", "-u", str(os.getuid()), "-d", "cwd",
                              "-Fn"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line[1:] for line in out.splitlines() if line.startswith("n/")}


def copies(measure=None, only=None) -> list[Copy]:
    used: dict[str, float] = {}
    mains: dict[str, str] = {}
    running = sessions(days=3650)
    live = {os.path.realpath(s.folder) for s in running if s.live and s.folder} | _open_folders()
    for s in running:
        folder = s.root or s.folder
        if not folder:
            continue
        used[os.path.realpath(folder)] = max(used.get(os.path.realpath(folder), 0), s.since)
        root, _, copy = place(folder)
        main = _main(root) if copy and root else root or re.sub(r"/\.claude/worktrees/.*", "", folder)
        if main and os.path.isdir(os.path.join(main, ".git")):
            mains[os.path.realpath(main)] = main
    for path in glob.glob(os.path.join(CODEX, "worktrees", "*", "*")):
        if main := _main(path):
            mains[os.path.realpath(main)] = main
    found = []
    for main in mains.values():
        for entry in _worktrees(main):
            path = os.path.realpath(entry["worktree"])
            if os.path.isdir(path) and _made_by_agent(path, used) and (not only or path in only):
                found.append((path, main, entry))

    def one(item) -> Copy:
        path, main, entry = item
        branch = str(entry.get("branch") or "").removeprefix("refs/heads/")
        when = used.get(path, 0.0) or projects.project_last_touched(os.path.join(path, "x"))
        return Copy(path, os.path.basename(main), main, branch, 0, when, _keeps(path, entry, live))

    with ThreadPoolExecutor(max_workers=6) as pool:
        out = list(pool.map(one, found))
    sizes = measure([c.path for c in out]) if measure and out else None
    for i, c in enumerate(out):
        c.size = sizes[i] if sizes else scan.dir_size(c.path)
    return sorted(out, key=lambda c: (bool(c.blocked), -c.size))


def _main(root: str) -> str:
    """The project a linked worktree belongs to."""
    with contextlib.suppress(OSError), open(os.path.join(root, ".git"), encoding="utf-8") as fh:
        m = re.match(r"gitdir:\s*(.+?)/\.git/worktrees/[^/]+/?\s*$", fh.read(4096))
        if m:
            return m.group(1)
    return ""
