"""Point HOME at a throwaway folder before any epura module is imported.

epura builds its paths (scan roots, protected folders) from HOME when its
modules load, so this keeps the tests from reading or writing your real home
folder, and lets them create fake ~/Library, ~/.cache, ... trees freely.
"""

import atexit
import os
import shutil
import sys
import tempfile

import pytest

if any(name.startswith("epura.") for name in sys.modules):
    raise RuntimeError("Start pytest before importing epura so all paths use the test home.")

_fake_home = tempfile.mkdtemp(prefix="epura-test-home-")
os.environ["HOME"] = _fake_home
os.environ["XDG_STATE_HOME"] = os.path.join(_fake_home, ".local", "state")
atexit.register(shutil.rmtree, _fake_home, ignore_errors=True)

# git tidies up in the background after a commit or a push, and its lock files
# come and go while a test is reading the repository. A config file, because
# git doesn't pass GIT_CONFIG_COUNT on to the other side of a push.
with open(os.path.join(_fake_home, ".gitconfig"), "w") as _f:
    _f.write("[maintenance]\n\tauto = false\n[receive]\n\tautogc = false\n")


@pytest.fixture(autouse=True)
def _fresh_scan_and_no_docker(monkeypatch):
    """Every test starts without a remembered scan (so `clean` scans what the
    test just created), and without Docker: CI machines may run a real Docker,
    which would add a Docker entry to every checklist."""
    from epura import models, tools

    path = os.path.join(models.STATE_DIR, "last-scan.json")
    if os.path.exists(path):
        os.remove(path)
    monkeypatch.setattr(tools, "docker_report", lambda timeout=5: None)
    # Size snapshots (`grew`, and the reminder) measure /Applications and
    # Homebrew too; tests stay inside the throwaway home.
    from epura import grew
    monkeypatch.setattr(grew, "SYSTEM_PLACES", ())
    # Emptying the Trash goes through Finder, which empties the *real* Trash,
    # not the throwaway home's. Tests that answer "y" to every prompt used to
    # do exactly that. Record the call instead.
    from epura import cli, commands, safety
    calls = []

    def fake_empty_trash(*a, **k):
        calls.append(True)
        return True, ""
    for module in (cli, commands, safety):
        monkeypatch.setattr(module, "empty_trash", fake_empty_trash)
    # Which apps are installed comes from Spotlight on the machine running the
    # tests; start every test with none, and let a test add its own.
    from epura import leftovers
    monkeypatch.setattr(leftovers, "_cache", leftovers.Installed())
    monkeypatch.setattr(leftovers, "running", lambda: leftovers.Installed())
    # Automatic care would load a real LaunchAgent, and the list of apps would
    # be this machine's own.
    from epura import apps, automatic, watch
    monkeypatch.setattr(watch, "_launchctl", lambda *a: None)
    monkeypatch.setattr(apps, "FOLDERS", ())
    monkeypatch.setattr(apps, "still_installed", lambda bid, found: False)
    for path in (automatic.CONFIG, automatic.STATE, automatic.AGENT):
        if os.path.exists(path):
            os.remove(path)
    # The apps open on this Mac are real. No test may quit or open one: a test
    # that needs to replaces these itself.
    from epura import macapps

    def real_app(*a, **k):
        raise AssertionError("a test tried to quit or open a real app")
    monkeypatch.setattr(macapps, "quit_app", real_app)
    monkeypatch.setattr(macapps, "open_app", real_app)

