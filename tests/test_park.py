"""Park: what it refuses, and that it never forces, forgets or guesses."""

import json
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from epura import cli, macapps, park, workspace
from epura.macapps import App, Memory, Proc

GB = 10**9
AWAKE = """Assertion status system-wide:
   PreventUserIdleSystemSleep     1
Listed by owning process:
   pid 60(WhatsApp): [0x1] 02:35:27 PreventUserIdleSystemSleep named: "call"
   pid 39(WindowServer): [0x2] 00:00:37 UserIsActive named: "x"
\tCreated for PID: 77.
   pid 51(coreaudiod): [0x3] 00:00:05 PreventUserIdleSystemSleep named: "audio"
\tCreated for PID: 88.
Kernel Assertions: 0x100=MAGICWAKE
   pid 99(kernel): nothing
"""


class Mac:
    """A pretend Mac: open apps, their processes, and what quitting does."""

    def __init__(self, tmp_path, monkeypatch):
        self.tmp, self.apps, self.procs, self.quit = tmp_path, [], {}, []
        self.obeys, self.opened, self.files = True, [], {}
        self.awake, self.sound, self.order, self.mine = set(), set(), [], {1}
        self.on_quit = self.opens_as = None
        for name, fn in {
            "apps": lambda: list(self.apps), "processes": lambda: dict(self.procs),
            "process": self.procs.get, "can_group": lambda: True,
            "memory": lambda: Memory(16 * GB, 14 * GB, 4 * GB, 12 * GB, 2 * GB, 1),
            "awake_pids": lambda: self.awake, "audio_pids": lambda: self.sound,
            "recent_order": lambda: self.order, "ancestors": lambda pid: self.mine,
            "open_files": self.files.get, "quit_app": self._quit, "open_app": self._open,
        }.items():
            monkeypatch.setattr(macapps, name, fn)
        monkeypatch.setattr(park, "SAMPLE", 0)
        monkeypatch.setattr(park, "QUIT_SECONDS", 0.2)
        monkeypatch.setattr(park, "SHELF", str(tmp_path / "state/parked.json"))
        monkeypatch.setattr(park, "STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setattr(park, "SUPPORT", str(tmp_path / "Support"))

    def add(self, name, bundle_id="", pid=0, size=GB, cpu=0.0):
        pid = pid or 100 + 10 * len(self.apps)
        path = self.tmp / f"{name}.app"
        (path / "Contents/MacOS").mkdir(parents=True, exist_ok=True)
        bundle_id = bundle_id or f"test.{name.lower()}"
        (path / "Contents/Info.plist").write_bytes(
            plistlib.dumps({"CFBundleIdentifier": bundle_id}))
        self.apps.append(App(pid, name, bundle_id, str(path)))
        self.proc(pid, f"{path}/Contents/MacOS/{name}", size=size, cpu=cpu)
        return pid

    def proc(self, pid, exe, owner=0, size=GB, cpu=0.0, started=7):
        self.procs[pid] = Proc(pid, exe, started, size, size, cpu, owner or pid)

    def _quit(self, pid):
        self.quit.append(pid)
        if self.on_quit:
            self.on_quit()
        if self.obeys:
            self.close(pid)
        return True

    def close(self, pid):
        self.apps = [a for a in self.apps if a.pid != pid]
        for p in [p.pid for p in self.procs.values() if p.responsible == pid]:
            del self.procs[p]

    def _open(self, path, arguments=()):
        self.opened.append((path, tuple(arguments)))
        self.add(Path(path).stem, plistlib.loads(
            (Path(path) / "Contents/Info.plist").read_bytes())["CFBundleIdentifier"], pid=900)
        if self.opens_as:
            self.proc(900, self.opens_as)
        return True

    def firefox(self, setting=3):
        pid = self.add("Firefox", park.FIREFOX)
        profile = Path(park.SUPPORT) / "Firefox/Profiles/a.default"
        profile.mkdir(parents=True)
        line = f'user_pref("browser.startup.page", {setting});\n' if setting else ""
        (profile / "prefs.js").write_text("// prefs\n" + line)
        self.files[pid] = [str(profile / ".parentlock"),
                           "/x/Library/Caches/Firefox/Profiles/a.default/.parentlock"]
        return pid

    def chrome(self, *profiles):
        pid = self.add("Google Chrome", park.CHROME)
        root = Path(park.SUPPORT) / "Google/Chrome"
        root.mkdir(parents=True)
        (root / "Local State").write_text(json.dumps(
            {"profile": {"info_cache": {"Default": {}, "Profile 1": {}, "Profile 2": {}}}}))
        self.files[pid] = [str(root / p / "History") for p in (*profiles, "Safe Browsing")]
        return pid


@pytest.fixture
def mac(tmp_path, monkeypatch):
    return Mac(tmp_path, monkeypatch)


def only(name=None):
    found = park.look()
    return found[0] if name is None else next(c for c in found if c.app.name == name)


# ---- what is refused ----

@pytest.mark.parametrize("bundle_id, why", [
    ("com.apple.finder", "part of macOS"),
    ("com.ekaanshjain.epura", "this is Epura"),
    ("com.apple.Terminal", "a terminal"),
    ("com.googlecode.iterm2", "a terminal"),
    ("com.docker.docker", "container"),
    ("com.openai.codex", "runs agents"),
    ("com.anthropic.claudefordesktop", "runs agents"),
    ("us.zoom.xos", "a call app"),
    ("com.apple.Safari", "tested with this browser"),
    ("com.brave.Browser", "tested with this browser"),
    ("com.google.Chrome.beta", "tested with this browser"),
])
def test_never_offers_these(mac, bundle_id, why):
    mac.add("App", bundle_id)
    assert why in only().blocked


def test_refuses_apps_in_use(mac):
    quiet, sound, awake = mac.add("Quiet"), mac.add("Sound"), mac.add("Awake")
    mine, host = mac.add("Mine"), mac.add("Host")
    mac.sound, mac.awake, mac.mine = {sound}, {awake}, {1, mine}
    mac.proc(500, "/opt/homebrew/bin/node", owner=host)
    mac.proc(501, "/System/Library/x/Helper", owner=quiet)
    assert only("Quiet").blocked == ""
    assert "sound" in only("Sound").blocked
    assert "awake" in only("Awake").blocked
    assert "running inside it" in only("Mine").blocked
    assert only("Host").blocked == "running node"


def test_a_browser_running_from_its_own_clone(mac):
    """Seen with Brave: macOS lists the app where it's installed, but its process
    runs from a private copy."""
    clone = "/private/var/folders/x/X/test.app.code_sign_clone/c.1/App.app.bundle/Contents/MacOS/App"
    pid = mac.add("App", "test.app")
    mac.proc(pid, clone)
    mac.proc(500, clone + " Helper", owner=pid)
    assert only().blocked == ""
    mac.proc(501, clone.replace("test.app", "other.app"), owner=pid)
    assert "running" in only().blocked
    del mac.procs[501]
    assert park.park(only()).parked
    mac.opens_as = clone
    assert park.unpark(park.shelf()[0]).message == "App is back."


def test_a_helper_in_use_counts_as_the_app(mac):
    pid = mac.add("Player")
    mac.proc(500, mac.apps[0].path + "/Contents/Helpers/h", owner=pid)
    mac.sound = {500}
    assert "sound" in only().blocked


def test_busy_app_is_refused(mac, monkeypatch):
    pid = mac.add("Render")
    seen = []

    def processes():
        seen.append(1)
        mac.proc(pid, mac.apps[0].path + "/Contents/MacOS/Render", cpu=len(seen) * 0.5)
        return dict(mac.procs)
    monkeypatch.setattr(macapps, "processes", processes)
    assert park.look(sample=0.01)[0].blocked == "working right now"


def test_what_cannot_be_checked_is_refused(mac, monkeypatch):
    mac.add("App")
    mac.awake = None
    assert "can't check" in only().blocked
    mac.awake = set()
    monkeypatch.setattr(macapps, "can_group", lambda: False)
    assert "can't check" in only().blocked


def test_refuses_what_could_not_be_reopened(mac):
    mac.add("Gone")
    os.remove(mac.apps[0].path + "/Contents/Info.plist")
    assert "reopened" in only().blocked
    mac.apps[0] = App(100, "Gone", "test.gone", "/Volumes/Installer/Gone.app")
    assert "disk image" in only().blocked


def test_two_copies_open(mac):
    mac.add("App", "same.id")
    mac.add("App2", "same.id")
    assert all("more than once" in c.blocked for c in park.look())


# ---- browsers ----

@pytest.mark.parametrize("setting", [None, 0, 1, 2])
def test_firefox_without_its_setting(mac, setting):
    mac.firefox(setting)
    assert "Open previous windows and tabs" in only().blocked


def test_firefox_with_its_setting(mac):
    mac.firefox(3)
    assert only().returns and not only().blocked and only().arguments == ()


def test_chrome_needs_exactly_one_profile(mac):
    mac.chrome("Profile 1")
    assert only().arguments == ("--profile-directory=Profile 1", "--restore-last-session")
    pid = mac.apps[0].pid
    root = Path(park.SUPPORT) / "Google/Chrome"
    mac.files[pid].append(str(root / "Default/Cookies"))
    assert "2 profiles are open" in only().blocked
    # A profile Chrome hasn't written to its own list yet still counts, and so
    # does one that only the list knows about.
    mac.files[pid] = [str(root / p / "History") for p in ("Profile 1", "Profile 9")]
    assert "2 profiles are open" in only().blocked
    state = json.loads((root / "Local State").read_text())
    state["profile"]["last_active_profiles"] = ["Default", "Profile 1"]
    mac.files[pid] = [str(root / "Default/History")]
    (root / "Local State").write_text(json.dumps(state))
    assert "2 profiles are open" in only().blocked
    for unknown in ([], None):
        mac.files[pid] = unknown
        assert "can't tell" in only().blocked


# ---- parking ----

def test_park_and_unpark(mac):
    mac.chrome("Default")
    result = park.park(only())
    assert result.parked and mac.quit == [100]
    (entry,) = park.shelf()
    assert entry.name == "Google Chrome"
    assert park.unpark(entry).parked
    assert mac.opened == [(entry.path, ("--profile-directory=Default", "--restore-last-session"))]
    assert park.shelf() == []


def test_shelf_is_written_before_the_quit(mac):
    mac.add("App")
    mac.on_quit = lambda: seen.extend(park.load())
    seen = []
    park.park(only())
    assert [e.name for e in seen] == ["App"]


def test_an_app_that_stays_open_is_left_alone(mac):
    pid = mac.add("Editor")
    mac.obeys = False
    result = park.park(only())
    assert not result.parked and "still open" in result.message
    assert mac.quit == [pid] and pid in mac.procs       # asked once, not forced
    assert park.shelf() == []
    mac.close(pid)                                      # you answered its question
    assert [e.name for e in park.shelf()] == ["Editor"]


def test_an_app_you_kept_open_is_not_parked_when_you_quit_it_later(mac, monkeypatch):
    pid = mac.add("Editor")
    mac.obeys = False
    park.park(only())
    later = park.time.time() + park.ANSWER_SECONDS + 1
    monkeypatch.setattr(park.time, "time", lambda: later)
    assert park.shelf() == []
    mac.close(pid)
    assert park.shelf() == []


def test_checks_run_again_before_the_quit(mac):
    pid = mac.add("App")
    seen = only()
    mac.sound = {pid}
    assert "sound" in park.park(seen).message
    mac.sound = set()
    mac.proc(pid, mac.apps[0].path + "/Contents/MacOS/App", started=8)   # pid reused
    assert "restarted" in park.park(seen).message
    assert mac.quit == [] and park.load() == []


def test_helpers_left_behind_are_reported_not_killed(mac, monkeypatch):
    pid = mac.add("App")
    mac.proc(500, mac.apps[0].path + "/Contents/helper", owner=pid)

    def quit_app(asked):
        mac.apps = []
        del mac.procs[asked]
        return True
    monkeypatch.setattr(macapps, "quit_app", quit_app)
    monkeypatch.setattr(park.time, "sleep", lambda s: None)
    clock = iter(range(1000))
    monkeypatch.setattr(park.time, "monotonic", lambda: next(clock))
    assert park.park(only()).left == ["helper"]
    assert 500 in mac.procs


def test_reopening_it_yourself_takes_it_off_the_shelf(mac):
    mac.add("App")
    path = mac.apps[0].path
    park.park(only())
    mac._open(path)
    assert park.shelf() == [] and park.load() == []


def test_a_stale_app_list_does_not_lose_a_parked_app(mac):
    """macOS can still list an app that has quit. That once emptied the shelf."""
    mac.add("App")
    stale = list(mac.apps)
    park.park(only())
    mac.apps = stale
    assert [e.name for e in park.shelf()] == ["App"]
    assert park.unpark(park.shelf()[0]).parked


def test_shelf_keeps_an_app_that_would_not_open(mac, monkeypatch):
    mac.add("App")
    park.park(only())
    monkeypatch.setattr(macapps, "open_app", lambda *a: False)
    assert not park.unpark(park.shelf()[0]).parked
    assert len(park.shelf()) == 1


def test_unreadable_shelf_is_never_overwritten(mac):
    mac.add("App")
    os.makedirs(park.STATE_DIR)
    Path(park.SHELF).write_text("{broken")
    with pytest.raises(ValueError):
        park.park(only())
    assert mac.quit == [] and Path(park.SHELF).read_text() == "{broken"


def test_there_is_no_force():
    source = "".join((Path(park.__file__).parent / f).read_text()
                     for f in ("park.py", "macapps.py"))
    assert not re.search(r"forceTerminate|os\.kill|SIGKILL|SIGTERM|SIGSTOP|killall|pkill", source)


# ---- suggestions ----

def candidate(name, gb, **kw):
    return park.Candidate(App(1, name, name, name), 1, int(gb * GB), int(gb * GB), 1,
                          **{"returns": True, **kw})


def test_plan_picks_the_fewest_then_the_smallest():
    found = [candidate("big", 5), candidate("mid", 3), candidate("small", 1)]
    names = lambda target: [c.app.name for c in park.plan(found, target * GB, 2 * GB)]  # noqa: E731
    assert names(2) == []
    assert names(3) == ["small"]
    assert names(4) == ["mid"]
    assert names(8) == ["big", "small"]
    assert names(99) == ["big", "mid", "small"]


def test_plan_only_uses_what_comes_back_and_is_idle():
    found = [candidate("fresh", 5, returns=False), candidate("latest", 5, recent=True),
             candidate("playing", 5, blocked="sound")]
    assert park.plan(found, 9 * GB, GB) == []


def test_compressed_memory_is_not_promised_back(mac):
    pid = mac.add("App")
    p = mac.procs[pid]
    mac.procs[pid] = Proc(pid, p.exe, 7, 4 * GB, GB, 0, pid)
    c = only()                              # 3 GB compressed 3 to 1 is 1 GB of RAM
    assert (c.held, c.ram) == (4 * GB, 2 * GB)


def test_memory_is_counted_like_activity_monitor():
    assert park.ram(16 * 2**30) == "16.0 GB"
    assert park.ram(300 * 2**20) == "300 MB"


# ---- reading macOS ----

def test_awake_pids():
    assert macapps.awake_pids(AWAKE) == {60, 51, 88}
    assert macapps.awake_pids("something else") is None


def test_vm_stat():
    text = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            'Pages free:      10.\n"Translation faults":   3.\n')
    assert macapps.parse_vm_stat(text) == {"Pages free": 163840, "Translation faults": 49152}


