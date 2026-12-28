"""Odd names, odd repositories and odd moments: what a third look found.

Like the second one, all of it happens in pytest's own temporary folder, and
the Trash is a plain folder in it."""

import os
import subprocess
import unicodedata

import pytest
from test_second_audit import act, ask, box, mac_only, put  # noqa: F401

from epura import apps, classify, downloads, history, ignore, safety, scan


def git(folder, *args):
    done = subprocess.run(["git", "-C", folder, "-c", "user.name=a", "-c", "user.email=a@b.c", *args],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def project(folder):
    put(folder + "/a.txt")
    git(folder, "init", "-q")
    git(folder, "add", ".")
    git(folder, "commit", "-qm", "one")
    return folder


def why(path):
    rows = ask("item", value=path, size=5000)["rows"]
    return rows[0]["blocked"] if rows else "nothing there"


# ---- moving something from the map ----

def test_a_folder_with_unpushed_work_deep_inside_stays(box):  # noqa: F811
    app = project(box.base + "/code/clients/app")
    assert "“app” has work that’s only here: 1 commit" in why(box.base + "/code")
    # The same work, once it's somewhere else too.
    subprocess.run(["git", "init", "-q", "--bare", box.base + "/remote.git"], check=True)
    git(app, "remote", "add", "origin", box.base + "/remote.git")
    git(app, "push", "-q", "origin", "HEAD:main")
    git(app, "fetch", "-q")
    assert why(box.base + "/code") == ""
    put(app + "/a.txt", b"changed")
    assert "1 uncommitted change" in why(box.base + "/code")
    git(app, "stash")
    assert "1 stash" in why(box.base + "/code")


def test_worktrees_bare_repositories_and_git_folders_stay(box):  # noqa: F811
    app = project(box.base + "/app")
    git(app, "worktree", "add", "-q", box.base + "/side")
    assert why(box.base + "/side") == ""        # its commits are in the project
    put(box.base + "/side/a.txt", b"changed")
    assert "uncommitted" in why(box.base + "/side")
    subprocess.run(["git", "clone", "-q", "--bare", app, box.base + "/all.git"], check=True)
    assert "only here" in why(box.base + "/all.git")
    assert "part of a Git project" in why(app + "/.git/objects")


def test_a_repository_git_cant_read_stays(box):  # noqa: F811
    app = project(box.base + "/code/app")
    os.remove(app + "/.git/HEAD")
    assert "could not verify" in why(box.base + "/code")


def test_what_tools_run_from_stays(box, monkeypatch):  # noqa: F811
    monkeypatch.setattr(history, "STATE_DIR", box.base + "/.local/state/epura")
    for path in (".pyenv/versions/3.10.1/bin/python", ".nvm/versions/node/v20/bin/node",
                 ".rustup/toolchains/stable/bin/rustc", ".cargo/bin/cargo", ".local/bin/tool",
                 ".local/state/epura/history.jsonl", ".Trash/old", ".cache/some/data"):
        put(f"{box.base}/{path}")
    for path in (".pyenv/versions/3.10.1", ".pyenv/versions", ".nvm/versions/node/v20",
                 ".rustup/toolchains", ".cargo/bin", ".local/bin/tool"):
        assert "tools run from here" in why(f"{box.base}/{path}")
    assert "history" in why(box.base + "/.local/state")
    assert "Trash already" in why(box.base + "/.Trash/old")
    assert why(box.base + "/.cache/some") == ""


@pytest.mark.parametrize("name", [
    "two\nlines", "-rf", "100%", "“q” $(x) `y`", "x" * 250, "  spaces  ", "😀", "a:b", "it's",
    unicodedata.normalize("NFD", "é.txt"), "[1]*?"])
def test_any_name_can_go_and_come_back(box, name):  # noqa: F811
    path = put(f"{box.base}/odd/{name}")
    about = dict(value=path, size=5000)
    assert act("item", ask("item", **about)["rows"], **about)["problems"] == []
    assert not os.path.exists(path)
    back = [r for r in ask("history")["rows"] if r["action"]]
    assert act("history", back)["problems"] == []
    assert os.path.exists(path)


# ---- exclusions ----

@mac_only
def test_an_exclusion_works_however_it_was_typed(box):  # noqa: F811
    put(box.base + "/Projects/Data/x")
    put(box.base + "/" + unicodedata.normalize("NFD", "Café") + "/x")
    ignore.add(box.base + "/projects/data")
    ignore.add(box.base + "/" + unicodedata.normalize("NFC", "Café"))
    assert not safety.is_safe_to_trash(box.base + "/Projects/Data")[0]
    assert not safety.is_safe_to_trash(box.base + "/Projects")[0]
    assert not safety.is_safe_to_trash(box.base + "/" + unicodedata.normalize("NFD", "Café"))[0]
    assert not ignore.add(box.base + "/Projects/DATA")      # on the list already


def test_exclusions_with_brackets_links_and_dots(box):  # noqa: F811
    for path in ("we[ird]/x", "real/x", "a/x", "b/x", "other/x"):
        put(f"{box.base}/{path}")
    os.symlink(box.base + "/real", box.base + "/link")
    ignore.add(box.base + "/we[ird]")
    ignore.add(box.base + "/link")
    ignore.add(box.base + "/a/../b/")
    for name in ("we[ird]", "real", "b"):
        assert not safety.is_safe_to_trash(f"{box.base}/{name}")[0], name
    for name in ("a", "other"):
        assert safety.is_safe_to_trash(f"{box.base}/{name}")[0], name


# ---- downloads, the Trash, copies ----

@pytest.mark.parametrize("name, installed, newer", [
    ("Firefox 151.dmg", "150.0.2", True), ("Firefox 150.dmg", "150.0.2", False),
    ("Firefox 151 (2).dmg", "150.0.2", True), ("Firefox (2).dmg", "1.0", False),
    ("Firefox-arm64.dmg", "4.38", False), ("Firefox-macOS14.dmg", "4.38", False),
    ("Firefox_x86_64.dmg", "4.38", False), ("Firefox-4.39.0-arm64.dmg", "4.38", True)])
def test_a_newer_installer_with_a_short_version(name, installed, newer):
    assert downloads.installer_for(name, {"firefox": "Firefox"}) == "Firefox"
    assert downloads._is_update(name, "Firefox", installed) is newer


def test_the_trash_is_known_after_the_disk_got_another_number(box):  # noqa: F811
    path = os.path.dirname(put(box.base + "/Foo/x"))
    history.Run("t").record("trashed", path, 5000, trash_path=safety.trash(path))
    entry = history.entries()[0]
    disk, number = entry.trash_id.split(":")
    entry.trash_id = f"{int(disk) + 3}:{number}"
    assert entry.in_trash()
    entry.trash_id = f"{disk}:{int(number) + 1}"
    assert not entry.in_trash()


@mac_only
def test_a_copy_made_in_finder_doesnt_hide_a_big_file(box):  # noqa: F811
    one, two = put(box.base + "/m/one.mov", os.urandom(3_000_000)), box.base + "/m/two.mov"
    subprocess.run(["cp", "-c", one, two], check=True)
    os.sync()
    files = [scan.FileInfo(p, os.stat(p).st_size, scan.size_on_disk(os.stat(p))) for p in (one, two)]
    rows = classify.build_file_items(files, 1_000_000)
    assert sorted(r.path for r in rows) == [one, two]
    for row in rows:
        assert row.size < 300_000 and "shared with a copy" in row.why


def test_an_app_outside_applications_says_where_to_go(box, monkeypatch):  # noqa: F811
    monkeypatch.setattr(apps, "FOLDERS", (box.base + "/Applications",))
    for folder in ("Applications", "Downloads"):
        put(f"{box.base}/{folder}/Game.app/Contents/Info.plist")
    assert "Remove apps in Apps" in why(box.base + "/Applications/Game.app")
    assert "Finder" in why(box.base + "/Downloads/Game.app")
