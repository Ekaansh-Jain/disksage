"""What a second look at the whole app found: exclusions, the Trash, numbers
that promised too much, and settings that lost things.

Everything here happens inside pytest's own temporary folder, which stands in
for the home folder, and the Trash is a plain folder in it."""

import json
import os
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from epura import (
    apps,
    automatic,
    classify,
    cli,
    commands,
    compress,
    config,
    desktop,
    downloads,
    history,
    ignore,
    leftovers,
    llm,
    packages,
    rules,
    safety,
    scan,
    space,
    watch,
    workspace,
    xattrs,
)

DAY = 86400
mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="APFS")


@pytest.fixture(autouse=True)
def box(monkeypatch, tmp_path):
    base = os.path.realpath(tmp_path)
    trash = os.path.join(base, "pretend-trash")
    os.makedirs(trash)
    monkeypatch.setattr(safety, "HOME", base)
    monkeypatch.setattr(ignore, "IGNORE_PATH", os.path.join(base, "ignore"))
    monkeypatch.setattr(ignore, "_cache", None)
    monkeypatch.setattr(history, "HISTORY_FILE", os.path.join(base, "history"))
    monkeypatch.setattr(downloads, "SORT_LOG", os.path.join(base, "sort.json"))
    monkeypatch.setattr(automatic, "CONFIG", os.path.join(base, "automatic.json"))

    def to_trash(path):
        dest = os.path.join(trash, os.path.basename(path))
        os.rename(path, dest)
        return dest
    monkeypatch.setattr(safety, "trash", to_trash)
    return SimpleNamespace(base=base, trash=trash)


def put(path, data=b"x" * 5000):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def ask(mode, **values):
    return workspace.dispatch(dict(mode=mode, **values))


def act(mode, rows, **values):
    return ask(mode, ids=[r["id"] for r in rows], paths=[r["path"] for r in rows],
               confirm="yes", **values)


# ---- exclusions ----

def test_a_folder_that_holds_something_excluded_never_goes(box):
    cache = box.base + "/Foo"
    kept = put(cache + "/precious/file")
    put(cache + "/other")
    assert safety.is_safe_to_trash(cache) == (True, "")
    ignore.add(cache + "/precious")
    for path in (cache, cache + "/precious", kept):
        ok, why = safety.is_safe_to_trash(path)
        assert not ok and "excluded" in why
    assert safety.is_safe_to_trash(cache + "/other")[0]
    item = scan.Item(cache, 5000, tier="safe", source="knowledge")
    assert desktop.blocked(item, set()) == "holds something you excluded"


def test_a_pattern_protects_the_folders_around_what_it_matches(box):
    put(box.base + "/one/deep/keep.db")
    put(box.base + "/two/deep/other")
    ignore.add(box.base + "/*/deep/*.db")
    assert not safety.is_safe_to_trash(box.base + "/one")[0]
    assert not safety.is_safe_to_trash(box.base + "/one/deep")[0]
    assert safety.is_safe_to_trash(box.base + "/two")[0]


def test_an_exclusion_that_is_gone_or_elsewhere_blocks_nothing(box):
    put(box.base + "/Foo/a")
    put(box.base + "/Foobar/b")
    ignore.add(box.base + "/Foo/never-there")
    ignore.add(box.base + "/Foobar/b")
    assert safety.is_safe_to_trash(box.base + "/Foo")[0]


def test_an_app_that_holds_something_excluded_stays(box):
    app = box.base + "/Applications/Game.app"
    put(app + "/Contents/saves/1")
    ignore.add(app + "/Contents/saves")
    assert "excluded" in apps.why_not(apps.App(app, "com.x.game"), set())


