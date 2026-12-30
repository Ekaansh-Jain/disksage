"""epura compress: same files, less space, and never a changed byte."""

import os
import shutil
import stat
import subprocess
import sys
import time

import pytest

from epura import cli, compress

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("ditto"),
                                reason="APFS compression is macOS only")

OLD = time.time() - 30 * 86400
TEXT = b"def handler(event, context):\n    return {'status': 200, 'body': event}\n" * 2000


def _file(path, data=TEXT, when=OLD):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    os.utime(path, (when, when))
    return str(path)


def _is_compressed(path):
    return bool(os.lstat(path).st_flags & compress.COMPRESSED)


@pytest.fixture(autouse=True)
def _ctime_is_old(monkeypatch):
    # ctime can't be set back, so a file made by the test would always count
    # as just changed. Tests that check the "recent" rule set it themselves.
    monkeypatch.setattr(compress, "RECENT_SECONDS", 0)


def test_compress_keeps_every_byte_and_date_and_undo_stores_it_plain(tmp_path):
    lib = tmp_path / "toolchain" / "lib"
    a = _file(lib / "module.py")
    b = _file(lib / "deep" / "tool")
    os.chmod(b, 0o751)
    for p in (a, b):    # created a day before it was last changed, as files are
        os.utime(p, (OLD + 86400, OLD + 86400))
    subprocess.run(["xattr", "-w", "com.example.tag", "kept", a], check=True)
    before = {p: os.lstat(p) for p in (a, b)}

    r = compress.compress(str(tmp_path / "toolchain"))
    assert r.files == 2 and r.saved > 0 and not r.errors
    for p, st in before.items():
        now = os.lstat(p)
        assert _is_compressed(p)
        assert open(p, "rb").read() == TEXT
        assert st.st_birthtime < st.st_mtime
        assert (now.st_mtime, now.st_mode, now.st_birthtime, now.st_gid) \
            == (st.st_mtime, st.st_mode, st.st_birthtime, st.st_gid)
    assert subprocess.run(["xattr", "-p", "com.example.tag", a], capture_output=True,
                          text=True).stdout.strip() == "kept"
    assert not [n for n in os.listdir(lib) if n.startswith(compress.TMP_PREFIX)]

    back = compress.compress(str(tmp_path / "toolchain"), undo=True)
    assert back.files == 2
    for p, st in before.items():
        assert not _is_compressed(p) and open(p, "rb").read() == TEXT
        assert os.lstat(p).st_mtime == st.st_mtime


def test_files_that_are_written_to_or_not_worth_it_are_left_alone(tmp_path, monkeypatch):
    d = tmp_path / "app"
    db = _file(d / "state.sqlite")
    log = _file(d / "run.log")
    small = _file(d / "tiny.py", b"x = 1\n")
    linked = _file(d / "linked.dat")
    os.link(linked, d / "other-name.dat")
    packed = _file(d / "weights.safetensors")
    monkeypatch.setattr(compress, "RECENT_SECONDS", 24 * 3600)
    fresh = _file(d / "just-written.py", when=time.time())
    compress.compress(str(d))
    for p in (db, log, small, linked, packed, fresh):
        assert not _is_compressed(p), p


def test_a_file_changed_while_it_runs_is_left_as_it_is(tmp_path, monkeypatch):
    p = _file(tmp_path / "lib" / "busy.py")
    real = subprocess.run

    def ditto_then_someone_writes(cmd, *a, **kw):
        out = real(cmd, *a, **kw)
        if cmd[0] == "ditto":
            with open(p, "ab") as f:
                f.write(b"# new line\n")
        return out

    monkeypatch.setattr(compress.subprocess, "run", ditto_then_someone_writes)
    r = compress.compress(str(tmp_path / "lib"))
    assert r.files == 0 and r.left == 1
    assert open(p, "rb").read() == TEXT + b"# new line\n"
    assert not _is_compressed(p)


def test_a_copy_that_differs_is_never_used(tmp_path, monkeypatch):
    p = _file(tmp_path / "lib" / "x.py")
    monkeypatch.setattr(compress, "_same", lambda a, b: False)
    r = compress.compress(str(tmp_path / "lib"))
    assert r.files == 0 and not _is_compressed(p)


def test_a_work_folder_left_by_a_stopped_run_is_cleared(tmp_path):
    lib = tmp_path / "lib"
    _file(lib / "x.py")
    stale = lib / (compress.TMP_PREFIX + "abc")
    _file(stale / "x.py")
    os.utime(stale, (OLD, OLD))
    compress.compress(str(lib))
    assert not stale.exists()


@pytest.mark.parametrize("path, word", [
    ("/System/Library", "macOS"), ("/usr/lib", "macOS"), ("/Library/Frameworks", "macOS"),
    ("~", "too broad"), ("/", "too broad"),
])
def test_refuses_system_folders_and_whole_disks(path, word):
    assert word in compress.refuse(os.path.expanduser(path))


def test_refuses_folders_synced_to_the_cloud(tmp_path, monkeypatch):
    monkeypatch.setattr(compress, "in_synced_folder", lambda p: True)
    assert "synced" in compress.refuse(str(tmp_path))


def test_open_apps_and_apps_that_arent_yours_are_left_out(tmp_path):
    apps = tmp_path / "Applications"
    for n in ("Open.app", "Closed.app"):
        _file(apps / n / "Contents" / "MacOS" / "bin")
    place = compress.Place(str(apps), "Apps")
    skips = compress.app_skips(place, {str(apps / "Open.app")})
    assert skips == {str(apps / "Open.app")} and place.skipped == ["Open (open now)"]
    compress.compress(str(apps), skips)
    assert _is_compressed(apps / "Closed.app" / "Contents" / "MacOS" / "bin")
    assert not _is_compressed(apps / "Open.app" / "Contents" / "MacOS" / "bin")


def test_the_estimate_is_close_to_what_compressing_saves(tmp_path):
    for i in range(40):
        _file(tmp_path / "t" / f"m{i}.py", TEXT[: 20000 + i * 1500])
    for i in range(10):
        _file(tmp_path / "t" / f"r{i}.bin", os.urandom(60000))
    est = compress.measure(compress.Place(str(tmp_path / "t"), "t")).saving
    real = compress.compress(str(tmp_path / "t")).saved
    assert real > 0 and abs(est - real) <= real * 0.25


def test_dry_run_changes_nothing(tmp_path, capsys):
    p = _file(tmp_path / "tools" / "lib.py", TEXT * 400)
    assert cli.main(["compress", str(tmp_path / "tools"), "--dry-run"]) == 0
    assert "opens as before" in " ".join(capsys.readouterr().out.split())
    assert not _is_compressed(p)


def test_compress_command_records_history(tmp_path, capsys):
    p = _file(tmp_path / "tools" / "lib.py", TEXT * 400)
    assert cli.main(["compress", str(tmp_path / "tools"), "--yes"]) == 0
    assert _is_compressed(p)
    cli.main(["history"])
    assert "compressed" in capsys.readouterr().out
    assert stat.S_ISREG(os.lstat(p).st_mode)
