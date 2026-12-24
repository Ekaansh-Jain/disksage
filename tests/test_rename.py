"""disksage became epura: what people had set up keeps working."""

import os
import plistlib
import runpy
import sys

import pytest

from epura import cli, config, history, migrate, models, watch

SHIM = os.path.join(os.path.dirname(__file__), os.pardir, "compat", "disksage")


@pytest.fixture
def places(tmp_path, monkeypatch):
    conf, state = tmp_path / "config", tmp_path / "state"
    monkeypatch.setattr(migrate, "CONFIG_DIR", str(conf / "epura"))
    monkeypatch.setattr(migrate, "STATE_DIR", str(state / "epura"))
    for d in (conf, state):
        (d / "disksage").mkdir(parents=True)
    (conf / "disksage" / ".env").write_text("DISKSAGE_AI=off\n")
    (conf / "disksage" / ".env").chmod(0o600)
    (state / "disksage" / "history.jsonl").write_text("{}\n")
    return conf, state


def test_settings_and_history_move_once_and_the_old_paths_still_work(places):
    conf, state = places
    assert migrate.folders() == [str(conf / "epura"), str(state / "epura")]
    env = conf / "epura" / ".env"
    assert env.read_text() == "DISKSAGE_AI=off\n" and env.stat().st_mode & 0o777 == 0o600
    # An old disksage, or its reminder, goes on using the same files.
    with open(state / "disksage" / "history.jsonl", "a") as f:
        f.write("{}\n")
    assert (state / "epura" / "history.jsonl").read_text() == "{}\n{}\n"
    assert migrate.folders() == []


def test_epuras_own_folder_is_never_replaced(places):
    conf, _ = places
    (conf / "epura").mkdir()
    (conf / "epura" / ".env").write_text("EPURA_AI=on\n")
    migrate.folders()
    assert (conf / "epura" / ".env").read_text() == "EPURA_AI=on\n"
    assert (conf / "disksage" / ".env").read_text() == "DISKSAGE_AI=off\n"


def test_old_setting_names_still_count_and_new_ones_win(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith(("DISKSAGE_", "EPURA_")):
            monkeypatch.delenv(name)
    env = tmp_path / ".env"
    env.write_text("DISKSAGE_PROVIDER=gemini\nDISKSAGE_AI=off\nDISKSAGE_LOCAL_MODEL=from-file\n")
    monkeypatch.setattr(config, "ENV_PATH", str(env))
    monkeypatch.setattr(os, "environ", os.environ.copy())
    os.environ["EPURA_PROVIDER"] = "groq"
    os.environ["DISKSAGE_LOCAL_MODEL"] = "from-shell"
    import dotenv.main
    monkeypatch.setattr(dotenv.main.os, "environ", os.environ)
    config.load()
    assert os.environ["EPURA_PROVIDER"] == "groq"
    assert os.environ["EPURA_AI"] == "off"
    assert os.environ["EPURA_LOCAL_MODEL"] == "from-shell"


def test_running_epura_brings_the_old_history_along(capsys):
    old = os.path.join(os.path.dirname(models.STATE_DIR), "disksage")
    import shutil
    shutil.rmtree(models.STATE_DIR, ignore_errors=True)
    if os.path.islink(old):
        os.unlink(old)
    os.makedirs(old)
    with open(os.path.join(old, "history.jsonl"), "w") as f:
        f.write('{"run": "r1", "command": "clean", "action": "deleted", '
                '"path": "/x/from-disksage", "bytes": 5, "time": 1.0}\n')
    try:
        assert cli.main(["history"]) == 0
        assert "from-disksage" in capsys.readouterr().out
        assert history.entries()
    finally:
        shutil.rmtree(models.STATE_DIR, ignore_errors=True)
        if os.path.islink(old):
            os.unlink(old)


def test_the_old_reminder_is_seen_replaced_and_removed(tmp_path, monkeypatch):
    new, old = str(tmp_path / "epura.watch.plist"), str(tmp_path / "disksage.watch.plist")
    monkeypatch.setattr(watch, "AGENT", new)
    monkeypatch.setattr(watch, "OLD_AGENT", old)
    monkeypatch.setattr(watch.sys, "platform", "darwin")
    calls = []

    class Done:
        returncode, stderr = 0, ""
    monkeypatch.setattr(watch, "_launchctl", lambda *a: calls.append(a) or Done())

    def old_one():
        with open(old, "wb") as f:
            plistlib.dump({"ProgramArguments": [sys.executable, "-m", "disksage"],
                           "StartCalendarInterval": watch.SCHEDULES["week"]}, f)
    old_one()
    assert watch.status().installed and watch.status().every == "week"
    assert watch.install("week")[0]
    assert os.path.exists(new) and not os.path.exists(old)
    assert any(a[0] == "bootout" and a[1].endswith("/disksage.watch") for a in calls)
    old_one()
    assert watch.uninstall()
    assert not os.path.exists(new) and not os.path.exists(old)
    assert not watch.uninstall()


def test_the_disksage_command_and_module_run_epura(monkeypatch, capsys):
    monkeypatch.syspath_prepend(SHIM)
    monkeypatch.setattr(sys, "argv", ["disksage", "--version"])
    with pytest.raises(SystemExit) as done:
        runpy.run_module("disksage", run_name="__main__")
    out = capsys.readouterr()
    assert not done.value.code and out.out.startswith("epura ") and out.err == ""
