"""Tests for 0.6.0: projects, need, grew, docker, xcode, history and undo.

Everything runs inside the throwaway home from conftest.py. Git repos are real
(made with the git command), and "remotes" are bare repos on disk, so archive
and restore really push, check and clone.
"""

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from epura import cli, commands, devtools, grew, history, need, projects, safety
from epura.scan import Item

HOME = os.path.expanduser("~")
P = os.path.join(HOME, "Projects")
MB = 1_000_000
OLD = time.time() - 200 * 86400


def _make(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_AUTHOR_DATE": "2025-01-01T00:00:00", "GIT_COMMITTER_DATE": "2025-01-01T00:00:00"}
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True, env=env).stdout


def _age(path, when=OLD):
    for dirpath, dirnames, filenames in os.walk(path):
        for n in filenames + dirnames:
            os.utime(os.path.join(dirpath, n), (when, when), follow_symlinks=False)


def _repo(name, pushed=True, extra=None):
    """A git project with a bare 'remote' beside it, old enough to archive."""
    path = os.path.join(P, name)
    _make(os.path.join(path, "package.json"), b"{}")
    _make(os.path.join(path, ".gitignore"), b"node_modules/\n.env\n")
    _make(os.path.join(path, "node_modules/react/index.js"), os.urandom(2 * MB))
    for rel, data in (extra or {}).items():
        _make(os.path.join(path, rel), data)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "first")
    remote = os.path.join(HOME, "remotes", f"{name}.git")
    os.makedirs(remote)
    _git(remote, "init", "-q", "--bare")
    _git(path, "remote", "add", "origin", remote)
    if pushed:
        _git(path, "push", "-q", "origin", "main")
    _age(path)
    return path


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for rel in ("Projects", "remotes", "Library/Developer", ".Trash"):
        shutil.rmtree(os.path.join(HOME, rel), ignore_errors=True)
    for f in (history.HISTORY_FILE,):
        if os.path.exists(f):
            os.remove(f)
    shutil.rmtree(grew.SNAPSHOT_DIR, ignore_errors=True)
    os.makedirs(os.path.join(HOME, ".Trash"), exist_ok=True)
    # Off macOS (CI), and to keep tests fast, the Trash is a plain folder move.
    def fake_trash(path):
        dest = os.path.join(HOME, ".Trash", os.path.basename(path))
        n = 1
        while os.path.lexists(dest):
            dest = os.path.join(HOME, ".Trash", f"{os.path.basename(path)} {n}")
            n += 1
        os.rename(path, dest)
        return dest
    monkeypatch.setattr(safety, "trash", fake_trash)
    monkeypatch.setattr(cli, "trash", fake_trash)
    monkeypatch.setattr(commands, "trash", fake_trash)
    yield


# ---- projects ----

def test_finds_projects_but_not_inside_them():
    _make(os.path.join(P, "web/package.json"), b"{}")
    _make(os.path.join(P, "web/packages/ui/package.json"), b"{}")      # monorepo package
    _make(os.path.join(P, "group/api/pyproject.toml"), b"")
    _make(os.path.join(P, "notes/todo.txt"), b"")                       # not a project
    found = {os.path.relpath(p, P) for p in projects.find_projects([P])}
    assert found == {"web", "group/api"}


def test_rebuildable_includes_any_virtualenv_but_not_lookalikes():
    root = os.path.join(P, "ml")
    _make(os.path.join(root, "pyproject.toml"), b"")
    _make(os.path.join(root, "env311/pyvenv.cfg"), b"home = /x")
    _make(os.path.join(root, "env311/lib/x.so"), os.urandom(MB))
    _make(os.path.join(root, "build/out.o"), os.urandom(MB))          # real build output
    _make(os.path.join(root, "docs/build/index.md"), b"# notes")      # no project files beside
    p = projects.measure([root], with_git=False)[0]
    names = {os.path.relpath(a, root) for a, _ in p.rebuildable}
    assert names == {"env311", "build"}
    assert p.rebuildable_bytes >= 2 * MB


def test_a_clean_pushed_old_repo_can_be_archived():
    path = _repo("old-site")
    p = projects.measure([path])[0]
    assert p.git.safe and p.git.remote and p.git.branch == "main"
    assert p.archivable, p.why_not_archivable()
    ok, why = projects.remote_has(path, p.git)
    assert ok, why


