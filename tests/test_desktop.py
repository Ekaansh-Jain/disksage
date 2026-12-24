"""Exercise the same JSON plans the native window receives, in the test home."""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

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
    monkeypatch.setattr(projects, "find_projects", lambda roots: [project.path])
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
        lambda: space.Report(space.Capacity(100, 50), None, space.TrashInfo(0, 0), None, [], False),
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
