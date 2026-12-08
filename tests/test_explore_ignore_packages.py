"""Tests for 0.5.0: more caches, the ignore list, `explore`, and package dedupe."""

import os
import shutil
import sys

import pytest

from disksage import cli, explore, ignore, knowledge, packages, scan, xattrs

HOME = os.path.expanduser("~")
MB = 1_000_000


def _make(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


@pytest.fixture(autouse=True)
def _clean_home():
    made = []
    yield made
    for rel in ("Projects", ".nvm", ".pyenv", ".rustup", ".cargo", "Applications"):
        shutil.rmtree(os.path.join(HOME, rel), ignore_errors=True)
    if os.path.exists(ignore.IGNORE_PATH):
        os.remove(ignore.IGNORE_PATH)


# ---- coverage ----

@pytest.mark.parametrize("rel, tier, label", [
    (".cargo/registry", "safe", "Cargo registry cache"),
    ("Library/Caches/go-build", "safe", "Go build cache"),
    ("Library/Caches/CocoaPods", "safe", "CocoaPods cache"),
    ("Library/Caches/JetBrains", "safe", "JetBrains caches"),
    ("go/pkg/mod", "review", "Go module cache"),
    (".android/avd", "review", "Android emulators"),
    (".nvm/versions/node/v18.20.0", "review", "Old Node version (nvm)"),
    (".pyenv/versions/3.9.18", "review", "Old Python version (pyenv)"),
    (".rustup/toolchains/nightly-aarch64-apple-darwin", "review", "Old Rust toolchain"),
    (".cargo/git", "safe", "Cargo git checkouts"),
    (".bun/install/cache", "safe", "Bun cache"),
    ("Library/Caches/deno", "safe", "Deno cache"),
    ("Library/Caches/typescript", "safe", "TypeScript cache"),
    ("Library/Caches/node-gyp", "safe", "node-gyp headers"),
    (".gradle/wrapper/dists", "safe", "Gradle distributions"),
    ("Library/Application Support/Code/CachedExtensionVSIXs", "safe",
     "VS Code extension installers"),
    (".pub-cache", "review", "Dart/Flutter packages"),
    ("Library/Caches/pypoetry", "review", "Poetry cache and envs"),
    ("Library/Android/sdk/system-images", "review", "Android system images"),
])
def test_new_places_are_recognized(rel, tier, label):
    hit = knowledge.look_up(os.path.join(HOME, rel))
    assert hit and hit.tier == tier and hit.label == label


def test_the_language_version_in_use_is_never_offered(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.delenv("PYENV_VERSION", raising=False)
    for v in ("v18.20.0", "v20.11.1", "v20.12.2"):
        os.makedirs(os.path.join(HOME, ".nvm/versions/node", v, "bin"))
    _make(os.path.join(HOME, ".nvm/alias/default"), b"20\n")
    for v in ("3.9.18", "3.12.1"):
        os.makedirs(os.path.join(HOME, ".pyenv/versions", v))
    _make(os.path.join(HOME, ".pyenv/version"), b"3.12.1\n")
    for t in ("stable-aarch64-apple-darwin", "nightly-aarch64-apple-darwin"):
        os.makedirs(os.path.join(HOME, ".rustup/toolchains", t))
    _make(os.path.join(HOME, ".rustup/settings.toml"),
          b'default_toolchain = "stable-aarch64-apple-darwin"\n')
    old = {os.path.relpath(p, HOME) for p in scan.old_language_versions()}
    assert old == {".nvm/versions/node/v18.20.0", ".nvm/versions/node/v20.11.1",
                   ".pyenv/versions/3.9.18", ".rustup/toolchains/nightly-aarch64-apple-darwin"}


# ---- ignore list ----

def test_ignore_add_list_remove_and_globs():
    assert ignore.add("~/Projects/thesis/data")
    assert not ignore.add("~/Projects/thesis/data")
    assert ignore.is_ignored(os.path.join(HOME, "Projects/thesis/data"))
    assert ignore.is_ignored(os.path.join(HOME, "Projects/thesis/data/raw/a.csv"))
    assert not ignore.is_ignored(os.path.join(HOME, "Projects/thesis/data2"))
    ignore.add("~/Projects/*/models")
    assert ignore.is_ignored(os.path.join(HOME, "Projects/a/models/big.bin"))
    assert ignore.listed() == ["~/Projects/thesis/data", "~/Projects/*/models"]
    assert ignore.remove("~/Projects/thesis/data")
    assert not ignore.is_ignored(os.path.join(HOME, "Projects/thesis/data"))


def test_an_ignored_folder_is_never_scanned():
    nm = os.path.join(HOME, "Projects/shop/node_modules")
    _make(os.path.join(nm, "big.bin"), os.urandom(2 * MB))
    _make(os.path.join(HOME, "Projects/shop/package.json"), b"{}")
    assert nm in scan.walk_projects([os.path.join(HOME, "Projects")]).cruft
    assert cli.main(["ignore", "~/Projects/shop/node_modules"]) == 0
    assert nm not in scan.walk_projects([os.path.join(HOME, "Projects")]).cruft
    assert nm not in [i.path for i in scan.scan_dirs(min_size=1)]


# ---- explore ----

def _tree():
    _make(os.path.join(HOME, "Projects/shop/package.json"), b"{}")
    _make(os.path.join(HOME, "Projects/shop/node_modules/react/big.js"), os.urandom(3 * MB))
    _make(os.path.join(HOME, "Projects/ml/pyproject.toml"), b"")
    _make(os.path.join(HOME, "Projects/ml/env311/pyvenv.cfg"), b"home = /x")
    _make(os.path.join(HOME, "Projects/ml/env311/lib/torch.dylib"), os.urandom(2 * MB))
    _make(os.path.join(HOME, "Projects/ml/data/small.txt"), b"hi")
    _make(os.path.join(HOME, "Applications/Notes Pro.app/Contents/MacOS/bin"), os.urandom(MB))
    _make(os.path.join(HOME, "Library/Application Support/Notes Pro/db"), os.urandom(2 * MB))
    m = explore.Measurer([HOME, os.path.join(HOME, "Applications")]).start()
    return m.wait()


def test_explore_measures_once_and_groups(monkeypatch):
    monkeypatch.setattr(explore, "APP_DIRS", (os.path.join(HOME, "Applications"),))
    tree = _tree()
    root = explore.top_level(tree)
    names = [n.name for n in root.rows()]
    assert names[0] == "Projects" and "Home folder" in names and "Apps" in names
    projects = {n.name: n for n in root.children["Projects"].rows()}
    assert set(projects) >= {"shop", "ml"}
    assert projects["shop"].size >= 3 * MB
    assert "rebuildable" in projects["ml"].note        # env311 is a virtualenv
    env = projects["ml"].children["env311"]
    assert explore.label_for(env)[0] == "CHECK"
    data = projects["ml"].children["data"]
    assert [r.name for r in data.rows()] == ["1 smaller file"]
    app = root.children["Apps"].rows()[0]
    assert app.name == "Notes Pro" and app.size >= 3 * MB   # the app plus its data


def test_explore_ticks_respect_the_safety_floor(monkeypatch):
    monkeypatch.setattr(explore, "APP_DIRS", ())
    tree = _tree()
    home = explore.find(tree, HOME)
    assert explore.can_tick(home)[0] is False
    assert explore.can_tick(home.children["Library"])[0] is False
    nm = explore.find(tree, os.path.join(HOME, "Projects/shop/node_modules"))
    ok, _ = explore.can_tick(nm)
    assert ok
    item = explore.to_item(nm)
    assert item.tier == "review" and item.kind == "dir" and item.size == nm.size


def test_explore_hides_ignored_rows():
    tree = _tree()
    ignore.add("~/Projects/ml")
    projects = explore.find(tree, os.path.join(HOME, "Projects"))
    assert "ml" not in [r.name for r in projects.rows()]


def test_explore_needs_a_terminal(capsys):
    assert cli.main(["explore"]) == 2
    assert "needs a terminal" in capsys.readouterr().out


# ---- package dedupe ----

def _two_envs(data):
    for proj in ("a", "b"):
        _make(os.path.join(HOME, f"Projects/{proj}/pyproject.toml"), b"")
        _make(os.path.join(HOME, f"Projects/{proj}/.venv/pyvenv.cfg"), b"home = /x")
        _make(os.path.join(HOME, f"Projects/{proj}/.venv/lib/python3.11/site-packages/torch/"
                                 f"lib.dylib"), data)
    _make(os.path.join(HOME, "Projects/b/.venv/lib/python3.11/site-packages/torch/other.so"),
          os.urandom(len(data)))
    return [os.path.join(HOME, f"Projects/{p}/.venv/lib/python3.11/site-packages/torch/lib.dylib")
            for p in ("a", "b")]


def test_package_plan_finds_identical_files_only():
    _two_envs(os.urandom(200_000))
    envs = packages.environments([os.path.join(HOME, "Projects")])
    assert len(envs) == 2
    groups = packages.plan(packages.package_files(envs))
    assert len(groups) == 1 and len(groups[0].copies) == 1
    assert packages.by_package(groups)[0][0] == "torch"


@pytest.mark.skipif(sys.platform != "darwin", reason="APFS clones are macOS only")
def test_dedupe_packages_clones_and_a_second_run_finds_nothing(monkeypatch, capsys):
    data = os.urandom(300_000)
    a, b = _two_envs(data)
    monkeypatch.setattr("builtins.input", lambda *x: "yes")
    assert cli.main(["dedupe", "--packages", "--root", os.path.join(HOME, "Projects")]) == 0
    assert "Cloned 1 file" in capsys.readouterr().out
    for p in (a, b):
        with open(p, "rb") as f:
            assert f.read() == data
    info_a, info_b = xattrs.clone_info(a), xattrs.clone_info(b)
    if info_a and info_b:
        assert info_a[1] == info_b[1]           # now share their bytes
        assert cli.main(["dedupe", "--packages", "--root",
                         os.path.join(HOME, "Projects"), "--dry-run"]) == 0
        assert "No package files stored more than once" in capsys.readouterr().out