@mac_only
def test_compress_leaves_excluded_files_alone(box, monkeypatch):
    monkeypatch.setattr(compress, "RECENT_SECONDS", -DAY)
    plain = put(box.base + "/tool/lib/a.txt", b"hello " * 20_000)
    kept = put(box.base + "/tool/kept/b.txt", b"hello " * 20_000)
    ignore.add(box.base + "/tool/kept")
    assert compress.compress(box.base + "/tool").files == 1
    assert os.lstat(plain).st_flags & compress.COMPRESSED
    assert not os.lstat(kept).st_flags & compress.COMPRESSED
    ignore.add(box.base + "/tool")
    assert "exclusions" in compress.refuse(box.base + "/tool")
    monkeypatch.setattr(compress, "default_places",
                        lambda: [compress.Place(box.base + "/tool", "tool")])
    assert commands._compress_places(SimpleNamespace(paths=[])) == []


def test_shared_packages_skip_excluded_files(box):
    env = box.base + "/app/node_modules"
    put(env + "/a/big.js", os.urandom(100_000))
    put(env + "/b/big.js", os.urandom(100_000))
    ignore.add(env + "/b")
    assert [f.path for f in packages.package_files([env])] == [env + "/a/big.js"]


def test_excluded_downloads_are_not_counted_as_waiting(box, monkeypatch):
    root = box.base + "/Downloads"
    monkeypatch.setattr(downloads, "DOWNLOADS", root)
    old = time.time() - DAY
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        os.utime(put(f"{root}/{name}", name.encode()), (old, old))
    ignore.add(root + "/b.pdf")
    info = json.loads(ask("sorting")["summary"])
    assert info["waiting"] == len(ask("sort")["rows"]) == 2 and info["loose"] == 2


# ---- the Trash ----

def test_put_back_never_moves_another_file_with_the_same_name(box):
    path = put(box.base + "/report.pdf", b"mine")
    run = history.Run("downloads")
    run.record("trashed", path, 4, trash_path=safety.trash(path))
    assert [r["action"] for r in ask("history")["rows"]] == ["Put back"]
    # You take it out yourself, and another file with that name goes in.
    os.rename(box.trash + "/report.pdf", box.base + "/elsewhere.pdf")
    other = put(box.trash + "/report.pdf", b"another")
    [row] = ask("history")["rows"]
    assert row["action"] == "" and row["part"] == 0
    with pytest.raises(OSError):
        history.restore(history.entries()[0], history.Run("undo"))
    assert os.path.exists(other) and not os.path.exists(path)


@mac_only
def test_an_old_record_without_an_id_goes_by_when_it_landed(box):
    path = put(box.trash + "/a.pdf")
    entry = history.Entry("r", "clean", "trashed", box.base + "/a.pdf", 1, time.time(), "", path)
    assert entry.in_trash()
    entry.time -= 3 * DAY       # what's there arrived days after Epura's
    assert not entry.in_trash()


def test_emptying_starts_from_the_day_it_was_turned_on(monkeypatch):
    monkeypatch.setattr(automatic, "schedule", lambda settings: (True, ""))
    before = time.time()
    settings = automatic.change(trash_days=30)
    assert settings.trash_since >= before
    # Another number of days is the same decision, not a new start.
    assert automatic.change(trash_days=7).trash_since == settings.trash_since
    automatic.change(trash_days=0)
    time.sleep(0.01)
    assert automatic.change(trash_days=30).trash_since > settings.trash_since


def test_what_was_in_the_trash_before_is_never_picked(box, monkeypatch):
    monkeypatch.setattr(automatic, "_in_trash", lambda path: True)
    picked = []
    monkeypatch.setattr(safety, "delete", lambda path: picked.append(os.path.basename(path)))
    now = time.time()
    for name, days in (("before", 40), ("after", 31)):
        path = put(f"{box.trash}/{name}")
        history.append(history.Entry("r", "cleanup", "trashed", "/was/" + name, 1, now - days * DAY,
                                     trash_path=path, trash_id=history.file_id(path)))
    automatic.empty_old(automatic.Settings(trash_days=30, trash_since=now - 35 * DAY), now)
    assert picked == ["after"]


def test_a_choice_saved_before_that_date_was_kept_counts_from_then():
    automatic._write(automatic.CONFIG, {"trash_days": 30})
    assert abs(automatic.load().trash_since - os.stat(automatic.CONFIG).st_mtime) < 1