@pytest.mark.parametrize("change, reason", [
    ("unpushed", "unpushed"),
    ("uncommitted", "uncommitted"),
    ("secret", "not in git: .env"),
    ("data", "not in git: data/"),
    ("stash", "stashed"),
])
def test_anything_git_lacks_blocks_archiving(change, reason):
    path = _repo("app", pushed=change != "unpushed")
    if change == "unpushed":
        _git(path, "push", "-q", "origin", "main:other")   # remote exists, main isn't on it
        _make(os.path.join(path, "new.js"), b"1")
        _git(path, "add", "-A")
        _git(path, "commit", "-qm", "local only")
    elif change == "uncommitted":
        _make(os.path.join(path, "package.json"), b'{"name": "changed"}')
    elif change == "secret":
        _make(os.path.join(path, ".env"), b"KEY=1")
    elif change == "data":
        with open(os.path.join(path, ".gitignore"), "a") as f:
            f.write("data/\n")
        _git(path, "commit", "-qam", "ignore data")
        _git(path, "push", "-q", "origin", "main")
        _make(os.path.join(path, "data/results.csv"), b"1,2")
    elif change == "stash":
        _make(os.path.join(path, "package.json"), b'{"name": "wip"}')
        _git(path, "stash", "-q")
    _age(path)
    p = projects.measure([path])[0]
    assert not p.archivable
    assert reason in p.git.summary()


def test_recently_touched_projects_are_not_archivable():
    path = _repo("busy")
    _make(os.path.join(path, "package.json"), b"{}")    # touched now, same content
    p = projects.measure([path])[0]
    assert p.git.safe and not p.archivable
    assert "worked on" in p.why_not_archivable()


def test_remote_has_notices_a_deleted_remote():
    path = _repo("gone")
    p = projects.measure([path])[0]
    shutil.rmtree(os.path.join(HOME, "remotes", "gone.git"))
    ok, why = projects.remote_has(path, p.git)
    assert not ok and "remote" in why


def test_slim_trashes_only_what_rebuilds(monkeypatch, capsys):
    path = _repo("shop")
    monkeypatch.setattr("builtins.input", lambda *a: "yes" if "yes" in a[0] else "y")
    assert cli.main(["projects", "--root", P, "--slim"]) == 0
    assert not os.path.exists(os.path.join(path, "node_modules"))
    assert os.path.exists(os.path.join(path, "package.json"))
    assert os.path.exists(os.path.join(HOME, ".Trash", "node_modules"))
    r = history.runs()[0]
    assert r.command == "projects --slim" and r.items[0].action == "trashed"


def test_archive_then_restore_from_trash_then_by_cloning(monkeypatch, capsys):
    path = _repo("old-blog")
    monkeypatch.setattr("builtins.input", lambda *a: "yes" if "yes" in a[0] else "y")
    assert cli.main(["projects", "--root", P, "--archive"]) == 0
    out = capsys.readouterr().out
    assert "archived:" in out and not os.path.exists(path)
    entry = [e for e in history.entries() if e.action == "archived"][0]
    assert entry.remote.endswith("old-blog.git") and entry.branch == "main"

    # 1. Still in the Trash: put back as it was, node_modules and all.
    assert cli.main(["projects", "--restore", "old-blog"]) == 0
    assert "from the Trash" in capsys.readouterr().out
    assert os.path.exists(os.path.join(path, "node_modules/react/index.js"))

    # 2. Archived again, and the Trash emptied: cloned from the remote.
    _age(path)
    assert cli.main(["projects", "--root", P, "--archive"]) == 0
    shutil.rmtree(os.path.join(HOME, ".Trash"))
    os.makedirs(os.path.join(HOME, ".Trash"))
    assert cli.main(["projects", "--restore", "old-blog"]) == 0
    assert "Cloned" in capsys.readouterr().out
    assert os.path.exists(os.path.join(path, "package.json"))
    assert not os.path.exists(os.path.join(path, "node_modules"))   # not in git: rebuild it


def test_archive_dry_run_changes_nothing(monkeypatch, capsys):
    path = _repo("keep-me")
    monkeypatch.setattr("builtins.input", lambda *a: "y")
    assert cli.main(["projects", "--root", P, "--archive", "--dry-run"]) == 0
    assert "Dry run" in capsys.readouterr().out
    assert os.path.exists(path) and not history.entries()


