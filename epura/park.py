"""Park: quit big apps you aren't using, and bring them back later.

macOS already compresses memory nobody touches, then writes it to swap. What
it can't do is give it back: an app keeps its memory until it quits. So that is
all Park does, the way you would: it asks the app to quit, remembers it, and
reopens it when you say so.

The rules, in order of importance:

  1. Never force an app to quit. An app with unsaved work asks you about it, and
     if it stays open, it stays open.
  2. If epura can't check something, the answer is no.
  3. Nothing in use is offered: sound, calls, downloads, programs running inside
     it, busy apps, and the app epura itself runs in.
  4. A browser is offered only when its tabs are known to come back. That was
     tested, and it depends on settings (see _browser).
  5. Every check runs again just before the quit, on the same process.
  6. The shelf is written before the app is asked to quit, so a crash can't make
     epura forget what it closed.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import plistlib
import re
import tempfile
import time
from dataclasses import asdict, dataclass, field

from . import macapps
from .models import STATE_DIR

HOME = os.path.realpath(os.path.expanduser("~"))
SHELF = os.path.join(STATE_DIR, "parked.json")
SUPPORT = os.path.join(HOME, "Library/Application Support")

MIN_SIZE = 150 * 2**20      # smaller apps aren't worth closing
BUSY = 0.10                 # of one CPU core, over SAMPLE seconds
SAMPLE = 2.0
QUIT_SECONDS = 15           # then epura stops waiting; it never insists
ANSWER_SECONDS = 600        # to answer an app's question and still have it parked
RECENT = 2                  # the apps you used last are never suggested

CHROME = "com.google.Chrome"
FIREFOX = "org.mozilla.firefox"
_CHROME_PROFILE = re.compile(r"Default|Guest Profile|Profile \d+")

# Quitting these ends work that can't be seen from outside.
SYSTEM = {"com.apple.finder", "com.apple.dock", "com.apple.loginwindow",
          "com.apple.installer", "com.apple.SoftwareUpdate", "com.apple.systempreferences",
          "com.apple.MigrateAssistant", "com.apple.DiskUtility", "com.ekaanshjain.epura"}
HOSTS = {
    "a terminal": ("com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty",
                   "dev.warp.", "net.kovidgoyal.kitty", "org.alacritty", "com.github.wez.wezterm",
                   "co.zeit.hyper"),
    "a virtual machine or container app": (
        "com.parallels.", "com.vmware.", "com.utmapp.", "org.virtualbox.", "com.docker.",
        "dev.kdrag0n.", "dev.orbstack"),
    "an app that runs agents": ("com.openai.", "com.anthropic."),
    "a recorder": ("com.obsproject.", "com.apple.QuickTimePlayerX", "com.apple.screencaptureui"),
    "a call app": ("us.zoom.", "com.microsoft.teams", "com.apple.FaceTime", "com.cisco.webex",
                   "com.webex."),
}
# Browsers whose tabs haven't been tested to come back. Losing tabs is the one
# thing Park must not do, so these wait until they have been.
UNTESTED = ("com.brave.", "com.microsoft.edgemac", "company.thebrowser.", "com.vivaldi.",
            "com.operasoftware.", "org.chromium.", "com.google.Chrome.", "com.apple.Safari",
            "com.kagi.", "org.mozilla.", "app.zen-browser.", "net.waterfox.", "org.torproject.",
            "com.duckduckgo.", "ai.perplexity.", "com.openai.atlas")


def ram(n: int) -> str:
    """Memory is counted in units of 1,024, so a 16 GB Mac says 16 GB, as in
    Activity Monitor. (Disk space, everywhere else in epura, isn't.)"""
    return f"{n / 2**30:.1f} GB" if n >= 2**30 else f"{n / 2**20:.0f} MB"


@dataclass
class Candidate:
    app: macapps.App
    started: int
    held: int                       # memory charged to it and its helpers
    ram: int                        # about what quitting gives back in RAM
    count: int                      # processes
    blocked: str = ""               # why it can't be parked, or ""
    returns: bool = False           # it comes back where you left it
    note: str = ""
    arguments: tuple[str, ...] = ()
    recent: bool = False            # one of the apps you used last

    @property
    def suggested(self) -> bool:
        return not self.blocked and self.returns and not self.recent and self.ram >= MIN_SIZE

    @property
    def key(self) -> tuple:
        return (self.app.pid, self.started, self.app.path)


@dataclass
class Parked:
    name: str
    bundle_id: str
    path: str
    pid: int
    started: int
    when: float
    held: int = 0
    arguments: list[str] = field(default_factory=list)


@dataclass
class Result:
    parked: bool
    message: str
    left: list[str] = field(default_factory=list)   # helpers that didn't exit


# ---- the shelf ----

def load() -> list[Parked]:
    try:
        with open(SHELF, encoding="utf-8") as f:
            rows = json.load(f)
        return [Parked(**row) for row in rows]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError) as e:
        # Never overwrite a list epura can't read: it says what was closed.
        raise ValueError(f"Can't read the list of parked apps ({SHELF}): {e}") from e