def test_the_trash_row_stays_the_same_when_its_contents_change(monkeypatch):
    now = [space.TrashInfo(3, 100)]
    monkeypatch.setattr(space, "trash_info", lambda: now[0])
    [first] = ask("trash")["rows"]
    now[0] = space.TrashInfo(4, 900)
    [second] = ask("trash")["rows"]
    assert first["id"] == second["id"] and second["size"] == 900
    now[0] = space.TrashInfo(0, 0)
    assert ask("trash")["rows"][0]["action"] == ""


# ---- old Pythons ----

def test_a_python_that_a_virtualenv_runs_on_is_not_offered(box, monkeypatch):
    versions = box.base + "/.pyenv/versions"
    for n in ("3.9.1", "3.10.13"):
        put(f"{versions}/{n}/bin/python")
    monkeypatch.setattr(scan, "_pyenv_versions",
                        lambda: [f"{versions}/3.9.1", f"{versions}/3.10.13"])
    env = box.base + "/weather/env"
    put(env + "/pyvenv.cfg", f"home = {versions}/3.10.13/bin\nversion = 3.10.13\n".encode())
    linked = box.base + "/other/.venv"
    os.makedirs(linked + "/bin")
    put(linked + "/pyvenv.cfg", b"version = 3\n")
    os.symlink(f"{versions}/3.9.1/bin/python", linked + "/bin/python")
    assert scan.used_versions([env]) == {f"{versions}/3.10.13": box.base + "/weather"}
    assert scan.used_versions([linked]) == {f"{versions}/3.9.1": box.base + "/other"}
    item = scan.Item(f"{versions}/3.10.13", 1, tier="review", pinned=box.base + "/weather")
    assert desktop.blocked(item, set()) == "weather needs this version"


# ---- settings ----

@pytest.fixture
def ai(monkeypatch):
    for name in ("EPURA_PROVIDER", "EPURA_AI", "GROQ_API_KEY", "EPURA_GROQ_MODEL",
                 "EPURA_LOCAL_BASE_URL", "EPURA_LOCAL_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_LOCAL_CACHE", [])
    saved = []
    monkeypatch.setattr(config, "save", saved.append)
    return saved