def test_projects_json():
    _repo("api")
    out = subprocess.run([sys.executable, "-m", "epura", "projects", "--root", P, "--json"],
                         capture_output=True, text=True, check=True,
                         env={**os.environ, "HOME": HOME}).stdout
    data = json.loads(out)
    assert data[0]["path"].endswith("api") and data[0]["archivable"] is True


# ---- need ----

def _items():
    return [
        Item(os.path.join(HOME, "Library/Caches/pip"), 3 * MB, "dir", "safe", "pip cache",
             "", "knowledge"),
        Item(os.path.join(HOME, "a.bin"), 4 * MB, "duplicate", "duplicate", "Duplicate", "",
             "dedup", original=os.path.join(HOME, "b.bin")),
        Item(os.path.join(P, "old/node_modules"), 10 * MB, "dir", "review", "Node modules", "",
             "knowledge", touched=OLD),
        Item(os.path.join(P, "new/node_modules"), 20 * MB, "dir", "review", "Node modules",
             "", "knowledge", touched=time.time() - 3 * 86400),
        Item(os.path.join(HOME, ".nvm/versions/node/v16.0.0"), 6 * MB, "dir", "review",
             "Old Node version (nvm)", "", "knowledge"),
        Item(os.path.join(HOME, "Documents/thesis.pdf"), 50 * MB, "file", "review",
             "Large file", "", "extension"),                       # yours: never planned
        Item(os.path.join(HOME, "weird"), 50 * MB, "dir", "review", "Thing", "", "ai"),
    ]


def _plan(gap, trash=0):
    return need.make_plan(_items(), 100 * MB + gap, 100 * MB, trash, set(),
                          cli.REBUILDABLE, cli._is_stale)


def test_need_spends_cheapest_first_and_stops_early():
    plan = _plan(5 * MB)
    assert [s.key for s in plan.steps] == ["cache", "copy"]
    assert plan.reaches and plan.planned == 7 * MB


def test_need_takes_the_smallest_item_that_covers_the_rest():
    plan = _plan(3 * MB + 1 * MB + 4 * MB + 5 * MB)      # cache + copy, then 5 MB more
    stale = [s for s in plan.steps if s.key == "stale"][0]
    assert [i.size for i in stale.items] == [10 * MB]
    tooling = [s for s in plan.steps if s.key == "tooling"]
    assert not tooling                                      # 10 MB already covered it


def test_need_never_plans_your_files_or_ai_guesses():
    plan = _plan(10_000 * MB)
    assert not plan.reaches
    planned = {i.path for i in plan.items}
    assert os.path.join(HOME, "Documents/thesis.pdf") not in planned
    assert os.path.join(HOME, "weird") not in planned
    assert [s.key for s in plan.steps] == ["cache", "copy", "stale", "tooling", "recent"]


def test_need_leaves_projects_in_use_today_alone():
    today = Item(os.path.join(P, "open/.venv"), 900 * MB, "dir", "review",
                 "Python virtualenv", "", "knowledge", touched=time.time() - 3600)
    plan = need.make_plan(_items() + [today], 10_000 * MB, 0, 0, set(),
                          cli.REBUILDABLE, cli._is_stale)
    assert today.path not in {i.path for i in plan.items}


def test_need_empties_the_trash_first_when_it_has_enough():
    plan = _plan(2 * MB, trash=5 * MB)
    assert [s.key for s in plan.steps] == ["trash"] and not plan.items


@pytest.mark.parametrize("text, n", [("30GB", 30 * 10**9), ("30 gb", 30 * 10**9),
                                     ("500MB", 500 * 10**6), ("1.5T", 1.5 * 10**12),
                                     ("12", 12 * 10**9)])
def test_need_parses_sizes(text, n):
    assert need.parse_size(text) == int(n)


def test_need_says_when_there_is_already_enough(monkeypatch, capsys):
    assert cli.main(["need", "1MB"]) == 0
    assert "already have" in capsys.readouterr().out


def test_need_dry_run_end_to_end(monkeypatch, capsys):
    _make(os.path.join(HOME, "Library/Caches/pip/http/wheel.bin"), os.urandom(3 * MB))
    monkeypatch.setattr(cli, "_free_bytes", lambda: 10 * MB)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("dry run must not ask"))
    assert cli.main(["need", "12MB", "--dry-run", "--no-ai", "--min-size", "1"]) == 0
    out = capsys.readouterr().out
    assert "caches that rebuild themselves" in out and "Dry run" in out
    assert os.path.exists(os.path.join(HOME, "Library/Caches/pip"))


