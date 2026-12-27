"""Exercise the same JSON plans the native window receives, in the test home."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from epura import (
    cli,
    compress,
    config,
    desktop,
    devtools,
    downloads,
    grew,
    history,
    ignore,
    llm,
    models,
    packages,
    projects,
    safety,
    scan,
    space,
    tools,
    watch,
    workspace,
)


def test_app_is_opt_in(monkeypatch):
    monkeypatch.setattr(desktop, "launch", lambda: 42)
    assert cli.main(["app"]) == 42
    monkeypatch.setattr(cli, "_is_interactive", lambda: True)
    monkeypatch.setattr(cli, "cmd_home", lambda args: 43)
    assert cli.main([]) == 43


@pytest.fixture
def home(monkeypatch, tmp_path):
    with tempfile.TemporaryDirectory(dir=Path.home()) as d:
        root = Path(d)
        monkeypatch.setattr(history, "HISTORY_FILE", str(tmp_path / "history"))
        monkeypatch.setattr(downloads, "SORT_LOG", str(tmp_path / "sort.json"))
        monkeypatch.setattr(ignore, "IGNORE_PATH", str(tmp_path / "ignore"))
        monkeypatch.setattr(projects, "HOME", str(tmp_path))
        monkeypatch.setattr(models, "CLONES_FILE", str(tmp_path / "clones"))
        monkeypatch.setattr(safety, "tracked_file_count", lambda p: 0)
        monkeypatch.setattr(safety, "in_synced_folder", lambda p: False)

        def fake_trash(p):
            return str(Path(p).rename(tmp_path / "Trash"))

        monkeypatch.setattr(safety, "trash", fake_trash)
        yield root


def preview(mode, **kwargs):
    report = workspace.dispatch(dict(mode=mode, **kwargs))
    return json.loads(json.dumps(report))["rows"]


def apply(mode, rows, **kwargs):
    return workspace.dispatch(
        dict(mode=mode, ids=[r["id"] for r in rows], confirm="yes", **kwargs)
    )["result"]


@pytest.fixture
def sample(monkeypatch, home):
    path = home / "cache"
    path.mkdir()
    (path / "data").write_text("sample")
    monkeypatch.setattr(
        cli,
        "_scan_local",
        lambda args, progress: (
            scan.ProjectWalk(),
            [scan.Item(str(path), 1024)] if path.exists() else [],
        ),
    )
    return path, preview("overview")


def test_review_and_undo(sample):
    path, rows = sample
    with pytest.raises(ValueError):
        workspace.dispatch(dict(mode="overview", ids=[rows[0]["id"]], confirm="y"))
    assert path.exists()
    assert "Completed 1" in apply("overview", rows)
    assert not path.exists()
    assert history.entries()[-1].action == "trashed"
    assert "Completed 1" in apply("history", preview("history"))
    assert (path / "data").read_text() == "sample"


@pytest.mark.parametrize("reason", ["tracked", "changed", "protected", "forged", "sync", "ignored"])
def test_skip_unsafe_selection(sample, monkeypatch, reason):
    path, rows = sample
    if reason == "tracked":
        monkeypatch.setattr(safety, "tracked_file_count", lambda p: 1)
        assert "Completed 0" in apply("overview", rows)
    else:
        if reason == "changed":
            (path / "new").touch()
        elif reason == "protected":
            monkeypatch.setattr(safety, "is_safe_to_trash", lambda p: (False, "protected"))
        elif reason == "forged":
            rows[0]["id"] = str(path / "data")
        elif reason == "sync":
            monkeypatch.setattr(safety, "in_synced_folder", lambda p: True)
        else:
            monkeypatch.setattr(ignore, "is_ignored", lambda p: True)
        with pytest.raises(ValueError):
            apply("overview", rows)
    assert (path / "data").exists()
    assert not history.entries()


def test_permanent_requires_separate_review(sample, monkeypatch):
    path, _ = sample
    item = scan.Item(str(path), 100, tier="safe", source="knowledge", label="cache")
    monkeypatch.setattr(desktop, "findings", lambda options: ([item], 1))
    monkeypatch.setattr(cli, "_free_bytes", lambda: 0)
    monkeypatch.setattr(space, "trash_info", lambda: space.TrashInfo(0, 0))
    assert preview("need", value="1GB")[0]["action"] == "Move to Trash"
    with pytest.raises(ValueError):
        apply("clean", preview("overview"))
    rows = preview("clean")
    assert path.exists() and rows[0]["action"] == "Delete permanently"
    apply("clean", rows)
    assert not path.exists()


@pytest.mark.parametrize("mode", ["docker", "xcode", "tools"])
def test_tool_actions_are_rebuilt(mode, home, monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "run", lambda tool: (calls.append(tool.command) is None, ""))
    item = scan.Item(
        "mock", 50, kind="command", label="Simulator", command=("xcrun", "simctl", "delete", "abc")
    )
    docker = devtools.docker_items('{"Volumes":[{"Name":"db","Links":"0","Size":"2GB"}]}')
    monkeypatch.setattr(devtools, "docker_items", lambda: docker)
    monkeypatch.setattr(devtools, "xcode_items", lambda: [item])
    monkeypatch.setattr(tools, "available", lambda: [tools.DOCKER_PRUNE])
    rows = preview(mode)
    assert not calls
    assert "Completed 1" in apply(mode, rows)
    assert calls == [
        {
            "tools": tools.DOCKER_PRUNE.command,
            "docker": ("docker", "volume", "rm", "db"),
            "xcode": item.command,
        }[mode]
    ]
    if mode == "docker":
        docker.clear()
        with pytest.raises(ValueError):
            apply(mode, rows)
        assert len(calls) == 1


def test_downloads_sort_and_undo(home, monkeypatch):
    file = home / "paper.pdf"
    file.write_bytes(b"example")
    os.utime(file, (1, 1))
    monkeypatch.setattr(downloads, "installed_apps", lambda: {})
    settings = dict(root=str(home))
    assert preview("downloads", **settings)[0]["name"] == "paper.pdf"
    apply("sort", preview("sort", **settings), **settings)
    assert (home / "PDFs/paper.pdf").is_file()
    apply("unsort", preview("unsort"))
    assert file.read_bytes() == b"example"


def test_downloads_guard_last_copy(home, monkeypatch):
    files = []
    for name in ("first", "second"):
        file = home / name
        file.write_text("same")
        files.append(downloads.DownloadFile(str(file), 4, 4096, 1))
    files[1].original, files[1].group = files[0].path, downloads.COPY
    monkeypatch.setattr(downloads, "scan", lambda root: (files, 0))
    with pytest.raises(ValueError, match="every copy"):
        apply("downloads", preview("downloads"))


def test_project_archive_remote_check_and_restore(home, monkeypatch):
    folder = home / "project"
    (folder / "node_modules").mkdir(parents=True)
    project = projects.Project(
        str(folder),
        4096,
        [(str(folder / "node_modules"), 4096)],
        1,
        projects.GitState(remote="sample", head="version"),
    )
    monkeypatch.setattr(projects, "find_projects", lambda roots=None: [project.path])
    monkeypatch.setattr(projects, "survey", lambda *a: projects.Survey([project.path]))
    monkeypatch.setattr(projects, "measure", lambda paths: [project])
    assert preview("projects")[0]["size"] == 4096
    assert preview("slim")[0]["path"].endswith("node_modules")
    rows = preview("archive")
    monkeypatch.setattr(projects, "remote_has", lambda *args: (False, "missing"))
    assert "missing" in apply("archive", rows)
    assert folder.exists()
    monkeypatch.setattr(projects, "remote_has", lambda *args: (True, ""))
    apply("archive", rows)
    assert not folder.exists()
    apply("restore", preview("restore"))
    assert folder.exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="APFS")
@pytest.mark.parametrize("mode", ["dedupe", "packages"])
def test_native_clone_from_app(home, monkeypatch, mode):
    a, b = home / "one", home / "two"
    data = os.urandom(65536)
    for file in (a, b):
        file.write_bytes(data)
    if mode == "dedupe":
        files = [
            models.ModelFile(store, str(file), len(data), None, on_disk=len(data))
            for store, file in zip(["ollama", "lmstudio"], [a, b], strict=True)
        ]
        monkeypatch.setattr(models, "all_model_files", lambda minimum: files)
        assert len(preview("models")) == 2
    else:
        files = [
            packages.PackageFile(str(p), len(data), len(data), n, str(home))
            for n, p in enumerate([a, b])
        ]
        monkeypatch.setattr(packages, "environments", lambda roots: [])
        monkeypatch.setattr(packages, "package_files", lambda envs: files)
        monkeypatch.setattr(packages, "plan", lambda items: [packages.Group(files[0], files[1:])])
    rows = preview(mode)
    assert len(rows) == 1
    assert "Completed 1" in apply(mode, rows)
    assert a.read_bytes() == b.read_bytes() == data
    assert history.entries()[-1].action == "cloned"
    if mode == "dedupe":
        assert not preview(mode)


@pytest.mark.skipif(sys.platform != "darwin", reason="APFS")
def test_native_compression_round_trip(home, monkeypatch):
    monkeypatch.setattr(compress, "RECENT_SECONDS", 0)
    monkeypatch.setattr(compress, "running_apps", set)
    file = home / "module.py"
    data = b"hello world\n" * 50000
    file.write_bytes(data)
    os.utime(file, (time.time() - 864000, time.time() - 864000))
    for mode in ("compress", "expand"):
        rows = preview(mode, root=str(home))
        assert "Completed 1" in apply(mode, rows, root=str(home))
        assert file.read_bytes() == data
        assert bool(file.stat().st_flags & compress.COMPRESSED) == (mode == "compress")


def test_reports(home, monkeypatch):
    snap = grew.Snapshot(10000, 50, 100, {str(home): 500000000})
    monkeypatch.setattr(grew, "take", lambda: snap)
    monkeypatch.setattr(grew, "save", lambda snapshot: None)
    monkeypatch.setattr(grew, "load_all", lambda: [grew.Snapshot(1, 100, 50)])
    assert preview("grew")[0]["group"] == "Grew"
    monkeypatch.setattr(
        space,
        "report",
        lambda places=None: space.Report(space.Capacity(100, 50), None, space.TrashInfo(0, 0), None, [], False),
    )
    assert preview("why")[0]["name"] == "Trash"
    monkeypatch.setattr(watch, "save", lambda now: None)
    assert workspace.dispatch(dict(mode="watch"))["summary"]


def test_settings(home, monkeypatch):
    rules = dict(value=str(home))
    apply("ignore", preview("ignore", **rules), **rules)
    assert ignore.is_ignored(str(home))
    apply("ignore", preview("ignore"))
    assert not ignore.is_ignored(str(home))
    saves = []
    monkeypatch.setattr(llm, "describe", lambda: "Off")
    monkeypatch.setattr(llm, "detect_local_servers", lambda: [])
    monkeypatch.setattr(config, "save", saves.append)
    assert preview("doctor") == []
    settings = dict(value="groq", secret="test-value")
    rows = preview("setup", **settings)
    assert "test-value" not in json.dumps(rows)
    apply("setup", rows, **settings)
    assert saves == [{"EPURA_PROVIDER": "groq", "GROQ_API_KEY": "test-value"}]
    monkeypatch.setattr(watch, "status", lambda: watch.Status(False))
    monkeypatch.setattr(watch, "install", lambda every: (saves.append(every) is None, ""))
    apply("reminders", preview("reminders", value="week"), value="week")
    assert saves[-1] == "week"
    monkeypatch.setattr(space, "trash_info", lambda: space.TrashInfo(2, 1000))
    monkeypatch.setattr(safety, "empty_trash", lambda: (saves.append("empty") is None, ""))
    rows = preview("trash")
    assert saves[-1] == "week"
    apply("trash", rows)
    assert saves[-1] == "empty"


def test_installed_engine_opens_its_own_app_and_runs_reminders(monkeypatch, tmp_path):
    import plistlib

    app = tmp_path.resolve() / "Other Applications/Epura.app"
    engine = app / "Contents/Helpers/EpuraEngine.app/Contents/MacOS/epura"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(engine))
    assert desktop.installed_app() == app
    agent = plistlib.loads(watch.agent_plist())
    assert agent["ProgramArguments"] == [str(engine), "watch", "--notify"]
    assert "PYTHONPATH" not in agent.get("EnvironmentVariables", {})


def test_clean_mac_skips_developer_tool_stubs(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(tools.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(tools.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    for name in ("git", "xcrun"):
        assert not tools.developer_tool.__wrapped__(name)


def test_a_repo_without_a_usable_git_is_never_nothing_tracked(monkeypatch, tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "build").mkdir()
    monkeypatch.setattr(safety.tools, "developer_tool", lambda name: False)
    assert safety.tracked_file_count(str(tmp_path / "build")) == safety.CANT_TELL
    assert safety.git_risk(str(tmp_path))


def test_the_shared_scan_names_the_project_that_pins_a_version(monkeypatch, tmp_path):
    node = scan.Item(path=str(tmp_path / "v18.0.0"), size=50 * cli.MB)
    walk = scan.ProjectWalk()
    monkeypatch.setattr(cli, "walk_projects", lambda *a, **k: walk)
    monkeypatch.setattr(cli, "scan_dirs", lambda **k: [node])
    monkeypatch.setattr(cli, "pinned_versions", lambda pins: {node.path: str(tmp_path / "app")})
    items, _ = desktop.findings({"root": str(tmp_path)})
    assert items[0].pinned == str(tmp_path / "app")
    assert "asks for this version" in items[0].why


def safe_cache(home, name, kb=8):
    path = home / name
    path.mkdir()
    (path / "data").write_bytes(b"x" * kb * 1024)
    return scan.Item(str(path), kb * 1024, tier="safe", source="knowledge", label=name)


@pytest.fixture
def caches(home, monkeypatch):
    items = [safe_cache(home, name) for name in ("one", "two")]
    asked = []

    def findings(options, progress=None, only=None, trouble=None):
        asked.append(only)
        return [i for i in items if os.path.exists(i.path)], 2

    monkeypatch.setattr(desktop, "findings", findings)
    return items, asked


def test_cleanup_rechecks_only_what_was_picked_and_keeps_going(caches):
    items, asked = caches
    rows = preview("cleanup")
    assert [r["group"] for r in rows] == ["Caches", "Caches"] and all(r["safe"] for r in rows)
    Path(items[1].path, "new").touch()  # changed after the review
    result = workspace.dispatch(
        dict(
            mode="cleanup",
            ids=[r["id"] for r in rows],
            paths=[r["path"] for r in rows],
            confirm="yes",
        )
    )
    assert asked == [None, {i.path for i in items}]
    assert result["done"] == [r["id"] for r in rows if r["path"] == items[0].path]
    assert "1 item moved or changed since you looked" in result["problems"][0]
    assert not os.path.exists(items[0].path) and os.path.exists(items[1].path)
    assert history.entries()[-1].action == "trashed"


def test_a_cache_that_only_grew_is_still_the_one_reviewed(caches):
    items, _ = caches
    row = preview("cleanup")[0]
    items[0].size += 5000
    assert row["id"] in [r["id"] for r in preview("cleanup")]


def test_deleting_right_away_is_its_own_reviewed_action(caches, monkeypatch):
    items, _ = caches
    row = next(r for r in preview("cleanup") if r["path"] == items[0].path)
    assert row["action"] == "Move to Trash" and row["direct"] not in ("", row["id"])
    monkeypatch.setattr(safety, "trash", lambda p: pytest.fail("asked to skip the Trash"))
    result = workspace.dispatch(dict(mode="cleanup", ids=[row["direct"]], confirm="yes"))
    assert result["done"] == [row["direct"]] and not os.path.exists(items[0].path)
    assert history.entries()[-1].action == "deleted"
    items[1].tier = "review"  # not a verified cache: there is no such shortcut
    assert preview("cleanup")[0]["direct"] == ""


def test_checking_a_few_folders_again_leaves_the_rest_unread(home, monkeypatch):
    big, inner, other = (home / n for n in ("big", "big/inner", "other"))
    for folder in (big, inner, other):
        folder.mkdir()
        (folder / "f").write_bytes(os.urandom(300_000))
    monkeypatch.setattr(scan, "collect_candidates", lambda *a, **k: [str(big), str(inner), str(other)])
    read = []
    size = scan.dir_size
    monkeypatch.setattr(
        scan, "dir_size", lambda p, **k: read.append(p) or size(p, **k)
    )
    items = scan.scan_dirs(min_size=10**9, only={str(big)})
    assert read == [str(big), str(inner)]
    # Smaller than the limit by now, and still listed: it's the one you picked.
    assert [i.path for i in items] == [str(big)]


def test_native_sizes_fall_back_to_python(home, monkeypatch, tmp_path):
    progress = scan.ScanProgress()
    monkeypatch.delenv("EPURA_SIZER", raising=False)
    assert desktop.native_sizes(["/a"], set(), progress) is None
    tool = tmp_path / "sizer"
    monkeypatch.setenv("EPURA_SIZER", str(tool))

    def answer(text, code=0):
        tool.write_text(f"#!/bin/sh\ncat >/dev/null\nprintf '%s\\n' {text}\nexit {code}\n")
        tool.chmod(0o755)
        return desktop.native_sizes(["/a", "/b"], {"/a"}, progress)

    good = """'{"files": 7, "bytes": 30}' '{"sizes": [10, 20]}'"""
    assert answer(good) == [10, 20] and progress.files == 7
    assert answer(good, code=1) is None
    assert answer("""'{"sizes": [10]}'""") is None  # one is missing
    assert answer("nonsense") is None


def test_hashes_are_reused_only_for_unchanged_files(home, monkeypatch):
    from epura import dedup

    files = []
    for name in ("a", "b"):
        (home / name).write_bytes(b"same" * 3000)
        files.append((str(home / name), 12000))
    reads = []
    real = dedup._hash
    monkeypatch.setattr(
        dedup, "_hash", lambda p, limit=None: reads.append((p, limit)) or real(p, limit)
    )
    cache = {}
    assert len(dedup.find_duplicates(files, cache)) == 1
    full = [p for p, limit in reads if limit is None]
    assert len(full) == 2
    reads.clear()
    assert len(dedup.find_duplicates(files, cache)) == 1
    assert not [p for p, limit in reads if limit is None]
    old = os.stat(files[1][0])
    data = bytearray(b"same" * 3000)
    data[-1] = 0  # same length, same first 4 KB
    Path(files[1][0]).write_bytes(data)
    os.utime(files[1][0], ns=(old.st_atime_ns, old.st_mtime_ns))
    assert dedup.find_duplicates(files, cache) == []


def test_projects_come_with_what_can_be_done_to_them(home, monkeypatch):
    folder = home / "project"
    (folder / "node_modules").mkdir(parents=True)
    project = projects.Project(
        str(folder), 9000, [(str(folder / "node_modules"), 4096)], 1,
        projects.GitState(remote="sample", head="version"),
    )
    monkeypatch.setattr(projects, "find_projects", lambda roots=None: [project.path, str(home / "x")])
    monkeypatch.setattr(projects, "survey", lambda *a: projects.Survey([project.path, str(home / "x")]))
    measured = []
    monkeypatch.setattr(
        projects, "measure", lambda paths, on_done=None: measured.append(paths) or [project]
    )
    rows = preview("manage")
    assert [r["group"] for r in rows] == ["Project", "Build files", "Archive"]
    assert rows[1]["tag"] == "node"
    assert rows[0]["part"] == 4096 and rows[1]["parent"] == project.path
    result = workspace.dispatch(
        dict(mode="manage", ids=[rows[1]["id"]], paths=[rows[1]["path"]], confirm="yes")
    )
    assert result["done"] == [rows[1]["id"]] and not (folder / "node_modules").exists()
    assert preview("history")[0]["name"] == "project / node_modules"
    assert measured[-1] == [project.path]


def test_each_model_is_listed_once_and_can_go_alone(home, monkeypatch):
    monkeypatch.setattr(cli, "MB", 1000)
    home = home.resolve()

    def put(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(90_000))
        return path

    def link(path, to):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(to)

    dirs = {k: home / k for k in ("ollama", "hub", "lmstudio")}
    monkeypatch.setattr(models, "model_dirs", lambda: {
        "ollama": str(dirs["ollama"]), "huggingface": str(dirs["hub"]),
        "lmstudio": str(dirs["lmstudio"]),
    })
    folder = dirs["lmstudio"] / "maker" / "Llama-8B"
    put(folder / "a.gguf")
    put(folder / "b.gguf")
    kept = put(dirs["lmstudio"] / "maker" / "Other" / "c.gguf")
    repo = dirs["hub"] / "models--org--tiny"
    put(repo / "blobs" / ("a" * 64))
    # Newer Hugging Face versions keep every model's files in hub/blobs. That
    # folder must never be offered as if it were one model.
    shared = put(dirs["hub"] / "blobs" / "bc" / ("b" * 64))
    link(dirs["hub"] / "models--org--linked" / "blobs" / ("b" * 64), shared)
    put(dirs["ollama"] / "blobs" / ("sha256-" + "c" * 64))

    rows = {r["name"]: r for r in preview("library")}
    assert set(rows) == {"Llama-8B", "Other", "tiny", "linked", "Not used by any model",
                         "All Hugging Face models", "All Ollama models"}
    # What can't go one by one can go together, as in Clean Up.
    assert rows["All Hugging Face models"]["path"] == str(dirs["hub"])
    assert rows["All Hugging Face models"]["action"] == "Move to Trash"
    assert rows["Llama-8B"]["path"] == str(folder) and rows["Llama-8B"]["detail"] == "2 files"
    assert rows["tiny"]["path"] == str(repo) and rows["tiny"]["action"]
    assert not rows["linked"]["action"] and "shares" in rows["linked"]["blocked"]
    assert not rows["Not used by any model"]["action"]
    assert "Completed 1" in apply("library", [rows["Llama-8B"]])
    assert not folder.exists() and kept.exists() and shared.exists()


def test_an_older_hf_without_prune_is_not_offered(monkeypatch, tmp_path):
    hf = tmp_path / "hf"
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    for code, offered in ((2, False), (0, True)):
        hf.write_text(f"#!/bin/sh\nexit {code}\n")
        hf.chmod(0o755)
        tools._has_hf_prune.cache_clear()
        assert ("hf" in [c.tool for c in tools.available()]) is offered
    tools._has_hf_prune.cache_clear()


def test_window_snapshots_do_not_push_out_older_ones(home, monkeypatch):
    saved = []
    monkeypatch.setattr(grew, "save", saved.append)
    monkeypatch.setattr(grew, "take", lambda: pytest.fail("the window already measured"))
    old = grew.Snapshot(time.time() - 60, 100, 50, {str(home): 0})
    monkeypatch.setattr(grew, "load_all", lambda: [old])
    snapshot = {"places": {str(home): 500_000_000}, "children": {}}
    assert preview("grew", snapshot=snapshot)[0]["group"] == "Grew"
    assert not saved
    old.when -= workspace.SNAPSHOT_EVERY
    preview("grew", snapshot=snapshot)
    assert len(saved) == 1 and saved[0].places == {str(home): 500_000_000}


def test_history_says_an_item_was_put_back_once(caches):
    items, _ = caches
    row = next(r for r in preview("cleanup") if r["path"] == items[0].path)
    apply("cleanup", [row])
    listed = preview("history")
    assert listed[0]["name"] == "one" and listed[0]["action"] == "Put back"
    apply("history", listed)
    steps = sorted(r["step"] for r in preview("history"))
    assert steps == ["restored", "undone"]


def test_the_pipe_carries_only_json(monkeypatch, capsys):
    import io

    def dispatch(request, emit):
        print("a stray message")
        emit({"progress": {"files": 1}})
        return {"rows": []}

    monkeypatch.setattr(workspace, "dispatch", dispatch)
    monkeypatch.setattr(desktop.migrate, "folders", lambda: None)
    monkeypatch.setattr(config, "load", lambda: None)
    out = sys.stdout
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"mode": "x", "stream": true}'))
    try:
        desktop.main()
    finally:
        sys.stdout = out
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines == [{"progress": {"files": 1}}, {"rows": []}]


@pytest.mark.skipif(sys.platform != "darwin", reason="Swift")
def test_native_scanner_agrees_with_python(tmp_path):
    """Same bytes as dir_size: nested folders left out, hard links counted once."""
    import shutil
    import subprocess

    if not shutil.which("xcrun"):
        pytest.skip("needs the Command Line Tools")
    main = tmp_path / "main.swift"
    main.write_text("try Measure.main()\n")
    tool = tmp_path / "sizer"
    subprocess.run(
        ["xcrun", "swiftc", str(desktop.SOURCE / "Scanner.swift"), str(main), "-o", str(tool)],
        check=True, capture_output=True,
    )
    with tempfile.TemporaryDirectory(dir=Path.home()) as d:
        a, b = Path(d, "a"), Path(d, "b")
        (a / "in/deep").mkdir(parents=True)
        b.mkdir()
        for n, path in enumerate((a / "1", a / "in/2", a / "in/deep/3", b / "4")):
            path.write_bytes(os.urandom(5000 * (n + 1)))
        os.link(a / "1", a / "link")
        os.symlink(a, b / "loop")
        (a / "é ü").write_bytes(b"x" * 9000)
        paths = [str(a), str(a / "in"), str(b), str(a / "1"), str(b / "loop"), str(b / "gone")]
        stop = set(paths[:3])
        seen = set()
        want = [scan.dir_size(p, stop=stop, seen=seen) for p in paths]
        os.environ["EPURA_SIZER"] = str(tool)
        try:
            got = desktop.native_sizes(paths, stop, scan.ScanProgress())
        finally:
            del os.environ["EPURA_SIZER"]
        assert got == want


@pytest.mark.parametrize(("listed", "chosen", "want"), [
    ("", "", "-"),
    ('1) ABC "Some Other Certificate"', "", "-"),
    ('1) ABC "Epura Local Signing" (CSSMERR_TP_NOT_TRUSTED)', "", "Epura Local Signing"),
    ('1) ABC "Epura Local Signing"', "Developer ID", "Developer ID"),
])
def test_a_local_certificate_signs_the_app_when_there_is_one(monkeypatch, listed, chosen, want):
    monkeypatch.setenv("EPURA_SIGN_IDENTITY", chosen)
    monkeypatch.setattr(
        desktop.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=listed, returncode=0)
    )
    assert desktop.signer() == want


def test_a_refused_certificate_still_leaves_a_signed_app(monkeypatch, tmp_path):
    used = []

    def run(command, **kwargs):
        used.append(command[3])
        if command[3] != "-":
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(desktop.subprocess, "run", run)
    desktop.sign(tmp_path / "Epura.app", "Epura Local Signing")
    assert used == ["Epura Local Signing", "-"]
