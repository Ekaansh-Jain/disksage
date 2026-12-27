"""What Epura may do on its own. Everything here starts turned off.

  sort        file new downloads into folders, after they've waited a while
  keep_free   when the disk gets fuller than you like, delete caches that apps
              make again (nothing else, and never an open app's)
  trash_days  delete things Epura moved to the Trash, once they've been there
              that many days (nothing you put there yourself, and nothing from
              before you turned this on)
  leftovers   notice when an app is gone and say what it left behind

One LaunchAgent wakes once an hour, and when Downloads or Applications
changes. It exists only while something here is on. Each job stands alone: one
that fails is written down, and the others still run.
"""

from __future__ import annotations

import contextlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field

from . import downloads, history, ignore, leftovers, rules, safety, watch
from .classify import human
from .config import CONFIG_DIR
from .models import STATE_DIR

HOME = os.path.expanduser("~")
CONFIG = os.path.join(CONFIG_DIR, "automatic.json")
STATE = os.path.join(STATE_DIR, "automatic.json")
LABEL = "epura.automatic"
AGENT = os.path.join(HOME, "Library/LaunchAgents", f"{LABEL}.plist")
LOG = os.path.join(STATE_DIR, "automatic.log")
GB = 1_000_000_000
WAITS = (0, 3600, 86400, 7 * 86400)
SOON = 150              # a file due this soon is waited for instead of left an hour
CLEAN_EVERY = 6 * 3600  # looking through the whole disk is work: not every hour
WORTH_TELLING = 50_000_000
GONE_FOR = 300          # an app missing for less may only be updating


@dataclass
class Settings:
    sort: bool = False
    wait: int = 3600
    since: float = 0.0      # sorting was turned on then; older downloads are yours to sort
    keep_free: int = 0      # bytes, 0 for off
    trash_days: int = 0     # 0 for off
    trash_since: float = 0.0   # emptying was turned on then; what was there before stays
    leftovers: bool = False
    tell: bool = True

    @property
    def on(self) -> bool:
        return bool(self.sort or self.keep_free or self.trash_days or self.leftovers)


@dataclass
class Notice:
    title: str
    body: str
    place: str = ""         # the screen it's about
    undo: str = ""          # the batch of moves that "Undo" puts back


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


def load() -> Settings:
    """The saved choices. Anything unreadable counts as off, never as on."""
    data, found = _read(CONFIG), Settings()

    def number(key, low, high):
        value = data.get(key)
        good = isinstance(value, (int, float)) and not isinstance(value, bool)
        return value if good and low <= value <= high else getattr(found, key)
    found.sort = data.get("sort") is True
    found.leftovers = data.get("leftovers") is True
    found.tell = data.get("tell") is not False
    found.wait = int(number("wait", 0, 90 * 86400))
    found.since = float(number("since", 0, 1e11))
    found.keep_free = int(number("keep_free", GB, 10_000 * GB))
    found.trash_days = int(number("trash_days", 1, 3650))
    found.trash_since = float(number("trash_since", 0, 1e11))
    if found.trash_days and not found.trash_since:
        # Turned on before this was kept: not later than the file was written.
        with contextlib.suppress(OSError):
            found.trash_since = os.stat(CONFIG).st_mtime
    return found


def change(**values) -> Settings:
    """Save new choices, and start or stop the hourly run to match."""
    settings = load()
    if values.get("sort") and not settings.sort:
        settings.since = time.time()
    if values.get("trash_days") and not settings.trash_days:
        settings.trash_since = time.time()
    for key, value in values.items():
        if key not in ("sort", "wait", "keep_free", "trash_days", "leftovers", "tell"):
            raise ValueError(f"Unknown setting {key}.")
        setattr(settings, key, type(getattr(settings, key))(value))
    _write(CONFIG, asdict(settings))
    ok, message = schedule(settings)
    if not ok:
        raise ValueError(message)
    return settings


# ---- the hourly run ----

def program() -> list[str]:
    """What launchd starts. The app when there is one, so macOS shows Epura's
    name, asks for folders once, and Undo works from the notification."""
    from . import desktop
    for binary in (os.environ.get("EPURA_SIZER", ""),
                   os.path.join(HOME, "Applications/Epura.app/Contents/MacOS/Epura"),
                   "/Applications/Epura.app/Contents/MacOS/Epura"):
        try:
            with open(os.path.join(os.path.dirname(os.path.dirname(binary)), "Info.plist"),
                      "rb") as fh:
                info = plistlib.load(fh)
        except Exception:
            continue
        # An older app would open its window every hour instead.
        if info.get("CFBundleIdentifier") == desktop.IDENTIFIER and info.get("Automatic"):
            return [binary, "--automatic"]
    prefix = [] if getattr(sys, "frozen", False) else ["-m", "epura"]
    return [watch.stable_python(), *prefix, "auto", "--run"]


