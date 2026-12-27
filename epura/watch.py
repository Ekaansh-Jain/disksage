"""`epura watch`: a reminder, never a cleaner.

`--install` adds a macOS LaunchAgent that runs `epura watch --notify` once
a month (or week). That run only measures: free space, and what ~/Downloads
has collected since last time. It shows one notification and deletes
nothing. `--uninstall` removes the agent.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass

from . import downloads
from .classify import human
from .models import STATE_DIR

HOME = os.path.expanduser("~")
LABEL = "epura.watch"
AGENT = os.path.join(HOME, "Library/LaunchAgents", f"{LABEL}.plist")
OLD_LABEL = "disksage.watch"        # the reminder's name before epura was renamed
OLD_AGENT = os.path.join(HOME, "Library/LaunchAgents", f"{OLD_LABEL}.plist")
STATE = os.path.join(STATE_DIR, "watch.json")
LOG = os.path.join(STATE_DIR, "watch.log")    # the reminder's errors, if it ever fails
SCHEDULES = {
    "month": {"Day": 1, "Hour": 10, "Minute": 0},
    "week": {"Weekday": 1, "Hour": 10, "Minute": 0},
}


@dataclass
class Check:
    when: float
    free: int
    total: int
    downloads_files: int
    downloads_bytes: int


def measure(now: float | None = None) -> Check:
    usage = shutil.disk_usage(HOME)
    count, size = downloads.quick_count()
    return Check(time.time() if now is None else now, usage.free, usage.total, count, size)


def load_last(state: str | None = None) -> Check | None:
    try:
        with open(state or STATE) as fh:
            return Check(**json.load(fh))
    except (OSError, ValueError, TypeError):
        return None


def save(check: Check, state: str | None = None) -> None:
    state = state or STATE
    os.makedirs(os.path.dirname(state), exist_ok=True)
    with open(state, "w") as fh:
        json.dump(asdict(check), fh)


def _signed(n: int) -> str:
    return ("+" if n >= 0 else "−") + human(abs(n))


def message(now: Check, last: Check | None) -> str:
    """One or two short lines: how things changed since the last check."""
    free = f"{human(now.free)} free"
    if last:
        free += f" ({_signed(now.free - last.free)} since {_when(last.when, now.when)})"
    parts = [free]
    if now.downloads_files:
        dl = f"Downloads: {now.downloads_files} loose files, {human(now.downloads_bytes)}"
        if last and now.downloads_files > last.downloads_files:
            dl += f" (+{now.downloads_files - last.downloads_files})"
        parts.append(dl)
    return ". ".join(parts) + ". Run `epura` to see what can go."


def _when(then: float, now: float) -> str:
    days = int((now - then) // 86400)
    return "yesterday" if days <= 1 else f"{days} days ago"


def notify(text: str, title: str = "epura") -> bool:
    """A macOS notification. The text goes in as an argument, never into the
    script itself, so no quoting can break it."""
    if sys.platform != "darwin":
        return False
    try:
        result = subprocess.run(
            ["osascript", "-e", "on run argv", "-e",
             "display notification (item 1 of argv) with title (item 2 of argv)",
             "-e", "end run", text, title],
            capture_output=True, timeout=15)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def stable_python(executable: str | None = None, exists=os.path.exists) -> str:
    """The Python to start the reminder with, by a path that outlives
    upgrades. Homebrew runs epura from a folder named after the version
    (…/Cellar/epura/0.4.2/…) and deletes it after `brew upgrade`; its
    …/opt/epura link always points at the installed version."""
    executable = executable or sys.executable
    m = re.match(r"(.*)/Cellar/([^/]+)/[^/]+/(.*)$", executable)
    if m:
        linked = f"{m.group(1)}/opt/{m.group(2)}/{m.group(3)}"
        if exists(linked):
            return linked
    return executable


def agent_plist(every: str = "month", python: str | None = None, log: str | None = None) -> bytes:
    source = os.path.dirname(os.path.dirname(__file__))
    prefix = [] if getattr(sys, "frozen", False) else ["-m", "epura"]
    return plistlib.dumps({
        "Label": LABEL,
        # Finder launches from a source checkout can use a venv in which epura
        # is not installed. Point launchd at the same checkout in that case.
        **({"EnvironmentVariables": {"PYTHONPATH": source}}
           if prefix and os.path.isfile(os.path.join(source, "pyproject.toml"))
           else {}),
        "ProgramArguments": [python or stable_python(), *prefix, "watch", "--notify"],
        "StartCalendarInterval": SCHEDULES[every],
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardOutPath": os.devnull,
        "StandardErrorPath": log or LOG,
    })


@dataclass
class Status:
    installed: bool
    every: str = ""
    python: str = ""
    broken: str = ""        # why it can't run, if it can't


def status(agent: str | None = None, exists=os.path.exists) -> Status:
    """Whether a reminder is set up, how often, and whether it can still run
    (the Python it starts can disappear: an uninstall, an upgrade)."""
    if agent is None:
        agent = OLD_AGENT if not os.path.exists(AGENT) and os.path.exists(OLD_AGENT) else AGENT
    try:
        with open(agent, "rb") as fh:
            data = plistlib.load(fh)
    except FileNotFoundError:
        return Status(False)
    except Exception:
        return Status(True, broken="its settings file can't be read")
    python = (data.get("ProgramArguments") or [""])[0]
    when = data.get("StartCalendarInterval") or {}
    every = next((name for name, s in SCHEDULES.items() if s == when), "")
    broken = "" if python and exists(python) else f"{python or 'its Python'} no longer exists"
    return Status(True, every, python, broken)


def _launchctl(*args: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["launchctl", *args], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None


def install(every: str = "month", agent: str | None = None) -> tuple[bool, str]:
    """Write the LaunchAgent and load it. Returns (succeeded, message)."""
    agent = agent or AGENT
    if sys.platform != "darwin":
        return False, "the reminder uses a macOS LaunchAgent; it's only available on macOS"
    os.makedirs(os.path.dirname(agent), exist_ok=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)   # launchd won't create the folder
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{LABEL}")          # an older one, if any
    with open(agent, "wb") as fh:
        fh.write(agent_plist(every))
    loaded = _launchctl("bootstrap", domain, agent)
    if loaded is None or loaded.returncode != 0:
        err = (loaded.stderr.strip() if loaded else "") or "launchctl failed"
        return False, f"saved {agent}, but macOS didn't load it ({err})"
    if agent == AGENT:
        _remove(OLD_LABEL, OLD_AGENT)       # or it would notify twice
    return True, agent


def adopt() -> None:
    """Take over a reminder set up under epura's old name, which would go on
    starting the old version."""
    if not os.path.exists(OLD_AGENT):
        return
    if os.path.exists(AGENT):
        _remove(OLD_LABEL, OLD_AGENT)       # both would notify
        return
    every = status(OLD_AGENT).every
    if every and not install(every)[0] and os.path.exists(AGENT):
        os.remove(AGENT)                    # not taken over: the old one stays the only one


def uninstall(agent: str | None = None) -> bool:
    """Unload and remove the LaunchAgent. True if there was one."""
    if agent is not None:
        return _remove(LABEL, agent)
    removed = [_remove(LABEL, AGENT), _remove(OLD_LABEL, OLD_AGENT)]
    return any(removed)


def _remove(label: str, agent: str) -> bool:
    if not os.path.exists(agent):
        return False
    if sys.platform == "darwin":
        _launchctl("bootout", f"gui/{os.getuid()}/{label}")
    os.remove(agent)
    return True
