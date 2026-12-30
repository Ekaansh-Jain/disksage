"""Folders in ~/Library/Application Support that no installed app uses."""

import os
import subprocess
import time

from epura import classify, cli, leftovers
from epura.scan import Item

HOME = os.path.expanduser("~")
SUPPORT = os.path.join(HOME, "Library/Application Support")
OLD = time.time() - 200 * 86400
MB = 1_000_000


def _folder(name, when=OLD, size=1):
    path = os.path.join(SUPPORT, name)
    os.makedirs(path, exist_ok=True)
    f = os.path.join(path, "data.bin")
    with open(f, "wb") as fh:
        fh.write(b"x" * size)
    for p in (f, path):
        os.utime(p, (when, when))
    return path


def _apps():
    return leftovers.Installed(
        ["com.brave.Browser", "com.microsoft.VSCode", "com.anthropic.claudefordesktop"],
        ["Brave Browser", "Visual Studio Code", "Code", "Claude", "SKlauncher"])


def test_installed_apps_match_by_id_name_executable_and_word():
    apps = _apps()
    assert apps.uses("Claude")                                     # name
    assert apps.uses("com.brave.Browser")                          # bundle id
    assert apps.uses("com.anthropic.claudefordesktop.ShipIt")      # under a bundle id
    assert apps.uses("Code")                                       # executable
    assert apps.uses("BraveSoftware")                              # a word of the id
    assert not apps.uses("Kiro")
    assert not apps.uses("tlauncher")      # "launcher" is too common to link two names


def test_a_stale_folder_no_app_uses_is_a_leftover():
    path = _folder("Kiro")
    assert leftovers.is_leftover(path, _apps())
    assert not leftovers.is_leftover(_folder("BraveSoftware"), _apps())


def test_recent_apple_and_daemon_folders_are_never_leftovers():
    assert not leftovers.is_leftover(_folder("minecraft", when=time.time() - 5 * 86400),
                                     _apps())
    assert not leftovers.is_leftover(_folder("com.apple.wallpaper"), _apps())
    assert not leftovers.is_leftover(_folder("contactsd"), _apps())


def test_a_change_deep_inside_counts_as_recent():
    path = _folder("Worlds")
    inner = os.path.join(path, "saves", "world1")
    os.makedirs(inner)
    with open(os.path.join(inner, "level.dat"), "wb") as f:
        f.write(b"x")
    os.utime(path, (OLD, OLD))
    assert not leftovers.is_leftover(path, _apps())


def test_apps_inside_library_or_other_apps_prove_nothing(monkeypatch, tmp_path):
    real_app = tmp_path / "Applications" / "Real.app"
    inside_library = os.path.join(HOME, "Library/Application Support/Wineskin/Wrapper.app")
    nested = str(real_app / "Contents" / "Helpers" / "Helper.app")
    out = "\n".join([str(real_app), inside_library, nested])
    monkeypatch.setattr(leftovers, "_APP_DIRS", [])
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    assert leftovers._app_paths() == {str(real_app)}


def test_a_broken_info_plist_is_skipped(tmp_path):
    app = tmp_path / "Odd.app" / "Contents"
    app.mkdir(parents=True)
    (app / "Info.plist").write_bytes(b"<?xml version='1.0'?><plist><dict>\x00junk")
    assert leftovers._read_app(str(tmp_path / "Odd.app")) == ("", ["Odd"])


def test_classify_offers_a_leftover_as_check_and_keeps_used_app_data(monkeypatch):
    monkeypatch.setattr(leftovers, "_cache", _apps())
    gone = Item(_folder("UnityHub"), 300 * MB, "dir")
    used = Item(_folder("Claude"), 300 * MB, "dir")
    classify.annotate_known([gone, used])
    assert gone.tier == "review" and gone.source == "leftover"
    assert "no installed app" in gone.why and "months ago" in gone.why
    assert used.tier == "keep"
    assert not cli._default_checked(gone)


def test_leftovers_get_their_own_line_outside_the_headline(monkeypatch, capsys):
    items = [
        Item(os.path.join(HOME, "Library/Caches/pip"), 100 * MB, "dir", "safe", "pip cache", "",
             "knowledge"),
        Item(os.path.join(SUPPORT, "Kiro"), 900 * MB, "dir", "review", "Kiro (no app uses it)",
             "", "leftover"),
    ]
    monkeypatch.setattr(cli, "_free_bytes", lambda: 5_000 * MB)
    cli._print_summary(cli.ScanResult(items=items), cli._console())
    out = " ".join(capsys.readouterr().out.split())
    assert f"{cli.human(100 * MB)} can go safely" in out
    assert out.index("Check first") < out.index(f"Left by removed apps {cli.human(900 * MB)}")
    assert "Kiro (no app uses it)" in out
