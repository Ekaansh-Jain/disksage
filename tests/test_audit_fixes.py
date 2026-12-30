"""Safety checks that must fail closed, iCloud placeholders, project roots,
pinned language versions, --json everywhere, and shell completion."""

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from epura import cli, completion, history, icloud, need, projects, roots, safety, scan

HOME = os.path.expanduser("~")
MB = 1024 * 1024


def write(path, data="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(data)
    return path


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com",
                    *args], check=True, capture_output=True)


@pytest.fixture
def repo():
    """~/Projects/audit: a repo that commits its build/ folder."""
    path = os.path.join(HOME, "Projects/audit")
    write(os.path.join(path, "package.json"), "{}")
    write(os.path.join(path, "build/main.c"))
    git(path, "init", "-q")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "x")
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def broken_git(tmp_path, monkeypatch):
    write(str(tmp_path / "git"), "#!/bin/sh\necho 'fatal: index file corrupt' >&2\nexit 128\n")
    os.chmod(tmp_path / "git", 0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")


# ---- git failing must never read as "nothing to lose" ----

def test_a_git_that_fails_is_not_a_clean_bill(repo, broken_git):
    assert safety.tracked_file_count(os.path.join(repo, "build")) == safety.CANT_TELL
    assert "could not verify" in safety.git_risk(repo)
    state = projects.git_state(repo)
    assert state.error and not state.safe


def test_a_folder_git_couldnt_check_is_never_ticked_or_planned(repo, broken_git):
    old = time.time() - 400 * 86400
    for name in os.listdir(repo):
        os.utime(os.path.join(repo, name), (old, old))
    it = scan.Item(path=os.path.join(repo, "build"), size=50 * MB, tier="review",
                   source="knowledge")
    cli._flag_project_folders([it])
    assert it.tracked == safety.CANT_TELL and "git couldn't" in it.why
    assert not cli._default_checked(it)
    assert not cli._deletes_directly(it)
    assert need.step_of(it, set(), cli.REBUILDABLE, cli._is_stale) is None


def test_no_repo_means_git_isnt_asked(broken_git):
    folder = os.path.join(HOME, "Projects/no-repo/build")
    os.makedirs(folder, exist_ok=True)
    assert safety.tracked_file_count(folder) == 0


@pytest.mark.parametrize("failing", ["rev-list", "stash"])
def test_a_failed_push_or_stash_check_blocks_archiving(repo, monkeypatch, failing):
    real = projects._git

    def fake(r, *args, **kw):
        return (128, "") if args[0] == failing else real(r, *args, **kw)
    monkeypatch.setattr(projects, "_git", fake)
    state = projects.git_state(repo)
    assert state.error and not state.safe


def test_a_repo_with_linked_worktrees_isnt_archivable(repo, tmp_path):
    assert projects.git_state(repo).worktrees == 0
    git(repo, "worktree", "add", "-q", str(tmp_path / "wt"))
    state = projects.git_state(repo)
    assert state.worktrees == 1 and not state.safe
    assert "1 linked worktree" in state.summary()


# ---- iCloud ----

@pytest.mark.skipif(sys.platform != "darwin", reason="a macOS switch")
def test_no_downloads_reaches_child_processes_and_is_put_back():
    get = icloud._policy()[0]
    before = get(3, 0)
    ask = "import ctypes; print(ctypes.CDLL(None).getiopolicy_np(3, 0))"
    with icloud.no_downloads():
        with icloud.no_downloads():
            pass
        assert get(3, 0) == 1      # still off: the outer block isn't done
        child = subprocess.run([sys.executable, "-c", ask], capture_output=True, text=True)
        assert child.stdout.strip() == "1"
    assert get(3, 0) == before


def test_a_project_partly_in_icloud_says_so(repo, monkeypatch):
    def fake(args, **kw):
        failed = "status" in args
        return subprocess.CompletedProcess(args, 128 if failed else 0, "",
                                           f"fatal: {icloud.NOT_DOWNLOADED}" if failed else "")
    monkeypatch.setattr(projects.subprocess, "run", fake)
    state = projects.git_state(repo)
    assert "iCloud" in state.summary() and not state.safe


def test_a_repo_whose_own_files_are_in_icloud_says_so(repo, monkeypatch):
    # Without .git/HEAD git just says "not a git repository".
    head = os.path.join(repo, ".git/HEAD")
    inode = os.lstat(head).st_ino
    monkeypatch.setattr(projects, "is_dataless", lambda st: st.st_ino == inode)
    monkeypatch.setattr(projects, "_git", lambda *a, **k: (128, ""))
    assert "iCloud" in projects.git_state(repo).error


# ---- project roots ----

def test_each_project_is_listed_once_whatever_the_case(repo):
    # ~/Projects and ~/projects are one folder on a case-insensitive disk.
    found = projects.find_projects([os.path.join(HOME, "Projects"),
                                    os.path.join(HOME, "projects")])
    assert [os.path.basename(p) for p in found].count("audit") == 1
    assert [os.path.basename(p) for p in projects.find_projects()].count("audit") == 1
    names = [os.path.basename(r) for r in scan.project_roots()]
    assert "Projects" in names and "projects" not in names


def test_adding_and_removing_a_root(capsys):
    mine = os.path.join(HOME, "clients")
    write(os.path.join(mine, "acme/package.json"), "{}")
    try:
        assert mine not in scan.project_roots()
        assert cli.main(["roots", "--add", "~/clients"]) == 0
        assert mine in scan.project_roots()
        assert os.path.join(mine, "acme") in projects.find_projects()
        assert cli.main(["roots"]) == 0
        assert "~/clients  · added by you" in capsys.readouterr().out
        assert cli.main(["roots", "--remove", "~/clients"]) == 0
        assert mine not in scan.project_roots()
        assert cli.main(["roots", "--remove", "~/clients"]) == 1
    finally:
        shutil.rmtree(mine)


@pytest.mark.parametrize("path", ["~", "/usr", "~/Library/Caches", "~/not-there"])
def test_roots_that_make_no_sense_are_refused(path):
    os.makedirs(os.path.join(HOME, "Library/Caches"), exist_ok=True)
    assert cli.main(["roots", "--add", path]) == 2
    assert roots.extra() == []


def test_a_root_inside_another_root_lists_nothing_twice(repo):
    env = os.path.join(repo, "node_modules")
    os.makedirs(env)
    walk = scan.walk_projects([os.path.join(HOME, "Projects"), repo])
    assert walk.cruft.count(env) == 1


# ---- pinned language versions ----

@pytest.fixture
def versions():
    made = [os.path.join(HOME, p) for p in (
        ".nvm/versions/node/v18.1.0", ".nvm/versions/node/v18.20.4",
        ".nvm/versions/node/v20.9.0", ".pyenv/versions/3.10.13", ".pyenv/versions/3.1.0",
        ".rustup/toolchains/1.80-aarch64-apple-darwin")]
    for p in made:
        os.makedirs(p, exist_ok=True)
    write(os.path.join(HOME, ".nvm/alias/lts/*"), "lts/iron")
    write(os.path.join(HOME, ".nvm/alias/lts/iron"), "v20.9.0")
    yield
    for top in (".nvm", ".pyenv", ".rustup"):
        shutil.rmtree(os.path.join(HOME, top))


@pytest.mark.parametrize("name,text,expected", [
    (".nvmrc", "18\n", ["v18.20.4"]),                       # nvm picks the newest 18
    (".nvmrc", "v18.1.0", ["v18.1.0"]),
    (".nvmrc", "lts/*", ["v20.9.0"]),
    (".nvmrc", "node", ["v20.9.0"]),
    (".nvmrc", "16", []),
    (".python-version", "3.10\n", ["3.10.13"]),             # and 3.1 isn't 3.10
    (".python-version", "3.1", ["3.1.0"]),
    (".tool-versions", "# mine\nnodejs 18.1.0\npython 3.10.13\nruby 3\n",
     ["3.10.13", "v18.1.0"]),
    ("rust-toolchain.toml", '[toolchain]\nchannel = "1.80"\n', ["1.80-aarch64-apple-darwin"]),
    ("rust-toolchain", "1.80", ["1.80-aarch64-apple-darwin"]),
    (".nvmrc", "", []),
])
def test_what_a_pin_file_asks_for(versions, tmp_path, name, text, expected):
    pins = scan.pinned_versions([write(str(tmp_path / name), text)])
    assert sorted(os.path.basename(p) for p in pins) == expected
    assert set(pins.values()) <= {str(tmp_path)}


def test_a_pinned_version_names_its_project_and_stays_out_of_need(versions):
    project = os.path.join(HOME, "Projects/pinned")
    write(os.path.join(project, ".python-version"), "3.10.13")
    try:
        walk = scan.walk_projects(scan.project_roots())
        it = scan.Item(path=os.path.join(HOME, ".pyenv/versions/3.10.13"), size=300 * MB,
                       tier="review", source="knowledge", label="Old Python version (pyenv)")
        assert need.step_of(it, set(), cli.REBUILDABLE, cli._is_stale) == "tooling"
        cli._flag_pinned([it], scan.pinned_versions(walk.pins))
        assert "~/Projects/pinned asks for this version" in it.why
        assert need.step_of(it, set(), cli.REBUILDABLE, cli._is_stale) is None
        cli._rederive([it])        # a remembered scan still knows
        assert it.pinned == project and "asks for this version" in it.why
    finally:
        shutil.rmtree(project)


# ---- more kinds of build output ----

@pytest.mark.parametrize("folder,marker", [
    ("Pods", "Podfile"), (".build", "Package.swift"), (".tox", "tox.ini"),
    (".svelte-kit", "package.json"), (".dart_tool", "pubspec.yaml")])
def test_new_build_folders_need_their_project_beside_them(folder, marker):
    project = os.path.join(HOME, "Projects/kinds")
    path = os.path.join(project, folder)
    os.makedirs(path)
    try:
        assert path in scan.walk_projects([project]).cruft
        assert not scan.is_project_output(path)
        write(os.path.join(project, marker), "")
        assert scan.is_project_output(path)
        assert path in projects._rebuildable_in(project)
    finally:
        shutil.rmtree(project)


@pytest.mark.parametrize("path,tier", [
    (".cache/pre-commit", "safe"), ("Library/Caches/pnpm", "safe"),
    (".yarn/berry/cache", "safe"), (".cache/node/corepack", "safe"),
    (".cache/go-build", "safe"), ("Library/Caches/golangci-lint", "safe"),
    (".composer/cache", "safe"), (".ivy2/cache", "safe"),
    (".terraform.d/plugin-cache", "safe"), (".minikube/cache", "safe"),
    ("Library/pnpm/store", "review"), (".pnpm-store", "review"),
    (".nuget/packages", "review"), (".vagrant.d/boxes", "review"),
    (".cache/puppeteer", "review"), (".cache/whisper", "review"),
    *((f"code/app/{d}", "review") for d in (
        ".svelte-kit", ".angular", ".parcel-cache", ".dart_tool", ".tox", ".nox",
        ".build", "Pods", ".terraform"))])
def test_new_rules(path, tier):
    from epura import knowledge
    hit = knowledge.look_up(os.path.join(HOME, path))
    assert hit and hit.tier == tier and hit.label != "App cache"


@pytest.mark.parametrize("path", [
    ".ivy2/local", ".minikube/machines", ".composer/auth.json", ".terraform.d/credentials.tfrc.json"])
def test_what_sits_beside_those_caches_isnt_one(path):
    from epura import knowledge
    hit = knowledge.look_up(os.path.join(HOME, path))
    assert hit is None or hit.tier != "safe"


# ---- the command line ----

def test_a_typo_gets_a_suggestion(capsys):
    assert cli.main(["scna"]) == 2
    assert "Did you mean `epura scan`?" in capsys.readouterr().err


@pytest.mark.parametrize("cmd", ["scan", "clean", "projects", "downloads"])
def test_a_root_that_isnt_there_is_an_error(cmd, capsys):
    assert cli.main([cmd, "--root", "/no/such/folder"]) == 2
    assert "no such folder" in capsys.readouterr().err


def test_a_relative_root_is_remembered_for_clean(repo, monkeypatch, capsys):
    write(os.path.join(repo, "node_modules/big"), "x" * (2 * MB))
    monkeypatch.chdir(repo)
    assert cli.main(["scan", "--root", ".", "--min-size", "1", "--no-ai"]) == 0
    capsys.readouterr()
    monkeypatch.setattr("builtins.input", lambda *_: "n")
    cli.main(["clean", "--root", ".", "--min-size", "1", "--no-ai", "--dry-run"])
    out = capsys.readouterr().out
    assert "Using the scan from" in out and "Scanned" not in out


@pytest.mark.parametrize("folder,hinted", [(".ollama/models", False), ("Projects/x/dist", True)])
def test_dedupe_isnt_suggested_for_models_just_removed(folder, hinted, monkeypatch, capsys):
    from epura import models
    path = os.path.join(HOME, folder)
    write(os.path.join(path, "blob"))
    it = scan.Item(path=path, size=5, tier="review", source="knowledge", label="x")
    found = cli.ScanResult(items=[it], dupes=models.DuplicateEstimate(1, 600 * MB, True))
    monkeypatch.setattr(cli, "trash", lambda p: shutil.rmtree(p) or "")
    monkeypatch.setattr("builtins.input", lambda p="": "yes" if "Type 'yes'" in p else "n")
    cli._confirm_and_clean([it], cli.argparse.Namespace(), None, found)
    out = capsys.readouterr().out
    assert "trashed:" in out and ("epura dedupe" in out) == hinted


@pytest.mark.parametrize("bad", ["1..5GB", ".", "abc", "-5", ""])
def test_need_says_a_bad_size_in_plain_words(bad):
    with pytest.raises(ValueError, match="not a size"):
        need.parse_size(bad)


def test_need_json_plans_and_changes_nothing(capsys):
    cache = os.path.join(HOME, "Library/Caches/pip")
    write(os.path.join(cache, "wheel"), "x" * (30 * MB))
    try:
        assert cli.main(["need", "900TB", "--json", "--no-ai"]) == 1     # falls short
        plan = json.loads(capsys.readouterr().out)
        assert not plan["reaches_target"]
        assert cache in [i["path"] for s in plan["steps"] for i in s["items"]]
        assert os.path.exists(cache)
        assert cli.main(["need", "1KB", "--json", "--no-ai"]) == 0
        assert json.loads(capsys.readouterr().out)["steps"] == []
    finally:
        shutil.rmtree(cache)


def test_history_shows_ids_that_undo_takes(capsys):
    trashed = write(os.path.join(HOME, ".Trash/audit-old"))
    run = history.Run("clean")
    run.record("trashed", os.path.join(HOME, "audit-old"), 5, "old", trash_path=trashed)
    try:
        cli.main(["history"])
        assert f"epura undo --run {run.id}" in capsys.readouterr().out
        cli.main(["history", "--json"])
        first = json.loads(capsys.readouterr().out)[0]
        assert first["run"] == run.id and first["items"][0]["can_put_back"]
        assert cli.main(["undo", "--run", run.id, "--dry-run"]) == 0
        assert "nothing was put back" in capsys.readouterr().out
        assert os.path.exists(trashed)
        assert cli.main(["undo", "--run", "nope"]) == 2
    finally:
        os.remove(trashed)


def test_two_runs_in_one_second_are_told_apart():
    assert history.Run("clean").id != history.Run("clean").id


def test_docker_and_xcode_json_without_the_tool(monkeypatch, capsys):
    from epura import devtools
    monkeypatch.setattr(devtools, "docker_items", lambda: None)
    monkeypatch.setattr(devtools, "DEV", "/no/such/folder")
    for cmd in ("docker", "xcode"):
        assert cli.main([cmd, "--json"]) == 0
        assert json.loads(capsys.readouterr().out) is None


@pytest.mark.skipif(sys.platform != "darwin", reason="APFS compression")
@pytest.mark.parametrize("new", [False, True])
def test_compress_a_small_folder_you_name(capsys, monkeypatch, new):
    from epura import compress
    if not new:     # ctime can't be set back: move the "last day" limit instead
        monkeypatch.setattr(compress, "RECENT_SECONDS", -60)
    folder = os.path.join(HOME, "small-text")
    old = time.time() - 30 * 86400
    for i in range(40):
        path = write(os.path.join(folder, f"{i}.txt"), "the same words again\n" * 10_000)
        os.utime(path, (old, old))
    try:
        assert cli.main(["compress", folder, "--dry-run"]) == 0
        out = capsys.readouterr().out
        if new:
            assert "changed in the last day" in out and "doesn't compress" not in out
        else:
            assert "can go safely" in out and "~/small-text" in out
    finally:
        shutil.rmtree(folder)


@pytest.mark.parametrize("shell", completion.SHELLS)
def test_completion_knows_every_command_and_parses(shell, capsys, tmp_path):
    assert cli.main(["completion", shell]) == 0
    text = capsys.readouterr().out
    for word in ("projects", "roots", "dry-run", "archive"):
        assert word in text
    assert "==SUPPRESS==" not in text and "--notify" not in text
    if shutil.which(shell):
        checked = subprocess.run([shell, "-n", write(str(tmp_path / "c"), text)],
                                 capture_output=True, text=True)
        assert checked.returncode == 0, checked.stderr


def test_a_cache_with_read_only_folders_can_be_deleted(tmp_path):
    """virtualenv and Go keep their caches read-only."""
    from epura import safety
    cache, outside = tmp_path / "cache", tmp_path / "outside"
    deep = cache / "wheel" / "pip"
    deep.mkdir(parents=True)
    outside.mkdir()
    (outside / "keep.txt").write_text("mine")
    (deep / "a.py").write_text("x")
    (deep / "link").symlink_to(outside)
    for folder in (deep, cache / "wheel", outside):
        folder.chmod(0o500)
    try:
        safety.remove_regenerable(str(cache))
        assert not cache.exists() and (outside / "keep.txt").read_text() == "mine"
        assert outside.stat().st_mode & 0o777 == 0o500      # behind a link: untouched
    finally:
        outside.chmod(0o700)


def test_problems_are_said_in_plain_words():
    import errno

    from epura import workspace
    long = "/Users/someone/Library/Caches/virtualenv/wheel/3.13/image/1/CopyPipInstall"
    said = workspace.plainly(PermissionError(errno.EACCES, "Permission denied", long))
    assert said == "macOS doesn’t let Epura change “CopyPipInstall” inside it"
    for code in (errno.ENOENT, errno.EBUSY, errno.ENOSPC, errno.EIO):
        said = workspace.plainly(OSError(code, os.strerror(code), long))
        assert said and "Errno" not in said and "/Users" not in said
    assert workspace.plainly(ValueError("Changed")) == "Changed"