def _save(rows: list[Parked]) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE_DIR, prefix="parked-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump([asdict(r) for r in rows], f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, SHELF)
    except BaseException:
        os.unlink(tmp)
        raise


@contextlib.contextmanager
def _locked():
    """One change to the shelf at a time: the window looks while a command parks."""
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(SHELF + ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _forget(entry: Parked) -> None:
    with _locked():
        _save([r for r in load() if (r.path, r.when) != (entry.path, entry.when)])


def shelf() -> list[Parked]:
    """Apps that are parked now. One you reopened yourself comes off the list;
    one that was still asking about unsaved work goes on once it has quit."""
    if not load():
        return []
    with _locked():
        rows = load()
        running = {a.path: a for a in macapps.apps()}
        keep, parked = [], []
        for row in rows:
            app = running.get(row.path)
            now = macapps.process(app.pid) if app else None
            if now is None:                 # a listed app without a process has quit
                parked.append(row)
                keep.append(row)
            elif ((now.pid, now.started) == (row.pid, row.started)
                  and time.time() - row.when < ANSWER_SECONDS):
                keep.append(row)            # asked to quit, hasn't yet
        if len(keep) != len(rows):
            _save(keep)
        return parked


# ---- can it be parked? ----

def _inside(path: str, folder: str) -> bool:
    return path.startswith(folder.rstrip("/") + "/")


def _bundle_ok(app: macapps.App) -> str:
    """Can it be opened again from where it is?"""
    if not app.path or not app.bundle_id:
        return "not a regular app"
    if _inside(app.path, "/Volumes") or "/AppTranslocation/" in app.path:
        return "runs from a disk image, so it might not be there to reopen"
    try:
        with open(os.path.join(app.path, "Contents/Info.plist"), "rb") as f:
            same = plistlib.load(f).get("CFBundleIdentifier") == app.bundle_id
    except (OSError, ValueError, plistlib.InvalidFileException):
        # iPhone and iPad apps keep theirs elsewhere.
        return "" if os.path.isdir(os.path.join(app.path, "Wrapper")) else "can't be reopened"
    return "" if same else "was updated or replaced since it opened"


def _guests(app: macapps.App, group: list[macapps.Proc]) -> list[str]:
    """Programs running inside an app that aren't part of it or of macOS."""
    # Chromium browsers can run from a clone of themselves in a private folder.
    clone = f"/{app.bundle_id}.code_sign_clone/"
    names = {os.path.basename(p.exe) or "a program" for p in group
             if not _inside(p.exe, app.path) and p.pid != app.pid
             and not (p.exe.startswith("/private/var/folders/") and clone in p.exe)
             and not p.exe.startswith(("/System/", "/usr/libexec/", "/Library/Apple/"))}
    return sorted(names)


def _chrome(pid: int) -> tuple[str, tuple[str, ...]]:
    """(why not, how to reopen it). `--restore-last-session` brings back one
    profile's windows. With two or more open, tested on Chrome, the others' tabs
    don't come back. Chrome's own lists lag behind (a new profile is missing
    from them for a while), so they can only add a reason to refuse: what counts
    is which profile folders it has files open in."""
    unknown = "epura can't tell which profiles are open", ()
    root = os.path.join(SUPPORT, "Google/Chrome")
    try:
        with open(os.path.join(root, "Local State"), encoding="utf-8") as f:
            saved = json.load(f)["profile"]
        listed, active = set(saved["info_cache"]), set(saved.get("last_active_profiles", []))
    except (OSError, ValueError, KeyError, TypeError):
        return unknown
    folders = {os.path.relpath(f, root).split("/")[0]
               for f in macapps.open_files(pid) or [] if _inside(f, root)}
    used = {f for f in folders if f in listed or _CHROME_PROFILE.fullmatch(f)}
    if not used:
        return unknown
    if len(used | active) > 1:
        return f"{len(used | active)} profiles are open, and only one would come back", ()
    return "", (f"--profile-directory={used.pop()}", "--restore-last-session")


def _firefox(pid: int) -> tuple[str, tuple[str, ...]]:
    """Firefox reopens its tabs only with its own setting on."""
    files = macapps.open_files(pid) or []
    # It locks its cache folder the same way, so look only where profiles are.
    used = {os.path.dirname(f) for f in files if os.path.basename(f) == ".parentlock"
            and _inside(f, os.path.join(SUPPORT, "Firefox"))}
    if len(used) != 1:
        return "epura can't tell which profile is open", ()
    folder = used.pop()
    try:
        with open(os.path.join(folder, "prefs.js"), encoding="utf-8", errors="replace") as f:
            on = re.search(r'^user_pref\("browser\.startup\.page", 3\);', f.read(), re.M)
    except OSError:
        on = None
    if not on:
        return "its tabs wouldn't come back: turn on Settings › General › " \
               "Open previous windows and tabs", ()
    return "", ()


def _browser(app: macapps.App) -> tuple[str, tuple[str, ...]] | None:
    if app.bundle_id == CHROME:
        return _chrome(app.pid)
    if app.bundle_id == FIREFOX:
        return _firefox(app.pid)
    if app.bundle_id.startswith(UNTESTED):
        return "epura hasn't been tested with this browser's tabs yet", ()
    return None


def _host(bundle_id: str) -> str:
    return next((what for what, ids in HOSTS.items() if bundle_id.startswith(ids)), "")


def look(sample: float | None = None) -> list[Candidate]:
    """Every app with a Dock icon, biggest first, and whether it can be parked."""
    sample = SAMPLE if sample is None else sample
    apps = macapps.apps()
    before = macapps.processes()
    time.sleep(sample)
    now = macapps.processes()
    mem = macapps.memory()
    awake, sound = macapps.awake_pids(), macapps.audio_pids()
    mine = macapps.ancestors(os.getpid())
    order = [n for n in macapps.recent_order() if n not in ("Finder", "Epura")]
    latest = set(order[:RECENT])
    groups: dict[int, list[macapps.Proc]] = {}
    for p in now.values():
        groups.setdefault(p.responsible, []).append(p)

    out = []
    for app in apps:
        main = now.get(app.pid)
        if main is None:
            continue
        group = groups.get(app.pid, [])
        if main not in group:
            group = [*group, main]
        held = sum(p.footprint for p in group)
        # Compressed memory takes less RAM than an app is charged for, so say
        # what quitting gives back, not the bigger number.
        ram = int(sum(min(p.resident, p.footprint)
                      + max(0, p.footprint - p.resident) / mem.ratio for p in group))
        cpu = sum(p.cpu - before[p.pid].cpu for p in group
                  if p.pid in before and before[p.pid].started == p.started)
        c = Candidate(app, main.started, held, ram, len(group), recent=app.name in latest)
        c.blocked = _why_not(app, group, apps, mine, awake, sound,
                             cpu / sample if sample else 0)
        if not c.blocked:
            browser = _browser(app)
            if browser:
                c.blocked, c.arguments = browser
                c.returns = not c.blocked
                c.note = "Tabs come back. Private windows don't."
            else:
                c.note = "Reopens, but maybe not where you left off. Save your work first."
        out.append(c)
    return sorted(out, key=lambda c: -c.held)


def _why_not(app, group, apps, mine, awake, sound, load) -> str:
    pids = {p.pid for p in group}
    if app.bundle_id in SYSTEM:
        return "part of macOS" if app.bundle_id.startswith("com.apple.") else "this is Epura"
    if not macapps.can_group() or awake is None:
        return "epura can't check what it's doing on this version of macOS"
    if pids & mine:
        return "epura is running inside it"
    if host := _host(app.bundle_id):
        return f"it's {host}: quitting could end work in progress"
    if sum(a.bundle_id == app.bundle_id for a in apps) > 1:
        return "it's open more than once"
    if reason := _bundle_ok(app):
        return reason
    if pids & sound:
        return "playing or recording sound"
    if pids & awake:
        return "keeping your Mac awake (a call, download or playback)"
    if guests := _guests(app, group):
        more = f" and {len(guests) - 2} more" if len(guests) > 2 else ""
        return "running " + ", ".join(guests[:2]) + more
    if load > BUSY:
        return "working right now"
    return ""


def plan(found: list[Candidate], target: int, available: int) -> list[Candidate]:
    """The fewest suggested apps that get `available` up to `target`, and of
    those the smallest. Everything suggested, if that still isn't enough."""
    pool = sorted((c for c in found if c.suggested), key=lambda c: -c.ram)
    chosen: list[Candidate] = []
    gap = target - available
    while gap > 0 and pool:
        enough = [c for c in pool if c.ram >= gap]
        pick = enough[-1] if enough else pool[0]
        pool.remove(pick)
        chosen.append(pick)
        gap -= pick.ram
    return chosen


# ---- park and unpark ----

def _running(pid: int, started: int) -> bool:
    now = macapps.process(pid)
    return bool(now and now.started == started)


def park(wanted: Candidate) -> Result:
    """Check `wanted` again from scratch, then ask it to quit."""
    name = wanted.app.name
    fresh = next((c for c in look() if c.key == wanted.key), None)
    if fresh is None:
        return Result(False, f"{name} quit or restarted since you looked. Left alone.")
    if fresh.blocked:
        return Result(False, f"{name} left open: {fresh.blocked}.")
    if wanted.returns and not fresh.returns:
        return Result(False, f"{name} left open: it might not come back as you left it.")
    group = {p.pid: p for p in macapps.processes().values()
             if p.responsible == fresh.app.pid and p.pid != fresh.app.pid}

    entry = Parked(name, fresh.app.bundle_id, fresh.app.path, fresh.app.pid, fresh.started,
                   time.time(), fresh.held, list(fresh.arguments))
    with _locked():
        _save([r for r in load() if r.path != entry.path] + [entry])
    if not _running(fresh.app.pid, fresh.started) or not macapps.quit_app(fresh.app.pid):
        _forget(entry)
        return Result(False, f"{name} couldn't be asked to quit. Left alone.")

    until = time.monotonic() + QUIT_SECONDS
    while _running(fresh.app.pid, fresh.started):
        if time.monotonic() > until:
            return Result(False, f"{name} is still open. It may be asking you something, "
                                 "like whether to save. If you let it quit, it's parked.")
        time.sleep(0.1)
    until = time.monotonic() + 3
    while left := [p for p in group.values() if _running(p.pid, p.started)]:
        if time.monotonic() > until:
            break
        time.sleep(0.1)
    return Result(True, f"{name} is parked.", sorted({os.path.basename(p.exe) for p in left}))


def unpark(entry: Parked) -> Result:
    """Open a parked app again. It stays on the shelf until it's really open."""
    app = macapps.App(0, entry.name, entry.bundle_id, entry.path)
    if any(a.path == entry.path and macapps.process(a.pid) for a in macapps.apps()):
        _forget(entry)
        return Result(False, f"{entry.name} is already open.")
    if reason := _bundle_ok(app):
        return Result(False, f"{entry.name} can't be opened from {entry.path}: {reason}.")
    if not macapps.open_app(entry.path, tuple(entry.arguments)):
        return Result(False, f"macOS couldn't open {entry.name}. It's still on the shelf.")
    until = time.monotonic() + QUIT_SECONDS
    main = os.path.join(entry.path, "Contents/MacOS")
    while time.monotonic() < until:
        # By its files or, for one that runs from elsewhere, by what macOS lists.
        if (any(_inside(p.exe, main) for p in macapps.processes().values())
                or any(a.path == entry.path for a in macapps.apps())):
            _forget(entry)
            return Result(True, f"{entry.name} is back.")
        time.sleep(0.2)
    return Result(False, f"{entry.name} hasn't opened yet. It's still on the shelf.")