# ---- grew ----

def test_grew_names_the_folder_that_grew():
    _make(os.path.join(HOME, "Movies/a.mov"), os.urandom(MB))
    base = grew.take(now=1000.0)
    _make(os.path.join(HOME, "Movies/Exports/big.mov"), os.urandom(12 * MB))
    _make(os.path.join(HOME, "Movies/Exports/b2.mov"), os.urandom(3 * MB))
    after = grew.take(now=2000.0)
    report = grew.compare(base, after, min_change=5 * MB)
    top = report.changes[0]
    assert top.path == os.path.join(HOME, "Movies/Exports") and top.delta >= 15 * MB


def test_grew_reports_shrinking_and_the_rest_of_a_place():
    _make(os.path.join(HOME, "Music/loose.wav"), os.urandom(9 * MB))
    base = grew.take(now=1000.0)
    os.remove(os.path.join(HOME, "Music/loose.wav"))
    after = grew.take(now=2000.0)
    c = grew.compare(base, after, min_change=5 * MB).changes
    assert c and c[0].path == os.path.join(HOME, "Music") and c[0].delta <= -9 * MB


def test_grew_marks_the_rest_of_a_place_beside_its_folder():
    _make(os.path.join(HOME, "Pictures/a.png"), os.urandom(MB))
    base = grew.take(now=1000.0)
    _make(os.path.join(HOME, "Pictures/Edits/big.tif"), os.urandom(12 * MB))
    _make(os.path.join(HOME, "Pictures/loose.tif"), os.urandom(8 * MB))
    after = grew.take(now=2000.0)
    changes = {c.path: c for c in grew.compare(base, after, min_change=5 * MB).changes}
    assert not changes[os.path.join(HOME, "Pictures/Edits")].rest
    assert changes[os.path.join(HOME, "Pictures")].rest
    assert "the rest of it" in commands._place_name(os.path.join(HOME, "Pictures"), True)


