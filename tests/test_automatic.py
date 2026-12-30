"""What Epura may do on its own: off by default, and careful when on."""

import json
import os
import plistlib
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from epura import apps, automatic, cli, downloads, history, leftovers, rules, watch, workspace

DAY = 86400


@pytest.fixture
def care(monkeypatch, tmp_path):
    base = os.path.realpath(tmp_path)
    root = base + "/Downloads"
    os.makedirs(base + "/home/.Trash")
    os.mkdir(root)
    calls = []
    monkeypatch.setattr(downloads, "DOWNLOADS", root)
    monkeypatch.setattr(downloads, "SORT_LOG", base + "/state/sort.json")
    monkeypatch.setattr(rules, "RULES", base + "/config/downloads.json")
    monkeypatch.setattr(history, "HISTORY_FILE", base + "/history")
    monkeypatch.setattr(automatic, "HOME", base + "/home")
    monkeypatch.setattr(automatic, "CONFIG", base + "/config/automatic.json")
    monkeypatch.setattr(automatic, "STATE", base + "/state/automatic.json")
    monkeypatch.setattr(automatic, "STATE_DIR", base + "/state")
    monkeypatch.setattr(automatic, "AGENT", base + "/agents/a.plist")
    monkeypatch.setattr(automatic, "LOG", base + "/state/a.log")
    if sys.platform != "darwin":        # the settings are a Mac's; the disk isn't
        monkeypatch.setattr(downloads, "_move", os.rename)
        monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(watch, "_launchctl", lambda *a: calls.append(a) or
                        subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(automatic, "_open_files", lambda paths: set())

    def ours(path, *args, **kwargs):    # an Epura installed on this Mac isn't part of the test
        if str(path).startswith("/Applications/"):
            raise FileNotFoundError(path)
        return open(path, *args, **kwargs)
    monkeypatch.setattr(automatic, "open", ours, raising=False)
    came = {}
    monkeypatch.setattr(automatic, "arrived", lambda p: came.get(os.path.basename(p), 0))

    def add(name, arrived, changed=None):
        with open(f"{root}/{name}", "w") as fh:
            fh.write(name)
        os.utime(f"{root}/{name}", (1, arrived if changed is None else changed))
        came[name] = arrived
        return f"{root}/{name}"
    return SimpleNamespace(root=root, base=base, calls=calls, add=add,
                           home=base + "/home", names=lambda: sorted(os.listdir(root)))


def on(since=0.0, trash_since=1.0, **values):
    automatic._write(automatic.CONFIG, {"since": since, "trash_since": trash_since, **values})


# ---- settings and the agent ----

def test_everything_is_off_until_you_turn_it_on(care):
    settings = automatic.load()
    assert not settings.on and automatic.run() == []
    assert not os.path.exists(automatic.AGENT) and automatic.repair() == ""
    care.add("a.pdf", 1)
    automatic.run()
    assert care.names() == ["a.pdf"]


@pytest.mark.parametrize("data", ["", "[1]", '{"sort": "yes", "keep_free": true, "trash_days": -4}',
                                  '{"sort": 1, "keep_free": 5, "trash_days": "30", "wait": 1e30}'])
def test_unreadable_settings_count_as_off(care, data):
    os.makedirs(os.path.dirname(automatic.CONFIG))
    with open(automatic.CONFIG, "w") as fh:
        fh.write(data)
    assert not automatic.load().on and automatic.load().wait == 3600


def test_the_agent_exists_only_while_something_is_on(care):
    automatic.change(sort=True, wait=0)
    agent = plistlib.load(open(automatic.AGENT, "rb"))
    assert agent["WatchPaths"] == [care.root] and agent["StartInterval"] == 3600
    assert agent["ProgramArguments"][-2:] == ["auto", "--run"] and "RunAtLoad" not in agent
    loaded = len(care.calls)
    automatic.repair()                              # nothing changed: left running
    assert [c[0] for c in care.calls[loaded:]] == ["print"]
    automatic.change(leftovers=True)
    assert "/Applications" in plistlib.load(open(automatic.AGENT, "rb"))["WatchPaths"]
    automatic.change(sort=False, leftovers=False)
    assert not os.path.exists(automatic.AGENT) and care.calls[-1][0] == "bootout"


def test_the_agent_starts_the_app_when_the_app_understands_it(care, monkeypatch):
    app = care.base + "/Epura.app/Contents"
    os.makedirs(app + "/MacOS")
    monkeypatch.setenv("EPURA_SIZER", app + "/MacOS/Epura")
    info = {"CFBundleIdentifier": "com.ekaanshjain.epura"}
    plistlib.dump(info, open(app + "/Info.plist", "wb"))
    assert automatic.program()[-1] == "--run"       # an older app would open its window
    plistlib.dump(info | {"Automatic": True}, open(app + "/Info.plist", "wb"))
    assert automatic.program() == [app + "/MacOS/Epura", "--automatic"]


def test_a_moved_app_is_found_again(care, monkeypatch):
    automatic.change(trash_days=30)
    monkeypatch.setattr(automatic, "program", lambda: ["/new/place/Epura", "--automatic"])
    assert automatic.repair() == ""
    assert plistlib.load(open(automatic.AGENT, "rb"))["ProgramArguments"][0] == "/new/place/Epura"


def test_when_macos_refuses_you_are_told(care, monkeypatch):
    monkeypatch.setattr(watch, "_launchctl",
                        lambda *a: subprocess.CompletedProcess(a, 5, "", "denied"))
    with pytest.raises(ValueError, match="denied"):
        automatic.change(sort=True)
    assert "denied" in automatic.view().problems["run"]


def test_the_command_line_turns_things_on_and_off(care, capsys):
    assert cli.main(["auto"]) == 0 and "Turn something on" in capsys.readouterr().out
    assert cli.main(["auto", "--sort", "day", "--keep-free", "20GB", "--empty-after", "30"]) == 0
    s = automatic.load()
    assert (s.sort, s.wait, s.keep_free, s.trash_days) == (True, DAY, 20 * automatic.GB, 30)
    for bad in (["--keep-free", "5MB"], ["--empty-after", "0"], ["--empty-after", "soon"]):
        assert cli.main(["auto", *bad]) == 1
    assert automatic.load() == s
    cli.main(["auto", "--sort", "off", "--keep-free", "off", "--empty-after", "off"])
    assert not automatic.load().on


# ---- sorting ----

def test_only_new_downloads_are_sorted_and_only_after_the_wait(care):
    now = 1_000_000.0
    on(sort=True, wait=3600, since=now - 10 * 3600)
    care.add("before.pdf", now - 11 * 3600)         # yours from before: untouched
    care.add("new.pdf", now - 2 * 3600)
    care.add("fresh.pdf", now - 1800)
    care.add("busy.pdf", now - 2 * 3600, changed=now - 60)
    care.add("future.pdf", now + DAY)               # the clock was wrong once
    [notice] = automatic.run(now)
    assert (notice.title, notice.body, notice.place) == ("new.pdf", "Moved to PDFs", "downloads")
    assert care.names() == ["PDFs", "before.pdf", "busy.pdf", "fresh.pdf", "future.pdf"]
    assert automatic.run(now + 1800)[0].title == "Sorted 2 downloads"


def test_undo_puts_one_batch_back_and_it_stays_back(care):
    now = 1_000_000.0
    on(sort=True, wait=3600)
    care.add("a.pdf", now - 7200)
    care.add("b.png", now - 7200)
    [notice] = automatic.run(now)
    assert notice.title == "Sorted 2 downloads" and "1 to PDFs" in notice.body
    rows = workspace.dispatch({"mode": "sorting"})["rows"]
    ids = [r["id"] for r in rows if r["tag"] == notice.undo]
    assert len(ids) == 2
    workspace.dispatch({"mode": "sorting", "ids": ids, "confirm": "yes"})
    assert care.names() == ["a.pdf", "b.png"]
    assert automatic.run(now + DAY) == [] and care.names() == ["a.pdf", "b.png"]
    os.remove(care.root + "/a.pdf")                 # a different download with that name
    open(care.root + "/keep-inode", "w").close()
    care.add("a.pdf", now + DAY)
    assert automatic.run(now + 2 * DAY)[0].title == "a.pdf"


def test_right_away_waits_for_a_download_that_just_ended(care):
    now, slept = 1_000_000.0, []
    on(sort=True, wait=0)
    care.add("a.pdf", now - 5)
    assert automatic.run(now, slept.append)[0].title == "a.pdf"
    assert slept == [56]


def test_a_file_that_is_open_or_excluded_stays(care, monkeypatch):
    now = 1_000_000.0
    on(sort=True)
    path = care.add("reading.pdf", 1)
    care.add("mine.pdf", 1)
    monkeypatch.setattr(automatic, "_open_files", lambda paths: {path})
    monkeypatch.setattr(automatic.ignore, "is_ignored", lambda p: p.endswith("mine.pdf"))
    assert automatic.run(now) == [] and care.names() == ["mine.pdf", "reading.pdf"]


def test_no_access_to_downloads_is_said_and_other_jobs_go_on(care, monkeypatch):
    on(sort=True, trash_days=30)
    ran = []
    monkeypatch.setattr(automatic, "empty_old", lambda *a: ran.append(1) or [])

    def refuse(path):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(automatic.os, "scandir", refuse)
    assert automatic.run() == [] and ran
    assert "Files & Folders" in automatic.state()["problems"]["sort"]
    monkeypatch.undo()


def test_downloads_gone_is_no_problem(care):
    on(sort=True)
    os.rmdir(care.root)
    assert automatic.run() == [] and automatic.state()["problems"] == {}


def test_a_second_run_steps_aside(care):
    on(sort=True)
    care.add("a.pdf", 1)
    with automatic._only_one() as first:
        assert first and automatic.run() == []
    assert care.names() == ["a.pdf"]


def test_quiet_does_the_work_without_a_word(care):
    on(sort=True, tell=False)
    care.add("a.pdf", 1)
    assert automatic.run() == [] and care.names() == ["PDFs"]
    assert automatic.view().done[0]["title"] == "a.pdf"


# ---- the Trash ----

def trashed(care, name, days, body="x"):
    path = f"{care.home}/.Trash/{name}"
    os.makedirs(path) if body is None else open(path, "w").write(body)
    run = history.Run("cleanup")
    e = history.Entry(run.id, "cleanup", "trashed", "/was/" + name, 1000, time.time() - days * DAY,
                      name, path, trash_id=history.file_id(path))
    history.append(e)
    return path


def test_only_what_epura_trashed_long_ago_is_deleted(care):
    on(trash_days=30)
    old, new = trashed(care, "old", 31), trashed(care, "new", 29)
    folder = trashed(care, "folder", 40, None)
    open(folder + "/inside", "w").close()
    yours = care.home + "/.Trash/yours"
    open(yours, "w").close()
    swapped = trashed(care, "swapped", 31)
    os.rename(swapped, care.base + "/out")          # you took it out; another took its name
    open(swapped, "w").close()
    outside = care.base + "/outside"                # a record that points elsewhere
    open(outside, "w").close()
    history.append(history.Entry("r", "cleanup", "trashed", "/x", 1, 1.0, "", outside,
                                 trash_id=history.file_id(outside)))
    unknown = trashed(care, "unknown", 90)          # recorded before Epura kept file ids
    text = open(history.HISTORY_FILE).read().splitlines()
    last = json.loads(text[-1])
    last.pop("trash_id")
    open(history.HISTORY_FILE, "w").write("\n".join([*text[:-1], json.dumps(last)]) + "\n")
    [notice] = automatic.run()
    assert notice.title == "2.0 KB freed" and "2 items" in notice.body
    assert not os.path.exists(old) and not os.path.exists(folder)
    assert all(os.path.exists(p) for p in (new, yours, swapped, outside, unknown))
    assert automatic.run() == []


def test_a_locked_trash_is_said(care, monkeypatch):
    on(trash_days=1)
    trashed(care, "a", 3)

    def refuse(path):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(automatic.os, "remove", refuse)
    automatic.run()
    assert "Full Disk Access" in automatic.state()["problems"]["trash"]


# ---- keeping space free ----

def test_caches_go_only_when_space_is_low_and_only_safe_ones(care, monkeypatch):
    on(keep_free=20 * automatic.GB)
    free = [30 * automatic.GB]
    monkeypatch.setattr(automatic.shutil, "disk_usage", lambda p: SimpleNamespace(free=free[0]))
    asked = []

    def row(name, size, safe=True, direct=True):
        return dict(id=name, direct=name + "!" if direct else "", safe=safe, size=size,
                    action="Move to Trash", path=f"{care.home}/Library/Caches/{name}")
    rows = [row("small", 10**9), row("big", 6 * 10**9), row("venv", 9 * 10**9, direct=False),
            row("maybe", 9 * 10**9, safe=False), row("Firefox", 8 * 10**9)]

    def dispatch(request):
        asked.append(request)
        return {"rows": rows, "done": request.get("ids", [])}
    monkeypatch.setattr(workspace, "dispatch", dispatch)
    monkeypatch.setattr(leftovers, "running", lambda: leftovers.Installed(names=["Firefox"]))
    assert automatic.run(1e9) == [] and not asked            # plenty free
    free[0] = 15 * automatic.GB
    [notice] = automatic.run(1e9)
    assert asked[-1]["ids"] == ["big!"] and notice.title == "Cleared 6.0 GB of caches"
    asked.clear()
    assert automatic.run(1e9 + 3600) == [] and not asked     # not again within hours
    rows.clear()
    assert automatic.run(1e9 + DAY)[0].title == "Only 15.0 GB free"
    assert automatic.run(1e9 + 2 * DAY) == []                # said once


# ---- removed apps ----

def make_app(folder, name, bid):
    path = f"{folder}/{name}.app"
    os.makedirs(path + "/Contents")
    plistlib.dump({"CFBundleIdentifier": bid, "CFBundleName": name},
                  open(path + "/Contents/Info.plist", "wb"))
    return path


def test_an_app_you_removed_is_noticed_once_it_is_really_gone(care, monkeypatch):
    import shutil
    place, library = care.base + "/Applications", care.home + "/Library"
    monkeypatch.setattr(apps, "FOLDERS", (place,))
    monkeypatch.setattr(apps, "LIBRARY", library)
    monkeypatch.setattr(apps, "piece_blocked", lambda p: "")
    monkeypatch.setattr(automatic, "measure", lambda paths: [60_000_000 for _ in paths])
    make_app(place, "Stays", "com.x.stays")
    sketch = make_app(place, "Sketchy", "com.x.sketchy")
    os.makedirs(library + "/Application Support/Sketchy")
    on(leftovers=True)
    assert automatic.run(1000) == []
    shutil.rmtree(sketch)
    assert automatic.run(1100) == []                         # may only be updating
    make_app(place, "Sketchy", "com.x.sketchy")
    assert automatic.run(1500) == []                         # it was
    shutil.rmtree(sketch)
    assert automatic.run(2000) == []
    [notice] = automatic.run(3000)
    assert notice.title == "Sketchy left 60.0 MB behind" and notice.place == "apps"
    assert automatic.run(9000) == []
    rows = workspace.dispatch({"mode": "apps"})["rows"]
    assert [r["name"] for r in rows if r["group"] == "Left behind"] == ["Sketchy"]
    make_app(place, "Sketchy", "com.x.sketchy")
    automatic.run(9999)
    assert automatic.state()["gone"] == {}                   # installed again


def test_an_unreadable_applications_folder_proves_nothing(care, monkeypatch):
    on(leftovers=True)
    automatic._write(automatic.STATE, {"apps": {"com.x.y": {"name": "Y", "names": ["Y"]}}})
    monkeypatch.setattr(apps, "FOLDERS", (care.base + "/nope",))
    automatic.run(1000)
    automatic.run(5000)
    assert "com.x.y" in automatic.state()["apps"]


def test_the_window_changes_settings_in_two_steps(care):
    request = {"mode": "automatic", "set": {"sort": True, "wait": DAY}}
    [row] = workspace.dispatch(request)["rows"]
    assert not automatic.load().on
    workspace.dispatch(request | {"ids": [row["id"]], "confirm": "yes"})
    assert automatic.load().sort and automatic.load().since > 0
    shown = json.loads(workspace.dispatch({"mode": "automatic"})["summary"])
    assert shown["settings"]["wait"] == DAY and shown["problems"] == {}
    assert workspace.dispatch({"mode": "automatic run"})["summary"] == "[]"


def test_auto_lists_what_it_did_last(capsys):
    done = [{"when": 1_000_000 + i * 86400, "job": "sort", "title": f"Sorted {i} downloads",
             "body": "3 to PDFs"} for i in range(7)]
    automatic._write(automatic.STATE, {**automatic.state(), "done": done})
    assert cli.main(["auto"]) == 0
    out = capsys.readouterr().out
    shown = [line.split("  ")[-1] for line in out.splitlines() if "3 to PDFs" in line]
    assert shown == [f"Sorted {i} downloads: 3 to PDFs" for i in (6, 5, 4, 3, 2)]
