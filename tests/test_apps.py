"""Finding what an app keeps, and removing only that."""

import os
import plistlib
from pathlib import Path

import pytest

from epura import apps, automatic, compress, history, offload, safety, workspace


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """Applications and a Library inside the test home, so removal is allowed."""
    home = Path(safety.HOME) / f"apps-{tmp_path.name}"
    folder, library = home / "Applications", home / "Library"
    folder.mkdir(parents=True)
    library.mkdir()
    trash = tmp_path / "Trash"
    trash.mkdir()
    monkeypatch.setattr(apps, "FOLDERS", (str(folder),))
    monkeypatch.setattr(apps, "LIBRARY", str(library))
    monkeypatch.setattr(apps, "CASKS", (str(home / "Caskroom"),))
    monkeypatch.setattr(apps, "_last_used", lambda found: {})
    monkeypatch.setattr(compress, "running_apps", lambda: set(mac.open))
    monkeypatch.setattr(history, "HISTORY_FILE", str(tmp_path / "history"))

    def to_trash(path):
        dest = trash / Path(path).name
        os.rename(path, dest)
        return str(dest)
    monkeypatch.setattr(safety, "trash", to_trash)

    class Mac:
        open: list = []

        def app(self, name, bid, where="", **info):
            path = folder / where / f"{name}.app"
            (path / "Contents").mkdir(parents=True)
            with open(path / "Contents/Info.plist", "wb") as fh:
                plistlib.dump({"CFBundleIdentifier": bid, **info}, fh)
            return str(path)

        def keeps(self, path, size=1000):
            (library / path).mkdir(parents=True, exist_ok=True)
            (library / path / "data").write_bytes(b"0" * size)
            return str(library / path)

        def found(self, name):
            app = next(a for a in apps.survey() if a.name == name)
            return {os.path.relpath(p.path, library): p.shared for p in app.pieces}

    mac = Mac()
    mac.home, mac.folder, mac.library = home, folder, library
    yield mac
    import shutil
    shutil.rmtree(home, ignore_errors=True)


def rows(**values):
    return workspace.dispatch({"mode": "apps", **values})["rows"]


def test_an_apps_folders_are_found_by_id_name_and_maker(mac):
    mac.app("Chat", "com.maker.chat", CFBundleName="Chat Pro")
    mac.app("Fire Browser", "com.fire.Browser")
    for path in ("Caches/com.maker.chat", "Application Support/Chat Pro", "Logs/Chat",
                 "Application Support/FireSoftware/Fire-Browser", "Caches/Fire/Browser",
                 "Application Support/Chatter", "Application Support/maker"):
        mac.keeps(path)
    assert set(mac.found("Chat")) == {"Caches/com.maker.chat", "Application Support/Chat Pro",
                                      "Logs/Chat"}
    assert set(mac.found("Fire Browser")) == {
        "Application Support/FireSoftware/Fire-Browser", "Caches/Fire/Browser"}


def test_a_folder_two_apps_use_is_offered_for_neither(mac):
    mac.app("Suite", "com.maker.one")
    mac.app("Suite", "com.maker.two", where="Old")
    mac.keeps("Application Support/Suite")
    assert mac.found("Suite")["Application Support/Suite"].startswith("The copy in ")
    shared = [r for r in rows() if r["group"] == apps.DATA]
    assert all(r["blocked"].startswith("The copy in ") and not r["action"] for r in shared)


def test_makers_and_common_names_never_match_a_whole_vendor_folder(mac):
    mac.app("Google", "com.google.thing")
    mac.app("App", "org.x.app")
    for path in ("Application Support/Google/Chrome", "Application Support/App",
                 "Caches/Google/Other"):
        mac.keeps(path)
    assert mac.found("Google") == {} and mac.found("App") == {}


def test_links_broken_apps_and_nested_folders_do_no_harm(mac):
    broken = mac.folder / "Broken.app/Contents"
    broken.mkdir(parents=True)
    (broken / "Info.plist").write_bytes(b"\x00nonsense")
    mac.app("Linked", "com.x.linked")
    os.symlink(mac.folder / "Linked.app", mac.folder / "Also.app")
    target = mac.keeps("elsewhere")
    os.makedirs(mac.library / "Caches")
    os.symlink(target, mac.library / "Caches/com.x.linked")
    assert mac.found("Broken") == {} and mac.found("Linked") == {}
    assert {a.name for a in apps.survey()} == {"Broken", "Linked"}


def test_removing_an_app_takes_what_was_ticked_and_history_brings_it_back(mac):
    app = mac.app("Game", "com.x.game")
    cache, saves = mac.keeps("Caches/com.x.game"), mac.keeps("Application Support/Game")
    listed = rows()
    ticked = [r for r in listed if r["group"] == "The app" or r["safe"]]
    assert {r["path"] for r in ticked} == {app, cache}
    result = workspace.dispatch({"mode": "apps", "ids": [r["id"] for r in ticked],
                                 "paths": [r["path"] for r in ticked], "confirm": "yes"})
    assert len(result["done"]) == 2 and not os.path.exists(app) and not os.path.exists(cache)
    assert os.path.exists(saves)
    back = workspace.dispatch({"mode": "history"})["rows"]
    assert {r["name"] for r in back} == {"Game", "Game · caches and logs"}
    workspace.dispatch({"mode": "history", "ids": [r["id"] for r in back], "confirm": "yes"})
    assert os.path.exists(app) and os.path.exists(cache + "/data")