@pytest.mark.skipif(sys.platform != "darwin", reason="reads this Mac")
def test_reads_this_mac():
    mem = macapps.memory()
    assert 0 < mem.used <= mem.total and mem.ratio >= 1
    me = macapps.process(os.getpid())
    assert me.footprint > 0 and me.exe and os.getpid() in macapps.ancestors(os.getpid())
    child = subprocess.Popen(["/bin/sleep", "30"])
    try:
        assert macapps.processes()[child.pid].exe == "/bin/sleep"
    finally:
        child.kill()
        child.wait()
    assert macapps.process(child.pid) is None
    assert isinstance(macapps.apps(), list) and isinstance(macapps.audio_pids(), set)


# ---- the terminal ----

def test_the_terminal_is_for_storage(capsys):
    """Memory is the app's: the command only cleans."""
    assert cli.main(["park"]) == 2
    assert cli.main(["help"]) == 0
    assert "park" not in capsys.readouterr().out


# ---- the window ----

def window(**kw):
    return workspace.dispatch({"mode": "memory", **kw})


def row(name, step=None):
    return next(r for r in window()["rows"] if r["name"] == name and step in (None, r["step"]))


def test_window_lists_parks_and_brings_back(mac):
    mac.firefox(3)
    mac.add("Notes")
    sound = mac.add("Music")
    mac.sound = {sound}
    report = window()
    steps = {r["name"]: (r["step"], r["action"]) for r in report["rows"]}
    assert steps == {"Firefox": ("returns", "Park"), "Notes": ("fresh", "Park"),
                     "Music": ("left", "")}
    assert not any(r["safe"] for r in report["rows"])       # nothing is ticked for you
    assert json.loads(report["summary"])["total"] == 16 * GB
    done = window(ids=[row("Firefox")["id"]], confirm="yes")
    assert len(done["done"]) == 1 and done["problems"] == []
    back = row("Firefox", "parked")
    assert back["action"] == "Bring back"
    assert window(ids=[back["id"]], confirm="yes")["problems"] == []
    assert mac.opened and park.shelf() == []


