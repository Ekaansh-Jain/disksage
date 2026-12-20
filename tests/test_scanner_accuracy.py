"""The scanner's judgment, case by case, on layouts copied from a real Mac.

Every case here was a wrong answer once (offered when it held something you
made, or missed when it was a plain cache). Each one is built as the real
folder looks on disk, by name and layout, so the test checks what the scanner
would see.
"""

import os
import time

import pytest

from disksage import classify, cli, contents, knowledge, leftovers, scan
from disksage.scan import Item

HOME = os.path.expanduser("~")
SUPPORT = os.path.join(HOME, "Library/Application Support")
OLD = time.time() - 300 * 86400
MB = 1_000_000


def _touch(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _age(top, when=OLD):
    for dirpath, dirnames, filenames in os.walk(top):
        for n in dirnames + filenames:
            os.utime(os.path.join(dirpath, n), (when, when))
    os.utime(top, (when, when))


# ---- Chromium caches: recognized by layout, not by name ----

def _simple_cache(folder):
    _touch(os.path.join(folder, "index"))
    _touch(os.path.join(folder, "index-dir", "the-real-index"))
    for h in ("0092ad4b49824fe3_0", "014ee23fe2ffeba9_0", "01b535203bed5e71_s"):
        _touch(os.path.join(folder, h))


def test_chromium_cache_layouts_are_recognized(tmp_path):
    http = tmp_path / "Cache"                       # Cache/Cache_Data + No_Vary_Search
    _simple_cache(str(http / "Cache_Data"))
    _touch(str(http / "No_Vary_Search" / "journal.baj"))
    gpu = tmp_path / "GPUCache"                     # block-file backend
    for n in ("index", "data_0", "data_1"):
        _touch(str(gpu / n))
    code = tmp_path / "Code Cache"                  # js/, wasm/, electron-preload/
    _simple_cache(str(code / "js"))
    _simple_cache(str(code / "wasm"))
    _touch(str(code / "electron-preload" / ("ab" * 32 + "-" + "cd" * 32 + ".cache")))
    v8 = tmp_path / "CachedData"                    # VS Code: one folder per build
    os.makedirs(v8 / ("a" * 40) / "chrome")
    os.makedirs(v8 / ("b" * 40) / "chrome")
    for p in (http, gpu, code, v8):
        assert contents.is_chromium_cache(str(p)), p


def test_a_folder_named_cache_that_holds_your_files_is_not_a_cache(tmp_path):
    mine = tmp_path / "Cache"
    _touch(str(mine / "thesis.docx"))
    _touch(str(mine / "notes.txt"))
    assert not contents.is_chromium_cache(str(mine))
    empty = tmp_path / "CachedData"
    os.makedirs(empty / ("a" * 40))                  # hash folder without Chromium's cache
    assert not contents.is_chromium_cache(str(empty))


def test_classify_promotes_only_a_verified_chromium_cache():
    real = os.path.join(SUPPORT, "SomeElectronApp", "Cache")
    _simple_cache(os.path.join(real, "Cache_Data"))
    fake = os.path.join(SUPPORT, "SomeEditor", "Cache")
    _touch(os.path.join(fake, "draft.docx"))
    a, b = Item(real, 50 * MB, "dir"), Item(fake, 50 * MB, "dir")
    classify.annotate_known([a, b])
    assert a.tier == "safe" and "Chromium" in a.label
    assert b.tier == "review"


# ---- What a folder holds ----

def test_inside_finds_what_no_download_brings_back(tmp_path):
    _touch(str(tmp_path / "mc/saves/My good world/level.dat"))
    _touch(str(tmp_path / "mc/saves/New World/level.dat"))
    _touch(str(tmp_path / "local/run/abc/mysql/data/ibdata1"))
    _touch(str(tmp_path / "emu/mGBA/Battery Saves/Pokemon - Emerald.sav"))
    _touch(str(tmp_path / "proj/repo/.git/HEAD"), b"ref: refs/heads/main\n")
    _touch(str(tmp_path / "keys/id_ed25519"))
    assert contents.inspect(str(tmp_path / "mc")).describe() == "2 Minecraft worlds"
    assert contents.inspect(str(tmp_path / "local")).describe() == "a database server's data"
    assert contents.inspect(str(tmp_path / "emu")).describe() == "game saves"
    assert contents.inspect(str(tmp_path / "proj")).describe() == "a git repository"
    assert contents.inspect(str(tmp_path / "keys")).describe() == "a key or certificate"


def test_inside_ignores_what_an_app_ships(tmp_path):
    _touch(str(tmp_path / "Google/DriveFS/Resources/roots.pem"))           # public certs
    _touch(str(tmp_path / "Google/Chrome/Profile 7/Extensions/x/1.0/colorbox.ai"))
    _touch(str(tmp_path / "Blender/5.1/config/userpref.blend"))           # settings
    _touch(str(tmp_path / "Steam/Steam.AppBundle/Steam/Contents/MacOS/Notices.doc"))
    _touch(str(tmp_path / "venv/lib/python3.11/site-packages/certifi/cacert.pem"))
    _touch(str(tmp_path / "game/assets/objects/ab/save.sav"))              # inside game files
    assert not contents.inspect(str(tmp_path)).precious


def test_a_walk_cut_short_counts_as_unknown(tmp_path, monkeypatch):
    for i in range(30):
        _touch(str(tmp_path / f"f{i}"))
    monkeypatch.setattr(contents, "MAX_ENTRIES", 10)
    assert not contents.inspect(str(tmp_path)).complete


# ---- Leftovers of removed apps ----

def test_a_removed_apps_folder_with_worlds_or_a_database_is_kept():
    worlds = os.path.join(SUPPORT, "OldLauncher")
    _touch(os.path.join(worlds, "saves", "World", "level.dat"))
    db = os.path.join(SUPPORT, "OldSiteTool")
    _touch(os.path.join(db, "run", "x", "mysql", "data", "ibdata1"))
    for p in (worlds, db):
        _age(p)
    a, b = Item(worlds, 30 * MB, "dir"), Item(db, 30 * MB, "dir")
    classify.annotate_known([a, b])
    assert a.tier == "keep" and "Minecraft world" in a.why
    assert b.tier == "keep" and "database" in b.why


def test_an_offered_leftover_goes_whole_and_is_counted_once():
    top = os.path.join(SUPPORT, "GoneEditor")
    _touch(os.path.join(top, "User", "settings.json"), b"x" * MB)
    _simple_cache(os.path.join(top, "CachedData-not"))         # plain folder
    cached = os.path.join(top, "CachedData")
    os.makedirs(os.path.join(cached, "c" * 40, "chrome"))
    _touch(os.path.join(cached, "c" * 40, "chrome", "blob"), b"y" * MB)
    _age(top)
    items = [Item(top, 1 * MB, "dir"), Item(cached, 1 * MB, "dir")]
    classify.annotate_known(items)
    assert [i.path for i in items] == [top]
    assert items[0].source == "leftover" and items[0].size >= 2 * MB


@pytest.mark.parametrize("name", ["DifferentialPrivacy", "SESStorage", "Knowledge",
                                  "com.apple.wallpaper", "contactsd"])
def test_apples_own_folders_are_never_leftovers(name):
    path = os.path.join(SUPPORT, name)
    _touch(os.path.join(path, "x"))
    _age(path)
    assert not leftovers.is_leftover(path, leftovers.Installed())


def test_matching_needs_a_whole_word_not_a_fragment():
    apps = leftovers.Installed(["com.unity3d.unityhub", "com.apple.audio.AudioMIDISetup"],
                               ["Unity Hub", "Audio MIDI Setup", "Brave Browser"])
    apps.add_names(["launch", "open", "code"])         # command-line tools
    assert apps.uses("UnityHub")                         # camelCase split
    assert apps.uses("BraveSoftware")                    # a 5+ letter app word inside
    assert not apps.uses("tlauncher")                    # not because of `launch`
    assert not apps.uses("OpenEmu")                      # not because of `open`
    assert not apps.uses("Universal Audio")              # "audio" is too common a word


# ---- Rules from the audit ----

@pytest.mark.parametrize("rel, tier", [
    ("Library/Caches/SiriTTS", "safe"),
    ("Library/Caches/com.apple.python", "safe"),
    ("Library/Caches/unstop-smarthire-updater", "safe"),
    ("Library/Caches/com.uaudio.ua-connect.update", "safe"),
    ("Library/Caches/com.apple.passd", "review"),
    ("Library/Caches/icloudmailagent", "review"),
    ("Library/Caches/com.apple.CloudTelemetry", "review"),
    ("Library/Application Support/Google/Chrome/OptGuideOnDeviceModel", "review"),
    ("Library/Application Support/Google/Chrome/screen_ai", "review"),
    ("Library/Application Support/Spotify/PersistentCache/Update", "safe"),
    ("Library/Application Support/minecraft/assets", "review"),
    ("Library/Application Support/minecraft/versions", "review"),
    ("Library/Application Support/Google/Chrome/Profile 1/Service Worker/CacheStorage", "safe"),
])
def test_audited_paths(rel, tier):
    assert knowledge.look_up(os.path.join(HOME, rel)).tier == tier


def test_minecraft_saves_are_never_a_rule_match():
    assert knowledge.look_up(os.path.join(SUPPORT, "minecraft", "saves")) is None


def test_a_service_worker_is_offered_by_its_caches_only():
    sw = os.path.join(SUPPORT, "SomeBrowser", "Default", "Service Worker")
    for part in ("CacheStorage", "ScriptCache", "Database"):
        _touch(os.path.join(sw, part, "x"))
    found = scan._drill_one(os.path.join(SUPPORT, "SomeBrowser"),
                            SUPPORT.rstrip(os.sep).count(os.sep))
    assert sorted(os.path.basename(p) for p in found) == ["CacheStorage", "ScriptCache"]


def test_a_cache_of_an_open_app_is_not_pre_ticked():
    firefox = Item(os.path.join(HOME, "Library/Caches/Firefox"), 900 * MB, "dir", "safe",
                   "Browser cache", "rebuilds", "knowledge")
    pip = Item(os.path.join(HOME, "Library/Caches/pip"), 50 * MB, "dir", "safe", "pip cache",
               "rebuilds", "knowledge")
    classify.mark_in_use([firefox, pip], leftovers.Installed(["org.mozilla.firefox"],
                                                             ["Firefox"]))
    assert firefox.in_use == "Firefox" and "quit it first" in firefox.why
    assert not cli._default_checked(firefox) and cli._default_checked(pip)