def test_an_open_app_and_everything_it_keeps_stay(mac):
    app = mac.app("Game", "com.x.game")
    cache = mac.keeps("Caches/com.x.game")
    listed = rows()
    mac.open.append(app)
    try:
        assert all(r["blocked"] for r in rows() if r["group"] == "The app")
        ids = [r["id"] for r in listed if r["path"] == cache and r["action"]]
        result = workspace.dispatch({"mode": "apps", "ids": ids, "paths": [cache],
                                     "confirm": "yes"})
        assert result["done"] == [] and "Quit it first" in result["problems"][0]
        assert os.path.exists(cache)
    finally:
        mac.open.clear()


def test_when_the_app_cannot_go_its_files_stay_too(mac, monkeypatch):
    mac.app("Game", "com.x.game")
    saves = mac.keeps("Application Support/Game")

    def refuse(path):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(safety, "trash", refuse)
    monkeypatch.setattr(apps, "_ask_finder", lambda path, exc: (_ for _ in ()).throw(exc))
    picked = [r for r in rows() if r["action"]]
    result = workspace.dispatch({"mode": "apps", "ids": [r["id"] for r in picked],
                                 "paths": [r["path"] for r in picked], "confirm": "yes"})
    assert result["done"] == [] and os.path.exists(saves)
    assert "Stayed, because Game is still here" in result["result"]


def test_epura_excluded_apps_and_system_apps_are_not_offered(mac, monkeypatch):
    mac.app("Epura", "com.ekaanshjain.epura")
    mine = mac.app("Mine", "com.x.mine")
    system = mac.app("System", "com.apple.system")
    monkeypatch.setattr(apps.ignore, "is_ignored", lambda p: p == mine)
    monkeypatch.setattr(apps, "_part_of_macos", lambda p: p == system)
    listed = {r["name"]: r for r in rows() if r["group"] == "The app"}
    assert set(listed) == {"Epura", "Mine"} and not any(r["action"] for r in listed.values())


def test_private_containers_are_named_and_never_opened(mac):
    mac.app("Notes", "com.x.notes")
    mac.keeps("Containers/com.x.notes")
    [row] = [r for r in rows() if r["group"] == "Stays"]
    assert row["blocked"] and row["size"] == 0


def test_homebrew_apps_are_marked(mac):
    mac.app("Code", "com.x.code")
    (mac.home / "Caskroom/visual-code/1.2/Code.app").mkdir(parents=True)
    assert next(r for r in rows() if r["group"] == "App")["tag"] == "visual-code"


def test_an_app_you_removed_here_is_not_brought_up_again(mac):
    mac.app("Game", "com.x.game")
    automatic._write(automatic.STATE, {"apps": {"com.x.game": {"name": "Game", "names": []}}})
    [row] = [r for r in rows() if r["group"] == "The app"]
    workspace.dispatch({"mode": "apps", "ids": [row["id"]], "paths": [row["path"]],
                        "confirm": "yes"})
    assert automatic.state()["apps"] == {}


# ---- iCloud ----

@pytest.fixture
def drive(monkeypatch, tmp_path):
    root = tmp_path / "Drive"
    root.mkdir()
    monkeypatch.setattr(offload, "places", lambda: [str(root)])
    monkeypatch.setattr(offload, "last_opened", lambda p: None)
    monkeypatch.setattr(offload.xattrs, "added_time", lambda p: None)
    monkeypatch.setattr(offload.xattrs, "has", lambda p, name: "pinned" in Path(p).name)
    monkeypatch.setattr(history, "HISTORY_FILE", str(tmp_path / "history"))

    def add(name, size=20_000, when=1):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(size))
        os.utime(path, (when, when))
        return str(path)
    return add


def test_only_files_icloud_really_has_are_offered(drive):
    import time
    film = drive("film.mov")
    drive("uploading.mov")
    drive("pinned.mov")
    drive("recent.mov", when=time.time())
    drive("small.mov", size=10)
    drive("project/.git/HEAD")
    drive("project/data.bin")
    drive("Library.photoslibrary/original.heic")
    drive("node_modules/x.bin")
    found = offload.find(8192, check=lambda p: "uploading" not in p)
    assert [f.path for f in found] == [film]


def test_a_download_is_removed_and_the_file_is_not(drive, monkeypatch):
    film = drive("film.mov")
    monkeypatch.setattr(offload, "find", lambda only=None: [offload.CloudFile(film, 5, 1.0)])
    asked = []
    monkeypatch.setattr(offload, "evict", asked.append)
    [row] = workspace.dispatch({"mode": "icloud"})["rows"]
    result = workspace.dispatch({"mode": "icloud", "ids": [row["id"]], "paths": [film],
                                 "confirm": "yes"})
    assert result["done"] and asked == [film] and os.path.exists(film)
    [entry] = history.entries()
    assert entry.action == "offloaded" and not entry.undoable


def test_macos_says_an_ordinary_file_is_not_in_icloud(tmp_path):
    file = tmp_path / "a"
    file.write_text("x")
    assert offload.in_cloud(str(file)) is False
    with pytest.raises(OSError):
        offload.evict(str(file))
    assert file.exists()


def test_the_quick_answers_name_what_holds_space(monkeypatch):
    from epura import space, tools
    monkeypatch.setattr(space, "capacity", lambda: space.Capacity(100, 40, 70))
    monkeypatch.setattr(space, "trash_info", lambda: space.TrashInfo(3, 5000))
    monkeypatch.setattr(space, "local_snapshots", lambda: None)
    monkeypatch.setattr(tools, "docker_report", lambda: None)
    found = workspace.dispatch({"mode": "held"})["rows"]
    assert [r["group"] for r in found] == ["trash", "purgeable"]