def test_ai_settings_open_on_what_is_saved_and_keep_the_key(ai, monkeypatch):
    def current():
        return json.loads(ask("setup", value="off")["summary"])
    assert current()["provider"] == "off"
    monkeypatch.setenv("EPURA_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("EPURA_GROQ_MODEL", "a-model")
    now = current()
    assert (now["provider"], now["saved"], now["model"]) == ("groq", True, "a-model")
    assert "test-key" not in json.dumps(ask("setup", value="groq"))
    assert act("setup", ask("setup", value="groq")["rows"], value="groq")["done"]
    assert ai == [{"EPURA_PROVIDER": "groq", "GROQ_API_KEY": "test-key",
                   "EPURA_GROQ_MODEL": "a-model"}]
    # Another provider's key is no use.
    result = act("setup", ask("setup", value="gemini")["rows"], value="gemini")
    assert "Enter an API key" in result["problems"][0]


def test_clean_up_still_lists_things_when_the_ai_fails(box, monkeypatch):
    item = scan.Item(os.path.dirname(put(box.base + "/thing/a")), 30 * cli.MB)
    monkeypatch.setattr(cli, "_scan_local", lambda a, p: (scan.ProjectWalk(), [item]))
    monkeypatch.setattr(classify, "annotate_with_ai",
                        lambda unknown: classify.AiOutcome(False, message="can't reach it"))
    report = ask("cleanup", ai=True)
    assert [r["path"] for r in report["rows"]] == [item.path]
    assert "can't reach it" in report["notice"]


def test_the_first_rule_can_be_changed(monkeypatch):
    book = rules.Book([rules.Rule("name", i, i.upper(), i) for i in "abc"])
    monkeypatch.setattr(rules, "load", lambda: book)
    saved = []
    monkeypatch.setattr(rules, "save", lambda b: saved.append([r.id for r in b.rules]))
    act("rule", ask("rule", op="first", id="c")["rows"], op="first", id="c")
    assert saved == [["c", "a", "b"]]


def test_a_reminder_from_the_old_name_is_taken_over(box, monkeypatch):
    old, new = box.base + "/disksage.watch.plist", box.base + "/epura.watch.plist"
    monkeypatch.setattr(watch, "OLD_AGENT", old)
    monkeypatch.setattr(watch, "AGENT", new)
    monkeypatch.setattr(sys, "platform", "darwin")
    put(old, watch.agent_plist("month", python=sys.executable))
    watch.adopt()               # launchctl said no: one reminder, the old one
    assert os.path.exists(old) and not os.path.exists(new)
    monkeypatch.setattr(watch, "_launchctl", lambda *a: SimpleNamespace(returncode=0, stderr=""))
    watch.adopt()
    assert os.path.exists(new) and not os.path.exists(old)
    assert watch.status(new).every == "month"


# ---- Downloads ----

APPS = {"zoom": "Zoom", "notes": "Notes", "docker": "Docker", "pages": "Pages",
        "figma": "Figma", "cursor": "Cursor", "zoomus": "zoom.us"}


@pytest.mark.parametrize("name, app", [
    ("ZoomInfo.dmg", ""), ("NotesArchive.dmg", ""), ("docker-machine.pkg", ""),
    ("PagesTemplates.dmg", ""), ("FigmaAgent.dmg", ""), ("Notes – Архив.dmg", ""),
    ("Docker.dmg", "Docker"), ("Docker Desktop Installer.dmg", "Docker"),
    ("Cursor-darwin-universal (2).dmg", "Cursor"), ("Figma-124.0.1_macOS14-arm64.dmg", "Figma"),
    ("zoomusInstallerFull.pkg", "zoom.us"),
])
def test_an_installer_is_matched_by_the_whole_name(name, app):
    assert downloads.installer_for(name, APPS) == app


def test_an_installer_for_a_newer_version_is_not_used_yet(box):
    for name in ("Cursor-3.0.dmg", "Cursor-2.0.dmg", "Cursor.dmg"):
        put(f"{box.base}/new/{name}", name.encode())
    files, _ = downloads.collect(box.base + "/new")
    groups = {f.name: f.group for f in downloads.classify(
        files, APPS, version_of=lambda app: "2.6.11")}
    assert groups == {"Cursor-3.0.dmg": downloads.OTHER, "Cursor-2.0.dmg": downloads.INSTALLED,
                      "Cursor.dmg": downloads.INSTALLED}


def test_a_download_still_being_written_is_not_unfinished(box):
    put(box.base + "/new/film.mp4.crdownload")
    [f] = downloads.collect(box.base + "/new")[0]
    f.added = time.time() - 3 * DAY
    assert downloads.classify([f], {})[0].group == downloads.OTHER
    f.changed = f.added
    assert downloads.classify([f], {})[0].group == downloads.PARTIAL


# ---- numbers ----

@mac_only
def test_a_clone_is_not_offered_as_room(box):
    a = put(box.base + "/films/film.mov", os.urandom(4_000_000))
    b = box.base + "/films/film copy.mov"
    if subprocess.run(["cp", "-c", a, b], capture_output=True).returncode:
        pytest.skip("this disk can't clone files")
    whole = put(box.base + "/films/other.mov", os.urandom(4_000_000))
    size = os.lstat(b).st_blocks * 512
    assert xattrs.frees(b, size) < 100_000 and xattrs.frees(whole, size) == size
    info = [scan.FileInfo(p, 4_000_000, size) for p in (a, b)]
    assert classify.build_file_items(info, 10**9) == []
    files = {f.name: f for f in downloads.classify(downloads.collect(box.base + "/films")[0], {})}
    assert files["film copy.mov"].group == downloads.COPY
    assert files["film copy.mov"].on_disk < 100_000


@mac_only
@pytest.mark.skipif(not shutil.which("xcrun"), reason="needs Swift")
def test_a_folder_frees_only_what_nothing_else_uses(box, monkeypatch):
    main = put(box.base + "/build/main.swift", b"try Measure.main()\n")
    tool = box.base + "/build/sizer"
    subprocess.run(["xcrun", "swiftc", str(desktop.SOURCE / "Scanner.swift"), main, "-o", tool],
                   check=True, capture_output=True, timeout=300)
    monkeypatch.setenv("EPURA_SIZER", tool)

    def clone(a, b):
        os.makedirs(os.path.dirname(b), exist_ok=True)
        if subprocess.run(["cp", "-c", a, b], capture_output=True).returncode:
            pytest.skip("this disk can't clone files")
    mb = 1_000_000
    # A cache whose files a project shares, one of its own, and one it holds twice.
    put(box.base + "/cache/shared", os.urandom(4 * mb))
    clone(box.base + "/cache/shared", box.base + "/project/shared")
    put(box.base + "/cache/own", os.urandom(2 * mb))
    put(box.base + "/cache/twice", os.urandom(3 * mb))
    clone(box.base + "/cache/twice", box.base + "/cache/again")
    # The same with hard links.
    put(box.base + "/store/shared", os.urandom(5 * mb))
    os.link(box.base + "/store/shared", box.base + "/project/linked")
    put(box.base + "/store/inside", os.urandom(mb))
    os.link(box.base + "/store/inside", box.base + "/store/name")
    paths, shared = [box.base + "/cache", box.base + "/store"], {}
    sizes = desktop.native_sizes(paths, set(), scan.ScanProgress(), shared)
    assert [round(n / mb) for n in sizes] == [5, 1]
    assert {os.path.basename(p): round(n / mb) for p, n in shared.items()} == {
        "cache": 4, "store": 5}
    # Copies that have grown apart: half is shared, and each has a half of its own.
    # Who shares it can't be known any more, so it's never promised.
    clone(put(box.base + "/pair/a", os.urandom(4 * mb)), box.base + "/pair/b")
    with open(box.base + "/pair/b", "r+b") as fh:
        fh.write(os.urandom(2 * mb))
    clone(put(box.base + "/half/a", os.urandom(4 * mb)), box.base + "/elsewhere/b")
    with open(box.base + "/half/a", "r+b") as fh:
        fh.write(os.urandom(2 * mb))
    os.sync()
    apart = {}
    sizes = desktop.native_sizes([box.base + "/pair", box.base + "/half"], set(),
                                 scan.ScanProgress(), apart)
    assert [round(n / mb) for n in sizes] == [4, 2]
    assert [round(n / mb) for n in apart.values()] == [4, 2]
    half = box.base + "/half/a"
    assert round(xattrs.frees(half, os.lstat(half).st_blocks * 512) / mb) == 2
    # A compressed file is all its own, though macOS says it has nothing.
    plain, small = put(box.base + "/words", b"the same words " * 200_000), box.base + "/packed/a"
    os.makedirs(box.base + "/packed")
    subprocess.run(["ditto", "--hfsCompression", plain, small], check=True)
    size = os.lstat(small).st_blocks * 512
    assert 0 < size < 1 * mb
    assert xattrs.frees(small, size) == size
    assert desktop.native_sizes([box.base + "/packed"], set(), scan.ScanProgress(), {}) == [size]
    # Asked only how big they are, both count in full.
    sizes = desktop.native_sizes(paths, set(), scan.ScanProgress())
    assert [round(n / mb) for n in sizes] == [9, 6]


def test_a_synced_folder_keeps_its_whole_size(box, monkeypatch):
    def scan_local(args, progress):
        args.shared.update({box.base + "/mine": 90 * cli.MB, box.base + "/cloud": 90 * cli.MB})
        return scan.ProjectWalk(), [scan.Item(os.path.dirname(put(f"{box.base}/{n}/a")), cli.MB)
                                    for n in ("mine", "cloud")]
    monkeypatch.setattr(cli, "_scan_local", scan_local)
    monkeypatch.setattr(safety, "in_synced_folder", lambda path: path.endswith("/cloud"))
    items = {os.path.basename(i.path): i for i in desktop.findings({})[0]}
    assert items["mine"].size == cli.MB and "shared with other folders" in items["mine"].why
    assert items["cloud"].size == 91 * cli.MB and "shared" not in items["cloud"].why


def test_why_never_counts_the_disk_twice(monkeypatch):
    gb = 10**9
    monkeypatch.setattr(space, "measure_places", lambda *a: pytest.fail("read the disk again"))
    monkeypatch.setattr(space, "capacity", lambda: space.Capacity(245 * gb, 20 * gb))
    monkeypatch.setattr(space, "trash_info", lambda: space.TrashInfo(0, 0))
    monkeypatch.setattr(space, "local_snapshots", lambda: None)
    monkeypatch.setattr(space, "simulator_runtimes", lambda: None)
    monkeypatch.setattr(space, "volumes", lambda: {
        "system": 12 * gb, "preboot": 8 * gb, "vm": 5 * gb, "data": 200 * gb})
    rows = ask("why", snapshot={"places": {"/a": 100 * gb, "/b": 40 * gb}, "children": {}})["rows"]
    sizes = {r["name"]: r["size"] for r in rows if r["group"] in ("Folder", "Volume")}
    assert sum(sizes.values()) == 225 * gb
    assert sizes["Private data"] == 60 * gb and sizes["Swapped memory"] == 5 * gb


def test_history_does_not_count_what_was_stored_plain_again():
    history.Run("compress").record("compressed", "/tools", 5000)
    assert ask("history")["rows"][0]["step"] == "compressed"
    time.sleep(0.01)
    history.Run("expand").record("expanded", "/tools", -5000)
    assert sorted(r["step"] for r in ask("history")["rows"]) == ["expanded", "plain"]
    time.sleep(0.01)
    history.Run("compress").record("compressed", "/tools", 5000)
    assert sorted(r["step"] for r in ask("history")["rows"]) == ["compressed", "expanded", "plain"]


# ---- words ----

@mac_only
def test_compressing_is_good_news(box, monkeypatch):
    monkeypatch.setattr(compress, "RECENT_SECONDS", -DAY)
    monkeypatch.setattr(compress, "running_apps", set)
    monkeypatch.setattr(compress, "free_space", lambda path="": 10**12)
    put(box.base + "/tool/a.txt", b"hello " * 20_000)
    rows = [r for r in ask("compress", root=box.base + "/tool")["rows"] if r["action"]]
    result = act("compress", rows, root=box.base + "/tool")
    assert result["done"] and result["problems"] == []
    assert result["notes"][0].startswith("1 file ·")


def test_folders_that_could_not_be_compressed_are_said(monkeypatch):
    plan = workspace.Plan({"mode": "compress"})
    place = compress.Place("/tool", "Tool")
    monkeypatch.setattr(compress, "free_space", lambda path="": 10**12)
    monkeypatch.setattr(compress, "running_apps", set)
    monkeypatch.setattr(compress, "compress", lambda *a, **k: compress.Result(
        2, 100, 50, errors=["/tool/x: busy"]))
    assert plan.compress_one(place, False).startswith("2 files")
    assert "1 folder stayed" in plan.troubles[0]
    monkeypatch.setattr(compress, "compress", lambda *a, **k: compress.Result(
        errors=["/tool/x: busy"]))
    with pytest.raises(ValueError, match="busy"):
        plan.compress_one(place, False)


def test_an_open_apps_caches_are_not_offered(box, monkeypatch):
    piece = apps.Piece(os.path.dirname(put(box.base + "/Caches/com.x.game/a")), apps.CACHE)
    app = apps.App("/Applications/Game.app", "com.x.game", pieces=[piece])
    monkeypatch.setattr(apps, "survey", lambda measure, only: [app])

    def cache():
        return next(r for r in ask("apps")["rows"] if r["path"] == piece.path)
    assert cache()["action"] and cache()["direct"]
    app.open, app.blocked = True, "Open right now. Quit it first."
    assert not cache()["action"] and not cache()["direct"] and "Quit it" in cache()["blocked"]


def test_a_cache_named_after_an_app_is_not_an_app(box):
    cache = os.path.dirname(put(box.base + "/Caches/com.barzle.app/data"))
    app = os.path.dirname(os.path.dirname(put(box.base + "/zoom.us.app/Contents/Info.plist")))
    broken = os.path.dirname(put(box.base + "/Broken.app/data"))
    assert safety.is_safe_to_trash(cache)[0] and safety.is_safe_to_trash(cache + "/data")[0]
    assert not safety.is_safe_to_trash(app)[0]
    assert not safety.is_safe_to_trash(app + "/Contents")[0]
    assert not safety.is_safe_to_trash(broken)[0]


# ---- one thing from the disk map ----

def test_a_folder_from_the_map_can_go_and_come_back(box):
    folder = os.path.dirname(put(box.base + "/Movies/old cut/film.mov"))
    pick = dict(value=folder, size=5000)
    [row] = ask("item", **pick)["rows"]
    assert (row["name"], row["size"], row["action"]) == ("old cut", 5000, "Move to Trash")
    assert act("item", [row], **pick)["done"] == [row["id"]]
    assert not os.path.exists(folder)
    assert ask("item", **pick)["rows"] == []        # gone, and that's no error
    [row] = ask("history")["rows"]
    assert act("history", [row])["done"] and os.path.exists(folder + "/film.mov")


def test_the_map_never_offers_what_something_needs(box, monkeypatch):
    def why(path, make=True):
        if make:
            put(path + "/x")
        [row] = ask("item", value=path)["rows"]
        assert row["action"] == ""
        return row["blocked"]
    assert "Look inside" in why(box.base + "/Library/Fonts")
    assert "Look inside" in why(box.base + "/.pyenv")
    monkeypatch.setattr(apps, "FOLDERS", (box.base + "/Applications",))
    assert "Apps" in why(box.base + "/Applications/Game.app")
    ignore.add(box.base + "/Work/keep")
    put(box.base + "/Work/keep/a")
    assert "excluded" in why(box.base + "/Work")
    assert "outside" in why("/usr/bin", make=False)
    monkeypatch.setattr(safety, "tracked_file_count", lambda path: 3)
    assert "Projects" in why(box.base + "/code/app")
    monkeypatch.setattr(safety, "in_synced_folder", lambda path: True)
    assert "Synced" in why(box.base + "/Desktop/thing")


def test_the_map_never_takes_an_open_apps_data(box, monkeypatch):
    path = os.path.dirname(put(box.base + "/Library/Application Support/Game/save"))
    monkeypatch.setattr(leftovers, "running", lambda: SimpleNamespace(uses=lambda name: True))
    assert "Quit it" in ask("item", value=path)["rows"][0]["blocked"]


def test_data_two_apps_use_is_listed_with_both_and_counted_once(box, monkeypatch):
    library = box.base + "/Library"
    data = os.path.dirname(put(library + "/Application Support/Sketch/x"))
    found = [apps.App("/Applications/Sketch.app", "com.x.sketch", names=["Sketch"]),
             apps.App("/Applications/Sketch Handler.app", "com.x.handler",
                      names=["Sketch Handler", "Sketch"]),
             apps.App(box.base + "/Applications/Sketch.app", "com.x.sketch", names=["Sketch"])]
    monkeypatch.setattr(apps, "LIBRARY", library)
    monkeypatch.setattr(apps, "paths", lambda: [a.path for a in found])
    monkeypatch.setattr(apps, "read", {a.path: a for a in found}.__getitem__)
    monkeypatch.setattr(apps, "_last_used", lambda paths: {})
    monkeypatch.setattr(automatic, "measure", lambda paths: [100] * len(paths))
    rows = ask("apps")["rows"]
    sizes = {r["path"]: r["size"] for r in rows if r["group"] == "App"}
    assert [sizes[a.path] for a in found] == [200, 100, 100]
    shared = {r["parent"]: r["blocked"] for r in rows if r["path"] == data}
    assert shared == {found[0].path: "Sketch Handler uses this too",
                      found[1].path: "Sketch uses this too",
                      found[2].path: "The copy in /Applications uses this too"}
    assert all(r["action"] == "" for r in rows if r["path"] == data)