def agent_plist(settings: Settings, command: list[str] | None = None) -> bytes:
    command = command or program()
    source = os.path.dirname(os.path.dirname(__file__))
    watched = ([downloads.DOWNLOADS] if settings.sort else []) + (
        ["/Applications"] if settings.leftovers else [])
    checkout = "-m" in command and os.path.isfile(os.path.join(source, "pyproject.toml"))
    return plistlib.dumps({
        "Label": LABEL,
        **({"EnvironmentVariables": {"PYTHONPATH": source}} if checkout else {}),
        "ProgramArguments": command,
        "AssociatedBundleIdentifiers": "com.ekaanshjain.epura",
        "StartInterval": 3600,
        "ThrottleInterval": 30,
        **({"WatchPaths": watched} if watched else {}),
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardOutPath": os.devnull,
        "StandardErrorPath": LOG,
    })


def schedule(settings: Settings, agent: str | None = None) -> tuple[bool, str]:
    agent = agent or AGENT
    domain = f"gui/{os.getuid()}"
    if not settings.on:
        if os.path.exists(agent):
            os.remove(agent)
            watch._launchctl("bootout", f"{domain}/{LABEL}")
        return True, ""
    if sys.platform != "darwin":
        return False, "Automatic care uses a macOS LaunchAgent; it’s only available on macOS."
    wanted = agent_plist(settings)
    with contextlib.suppress(OSError), open(agent, "rb") as fh:
        if fh.read() == wanted and _loaded(domain):
            return True, agent
    os.makedirs(os.path.dirname(agent), exist_ok=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    watch._launchctl("bootout", f"{domain}/{LABEL}")
    with open(agent, "wb") as fh:
        fh.write(wanted)
    done = watch._launchctl("bootstrap", domain, agent)
    if done is None or done.returncode != 0:
        why = (done.stderr.strip() if done else "") or "launchctl failed"
        return False, f"macOS didn’t start the hourly run ({why})."
    return True, agent


def _loaded(domain: str) -> bool:
    done = watch._launchctl("print", f"{domain}/{LABEL}")
    return done is not None and done.returncode == 0


def repair() -> str:
    """After an update or a move, point the hourly run at the Epura that's here
    now. Returns what's wrong when it can't be fixed."""
    settings = load()
    if not settings.on and not os.path.exists(AGENT):
        return ""
    ok, message = schedule(settings)
    return "" if ok else message


# ---- the jobs ----

@contextlib.contextmanager
def _only_one():
    """Yields False while another run is working."""
    import fcntl
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE + ".lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def state() -> dict:
    data = _read(STATE)
    for key, kind in (("done", list), ("problems", dict), ("apps", dict), ("gone", dict)):
        if not isinstance(data.get(key), kind):
            data[key] = kind()
    return data


def run(now: float | None = None, sleep=time.sleep) -> list[Notice]:
    """Everything that's turned on, once. Returns what's worth telling."""
    settings, notices = load(), []
    if not settings.on:
        schedule(settings)          # a leftover agent: nothing asks for it any more
        return []
    with _only_one() as alone:
        if not alone:
            return []
        data = state()
        jobs = [("sort", settings.sort, lambda: sort_new(settings, now, sleep)),
                ("trash", settings.trash_days, lambda: empty_old(settings, now)),
                ("free", settings.keep_free, lambda: make_room(settings, data, now)),
                ("apps", settings.leftovers, lambda: notice_gone(data, now))]
        for name, on, job in jobs:
            data["problems"].pop(name, None)
            if not on:
                continue
            try:
                for notice in job():
                    notices.append(notice)
                    data["done"].append({"when": time.time() if now is None else now,
                                         "job": name, **asdict(notice)})
            except Exception as exc:
                data["problems"][name] = str(exc) or type(exc).__name__
        data["done"] = data["done"][-50:]
        data["ran"] = time.time() if now is None else now
        _write(STATE, data)
    return notices if settings.tell else []


def arrived(path: str) -> float:
    """When a file landed in Downloads."""
    from . import xattrs
    st = os.lstat(path)
    return xattrs.added_time(path) or getattr(st, "st_birthtime", st.st_mtime)


def _open_files(paths: list[str]) -> set[str]:
    """The files some program has open: a torrent, a PDF you're reading."""
    found: set[str] = set()
    for start in range(0, len(paths), 500):
        part = paths[start:start + 500]
        try:
            out = subprocess.run(["lsof", "-w", "-F", "n", "--", *part], capture_output=True,
                                 text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        found.update(line[1:] for line in out.splitlines() if line.startswith("n"))
    return found


def due(settings: Settings, root: str, now: float) -> tuple[list, float]:
    """New downloads whose wait is over, and how long until the next one's is."""
    kept = downloads.kept_loose(root)
    ready, soonest = [], float("inf")
    for f in downloads.collect(root)[0]:
        if os.path.dirname(f.path) != root or f.path in kept or ignore.is_ignored(f.path):
            continue
        try:
            came, changed = arrived(f.path), os.lstat(f.path).st_mtime
        except OSError:
            continue
        if came < settings.since:
            continue
        left = came + settings.wait - now
        if settings.wait == 0:
            left = max(came, changed) + 60 - now       # long enough to be finished
        if left <= 0:
            ready.append(f)
        else:
            soonest = min(soonest, left)
    return ready, soonest


def sort_new(settings: Settings, now: float | None = None, sleep=time.sleep) -> list[Notice]:
    root = downloads.DOWNLOADS
    try:
        with os.scandir(root) as it:
            next(it, None)
    except FileNotFoundError:
        return []
    except OSError:
        raise ValueError("macOS doesn’t let Epura open Downloads. Allow it in System Settings "
                         "› Privacy & Security › Files & Folders.") from None
    batch = f"{int(time.time() if now is None else now)}-{os.getpid()}"
    done, book = [], rules.load()
    for _ in range(4):
        at = time.time() if now is None else now
        ready, soonest = due(settings, root, at)
        quiet = 60 if settings.wait == 0 else downloads.RECENT
        moves = downloads.plan_sort(ready, root, at, book, quiet=quiet)
        busy = _open_files([src for src, _ in moves])
        busy |= {os.path.realpath(p) for p in busy}
        moves = [m for m in moves if m[0] not in busy and os.path.realpath(m[0]) not in busy]
        problems: list[str] = []
        done += downloads.apply_sort(moves, root, auto=True, batch=batch, problems=problems)
        if soonest > SOON:
            break
        sleep(soonest + 1)
        if now is not None:
            now += soonest + 1
    if not done:
        return []
    into: dict[str, int] = {}
    for _, dst in done:
        name = os.path.basename(os.path.dirname(dst))
        into[name] = into.get(name, 0) + 1
    if len(done) == 1:
        src, dst = done[0]
        return [Notice(os.path.basename(src), f"Moved to {next(iter(into))}", "downloads", batch)]
    listed = sorted(into.items(), key=lambda kv: -kv[1])
    body = ", ".join(f"{n} to {name}" for name, n in listed[:3])
    if len(listed) > 3:
        body += f" and {sum(n for _, n in listed[3:])} more"
    return [Notice(f"Sorted {len(done)} downloads", body, "downloads", batch)]


def empty_old(settings: Settings, now: float | None = None) -> list[Notice]:
    """Delete what Epura moved to the Trash long enough ago. An item counts only
    while it's still the very file Epura put there, still in a Trash folder."""
    now = time.time() if now is None else now
    freed = count = 0
    failed = ""
    for run in history.runs():
        back = run.restored()
        for e in run.items:
            if e.action != "trashed" or not e.trash_id or e.path in back:
                continue
            if e.time < settings.trash_since:
                continue
            if now - e.time < settings.trash_days * 86400 or not _in_trash(e.trash_path):
                continue
            if history.file_id(e.trash_path) != e.trash_id:
                continue
            try:
                safety.delete(e.trash_path)
            except OSError as exc:
                failed = exc.strerror or str(exc)
                continue
            freed, count = freed + e.bytes, count + 1
    if failed and not count:
        raise ValueError(f"The Trash couldn’t be emptied ({failed}). Allow Epura in System "
                         "Settings › Privacy & Security › Full Disk Access.")
    if not count:
        return []
    return [Notice(f"{human(freed)} freed", f"{_items(count)} had been in the Trash for "
                   f"{settings.trash_days} days", "history")]


def _items(n: int) -> str:
    return f"{n} item{'' if n == 1 else 's'}"


def _in_trash(path: str) -> bool:
    folder = os.path.dirname(path)
    return folder == os.path.join(HOME, ".Trash") or (
        os.path.basename(folder) == str(os.getuid())
        and os.path.basename(os.path.dirname(folder)) == ".Trashes")


def make_room(settings: Settings, data: dict, now: float | None = None,
              dispatch=None) -> list[Notice]:
    now = time.time() if now is None else now
    free = shutil.disk_usage(HOME).free
    if free >= settings.keep_free:
        data.pop("warned", None)
        return []
    if 0 <= now - data.get("cleaned", 0) < CLEAN_EVERY:
        return []
    data["cleaned"] = now
    if dispatch is None:
        from .workspace import dispatch
    rows = dispatch({"mode": "cleanup"})["rows"]
    open_now = leftovers.running()
    picked, total = pick(rows, settings.keep_free - free, open_now)
    freed = 0
    if picked:
        result = dispatch({"mode": "cleanup", "ids": [r["direct"] for r in picked],
                           "paths": [r["path"] for r in picked], "confirm": "yes"})
        done = set(result["done"])
        picked = [r for r in picked if r["direct"] in done]
        freed = sum(r["size"] for r in picked)
    if freed:
        return [Notice(f"Cleared {human(freed)} of caches",
                       f"Your Mac was down to {human(free)}. Apps make these again.", "history")]
    if data.get("warned"):
        return []
    data["warned"] = True
    return [Notice(f"Only {human(free)} free", "There are no caches left to clear. "
                   "Epura can show you what else could go.", "overview")]


def pick(rows: list[dict], wanted: int, open_now) -> tuple[list[dict], int]:
    """The fewest, biggest caches that make enough room. Only ones on the
    built-in list, ticked by default, whose app is closed."""
    good = [r for r in rows if r.get("safe") and r.get("direct") and r.get("action")
            and not _in_use(r["path"], open_now)]
    picked, total = [], 0
    for row in sorted(good, key=lambda r: -r["size"]):
        if total >= wanted:
            break
        picked.append(row)
        total += row["size"]
    return picked, total


def _in_use(path: str, open_now) -> bool:
    inside = os.path.relpath(path, HOME).split(os.sep)
    common = {"Library", "Caches", "Application Support", "Developer", "Logs", ".cache", ".."}
    return any(open_now.uses(p) for p in inside if p not in common and any(
        c.isalpha() for c in p)) if (open_now.exact or open_now.words) else False


def measure(paths: list[str]) -> list[int]:
    from . import desktop, scan
    if not paths:
        return []
    return (desktop.native_sizes(paths, set(), scan.ScanProgress())
            or [scan.dir_size(p) if os.path.isdir(p) else scan.size_on_disk(os.lstat(p))
                for p in paths])


def notice_gone(data: dict, now: float | None = None) -> list[Notice]:
    """Compare the apps here with the ones here last time."""
    from . import apps
    now = time.time() if now is None else now
    found = [apps.read(p) for p in apps.paths()]
    if not found:
        return []                   # couldn't look: an empty list proves nothing
    known, notices = data["apps"], []
    here = {a.id for a in found if a.id}
    for bid in [b for b in data["gone"] if b in here]:
        del data["gone"][bid]       # installed again
    for a in found:
        if a.id and a.id.casefold() != apps.EPURA:
            known[a.id] = {"name": a.name, "names": a.names}
    for bid in [b for b in known if b not in here]:
        app = known[bid]
        if now - app.setdefault("missing", now) < GONE_FOR:
            continue
        del known[bid]
        if apps.still_installed(bid, found):
            continue
        gone = apps.left_behind(bid, app["name"], app["names"], measure, found)
        size = sum(p.size for p in gone.pieces)
        if size < WORTH_TELLING:
            continue
        data["gone"][bid] = {"name": app["name"], "names": app["names"], "when": now}
        notices.append(Notice(f"{app['name']} left {human(size)} behind",
                              "Its caches and saved files are still here.", "apps"))
    return notices


def forget_app(bundle_id: str) -> None:
    """Epura removed it and you chose what stays: don't bring it up again."""
    with _only_one() as alone:
        if alone:
            data = state()
            if data["apps"].pop(bundle_id, None) or data["gone"].pop(bundle_id, None):
                _write(STATE, data)


@dataclass
class View:
    """What the window shows about all this."""
    settings: dict = field(default_factory=dict)
    done: list = field(default_factory=list)
    problems: dict = field(default_factory=dict)
    ran: float = 0.0


def view() -> View:
    data = state()
    watch.adopt()
    problem = repair()
    problems = dict(data["problems"]) | ({"run": problem} if problem else {})
    return View(asdict(load()), data["done"][::-1], problems, float(data.get("ran", 0) or 0))
