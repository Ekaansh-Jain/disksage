"""Point HOME at a throwaway folder before any disksage module is imported.

disksage builds its paths (scan roots, protected folders) from HOME when its
modules load, so this keeps the tests from reading or writing your real home
folder, and lets them create fake ~/Library, ~/.cache, ... trees freely.
"""

import atexit
import os
import shutil
import tempfile

import pytest

_fake_home = tempfile.mkdtemp(prefix="disksage-test-home-")
os.environ["HOME"] = _fake_home
atexit.register(shutil.rmtree, _fake_home, ignore_errors=True)


@pytest.fixture(autouse=True)
def _fresh_scan_and_no_docker(monkeypatch):
    """Every test starts without a remembered scan (so `clean` scans what the
    test just created), and without Docker: CI machines may run a real Docker,
    which would add a Docker entry to every checklist."""
    from disksage import models, tools

    path = os.path.join(models.STATE_DIR, "last-scan.json")
    if os.path.exists(path):
        os.remove(path)
    monkeypatch.setattr(tools, "docker_report", lambda timeout=5: None)
    # Size snapshots (`grew`, and the reminder) measure /Applications and
    # Homebrew too; tests stay inside the throwaway home.
    from disksage import grew
    monkeypatch.setattr(grew, "SYSTEM_PLACES", ())
    # Emptying the Trash goes through Finder, which empties the *real* Trash,
    # not the throwaway home's. Tests that answer "y" to every prompt used to
    # do exactly that. Record the call instead.
    from disksage import cli, commands, safety
    calls = []

    def fake_empty_trash(*a, **k):
        calls.append(True)
        return True, ""
    for module in (cli, commands, safety):
        monkeypatch.setattr(module, "empty_trash", fake_empty_trash)
    # Which apps are installed comes from Spotlight on the machine running the
    # tests; start every test with none, and let a test add its own.
    from disksage import leftovers
    monkeypatch.setattr(leftovers, "_cache", leftovers.Installed())
    monkeypatch.setattr(leftovers, "running", lambda: leftovers.Installed())