def test_window_needs_confirmation(mac):
    mac.add("Notes")
    with pytest.raises(ValueError):
        window(ids=[row("Notes")["id"]])
    assert mac.quit == []


def test_window_says_why_an_app_stayed(mac):
    pid = mac.add("Notes")
    ident = row("Notes")["id"]
    mac.sound = {pid}
    result = window(ids=[ident], confirm="yes")
    assert result["done"] == [] and mac.quit == []
    assert result["problems"] == ["Notes — left open: playing or recording sound."]


def test_window_does_not_park_an_app_that_changed(mac):
    pid = mac.firefox(3)
    ident = row("Firefox")["id"]
    prefs = next(Path(park.SUPPORT).rglob("prefs.js"))
    kept = prefs.read_text()
    prefs.write_text("")                                    # its tabs wouldn't come back now
    assert "wouldn't come back" in window(ids=[ident], confirm="yes")["problems"][0]
    prefs.write_text(kept)
    mac.proc(pid, mac.procs[pid].exe, started=8)            # quit and opened again
    with pytest.raises(ValueError):
        window(ids=[ident], confirm="yes")
    assert mac.quit == []


def test_window_parks_several_and_checks_each(mac):
    """Park Both: one that got busy meanwhile stays, and the other still parks."""
    mac.firefox(3)
    notes = mac.add("Notes")
    mac.add("Mail")
    ids = [row(name)["id"] for name in ("Firefox", "Notes", "Mail")]
    mac.sound = {notes}
    done = window(ids=ids, confirm="yes")
    assert len(done["done"]) == 2
    assert done["problems"] == ["Notes — left open: playing or recording sound."]
    assert {r.name for r in park.shelf()} == {"Firefox", "Mail"}
    back = [r["id"] for r in window()["rows"] if r["step"] == "parked"]
    assert window(ids=back, confirm="yes")["problems"] == [] and park.shelf() == []


def test_the_shelf_takes_one_change_at_a_time(mac):
    import threading
    entries = [park.Parked(f"A{i}", "x", f"/A{i}.app", 1, 1, float(i)) for i in range(12)]

    def add(entry):
        with park._locked():
            park._save([*park.load(), entry])
    threads = [threading.Thread(target=add, args=(e,)) for e in entries]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(park.load()) == 12