def test_grew_says_unmeasured_space_in_words(monkeypatch, capsys):
    before = grew.Snapshot(1000.0, free=10 * MB, used=90 * MB)
    after = grew.Snapshot(2000.0, free=30 * MB, used=70 * MB)
    monkeypatch.setattr(grew, "load_all", lambda: [before])
    monkeypatch.setattr(grew, "take", lambda *a, **k: after)
    monkeypatch.setattr(grew, "save", lambda *a, **k: "")
    monkeypatch.setattr(grew, "REPORT_MIN", MB)
    assert cli.main(["grew"]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "free space went up by 20.0 MB" in out
    assert "20.0 MB less used in places epura can't measure" in out
    assert "−20.0 MB in places" not in out


def test_grew_snapshots_rotate_and_pick_a_baseline(tmp_path):
    # The window saves one every six hours: a year of that is a year on the
    # chart, not the last two weeks.
    for i in range(4 * 480):
        grew.save(grew.Snapshot(1_700_000_000 + i * 6 * 3600, 1, 1), folder=str(tmp_path))
    snaps = grew.load_all(str(tmp_path))
    assert snaps[-1].when - snaps[0].when > 400 * 86400
    assert grew.KEEP_DAYS <= len(snaps) <= grew.KEEP_SNAPSHOTS + grew.KEEP_DAYS
    assert snaps[-1].when - snaps[-grew.KEEP_SNAPSHOTS].when < 16 * 86400
    now = snaps[-1].when + 3600
    assert grew.baseline(snaps, now, None) is snaps[-1]
    week = grew.baseline(snaps, now, 7)
    assert now - week.when >= 7 * 86400


def test_grew_first_run_saves_a_baseline(capsys):
    assert cli.main(["grew"]) == 0
    assert "first snapshot" in capsys.readouterr().out
    _make(os.path.join(HOME, "Movies/new/clip.mov"), os.urandom(60 * MB))
    assert cli.main(["grew"]) == 0
    out = capsys.readouterr().out
    assert "Grew" in out and "~/Movies/new" in out


# ---- docker ----

DOCKER_DF = json.dumps({
    "Images": [
        {"Repository": "postgres", "Tag": "15", "ID": "aaa", "Size": "400MB",
         "UniqueSize": "380MB", "Containers": "1", "CreatedSince": "2 months ago"},
        {"Repository": "node", "Tag": "18", "ID": "bbb", "Size": "1.1GB", "UniqueSize": "1.1GB",
         "Containers": "0", "CreatedSince": "8 months ago"},
        {"Repository": "<none>", "Tag": "<none>", "ID": "ccc", "Size": "200MB",
         "UniqueSize": "200MB", "Containers": "0", "CreatedSince": "1 year ago"},
    ],
    "Containers": [
        {"ID": "c1", "Names": "db", "State": "running", "Size": "10MB"},
        {"ID": "c2", "Names": "old_api", "State": "exited", "Status": "Exited (0) 3 weeks ago",
         "Size": "50MB (virtual 1.2GB)"},
    ],
    "Volumes": [
        {"Name": "pgdata", "Links": "1", "Size": "2GB"},
        {"Name": "orphan_db", "Links": "0", "Size": "700MB"},
    ],
    "BuildCache": [{"ID": "x", "Size": "3GB", "InUse": False},
                   {"ID": "y", "Size": "1GB", "InUse": True}],
})


def test_docker_lists_only_what_nothing_uses():
    items = devtools.docker_items(DOCKER_DF)
    cmds = {i.command for i in items}
    assert ("docker", "image", "rm", "bbb") in cmds and ("docker", "image", "rm", "ccc") in cmds
    assert ("docker", "image", "rm", "aaa") not in cmds              # used by a container
    assert ("docker", "container", "rm", "c2") in cmds
    assert not any("c1" in c for c in cmds)                          # running
    assert ("docker", "volume", "rm", "orphan_db") in cmds
    assert not any("pgdata" in c for c in cmds)
    volume = [i for i in items if i.command[1] == "volume"][0]
    assert "data" in volume.why
    cache = [i for i in items if i.command[1] == "builder"][0]
    assert cache.size == 3 * 10**9
    assert not any(cli._default_checked(i) for i in items)          # nothing pre-ticked


def test_docker_missing_or_garbled_output():
    assert devtools.docker_items("not json") is None


def test_docker_items_run_their_own_command(monkeypatch, capsys):
    ran = []
    images = [i for i in _docker() if i.command[1] == "image"]
    monkeypatch.setattr(devtools, "docker_items", lambda: images)
    monkeypatch.setattr(cli.tools, "run", lambda c, timeout=1800: (ran.append(c.command), (True, ""))[1])
    monkeypatch.setattr("builtins.input", lambda *a: "yes" if "yes" in a[0] else "y")
    assert cli.main(["docker"]) == 0
    assert ("docker", "image", "rm", "bbb") in ran
    assert history.runs()[0].items[0].action == "ran"


def _docker():
    return devtools.docker_items(DOCKER_DF)


# ---- xcode ----

def _derived(name, workspace, last=None):
    root = os.path.join(devtools.DERIVED, name)
    _make(os.path.join(root, "Build/Products/app.o"), os.urandom(MB))
    import plistlib
    info = {"WorkspacePath": workspace}
    with open(os.path.join(root, "info.plist"), "wb") as f:
        plistlib.dump(info, f)
    return root


def test_derived_data_flags_projects_that_are_gone():
    alive = os.path.join(P, "MyApp/MyApp.xcodeproj")
    os.makedirs(alive)
    _derived("MyApp-abc", alive)
    _derived("OldThing-def", os.path.join(P, "OldThing/OldThing.xcodeproj"))
    items = devtools.derived_data(devtools.DERIVED)
    assert [i.label for i in items] == ["DerivedData · OldThing", "DerivedData · MyApp"]
    assert "gone" in items[0].why and items[0].tier == "safe"


SIMCTL = json.dumps({"devices": {
    "com.apple.CoreSimulator.SimRuntime.iOS-17-2": [
        {"udid": "U1", "name": "iPhone 15", "state": "Shutdown", "isAvailable": True,
         "lastBootedAt": "2026-12-01T10:00:00Z", "dataPathSize": 2_000_000_000},
        {"udid": "U2", "name": "iPad Air", "state": "Shutdown", "isAvailable": True,
         "dataPathSize": 300_000_000},
        {"udid": "U3", "name": "iPhone 14", "state": "Booted", "isAvailable": True,
         "dataPathSize": 9},
    ],
    "com.apple.CoreSimulator.SimRuntime.iOS-15-0": [
        {"udid": "U4", "name": "iPhone 8", "state": "Shutdown", "isAvailable": False,
         "lastBootedAt": "2026-11-01T10:00:00Z", "dataPathSize": 1_000_000_000},
    ],
}})


def test_simulators_unavailable_never_booted_or_idle(monkeypatch):
    monkeypatch.setattr(devtools.time, "time", lambda: 1796000000.0)   # Dec 2026
    items = devtools.simulators(SIMCTL)
    by = {i.command[-1]: i for i in items}
    assert set(by) == {"U2", "U4"}                 # U1 recent, U3 booted
    assert "unavailable" in by["U4"].why and by["U4"].label == "Simulator iPhone 8 (iOS 15.0)"
    assert "never booted" in by["U2"].why
    assert by["U4"].command == ("xcrun", "simctl", "delete", "U4")


def test_device_support_keeps_the_newest_version():
    for v in ("16.4 (20E247)", "17.2 (21C62)", "iPhone15,2 17.5 (21F79)"):
        _make(os.path.join(devtools.DEV, "Xcode/iOS DeviceSupport", v, "Symbols/x"),
              os.urandom(MB))
    items = devtools.device_support(devtools.DEV)
    labels = sorted(i.label for i in items)
    assert labels == ["iOS 16.4 device support", "iOS 17.2 device support"]


def test_xcode_without_xcode(capsys):
    assert cli.main(["xcode"]) == 0
    assert "No Xcode data" in capsys.readouterr().out


# ---- history and undo ----

def test_clean_records_history_and_undo_puts_it_back(monkeypatch, capsys):
    nm = os.path.join(P, "shop/node_modules")
    _make(os.path.join(P, "shop/package.json"), b"{}")
    _make(os.path.join(nm, "big.bin"), os.urandom(2 * MB))
    cache = os.path.join(HOME, "Library/Caches/pip")
    _make(os.path.join(cache, "wheel.bin"), os.urandom(2 * MB))
    monkeypatch.setattr("builtins.input", lambda *a: "yes" if "yes" in a[0] else "y")
    assert cli.main(["clean", "--no-ai", "--rescan", "--min-size", "1"]) == 0
    assert not os.path.exists(nm) and not os.path.exists(cache)

    assert cli.main(["history"]) == 0
    out = capsys.readouterr().out
    assert "epura clean" in out and "deleted" in out and "to Trash" in out
    assert "can be put back" in out

    assert cli.main(["undo"]) == 0
    assert os.path.exists(os.path.join(nm, "big.bin"))            # back where it was
    assert not os.path.exists(cache)                             # caches can't come back
    assert cli.main(["undo"]) == 0
    assert "Nothing to put back" in capsys.readouterr().out
    assert cli.main(["history"]) == 0
    assert "put back" in capsys.readouterr().out


def test_undo_never_overwrites(monkeypatch, capsys):
    run = history.Run("clean")
    original = _make(os.path.join(HOME, "x/file.txt"), b"old")
    landed = safety.trash(original)
    run.record("trashed", original, 3, "File", trash_path=landed)
    _make(original, b"new one")                                   # something new took its place
    assert history.runs()[0].can_undo() == []
    assert cli.main(["undo"]) == 1
    with open(original, "rb") as f:
        assert f.read() == b"new one"
    out = " ".join(capsys.readouterr().out.split())
    assert "can't go back" in out and "still in the Trash" in out


def test_undo_puts_back_what_it_can_and_names_what_it_cant(monkeypatch, capsys):
    run = history.Run("clean")
    free_spot = _make(os.path.join(HOME, "y/a.txt"), b"a")
    taken = _make(os.path.join(HOME, "y/b.txt"), b"b")
    for p in (free_spot, taken):
        run.record("trashed", p, 1, "File", trash_path=safety.trash(p))
    _make(taken, b"new b")
    monkeypatch.setattr("builtins.input", lambda *a: "y")
    assert cli.main(["undo"]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert os.path.exists(free_spot) and "Put back 1 item" in out
    assert "~/y/b.txt" in out and "can't go back" in out


def test_history_survives_a_torn_line():
    history.Run("clean").record("deleted", "/x", 1)
    with open(history.HISTORY_FILE, "a") as f:
        f.write('{"run": "broken", "act')
    assert len(history.entries()) == 1
