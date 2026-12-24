"""`epura docker` and `epura xcode`: the two biggest developer space users,
item by item instead of all-or-nothing.

Docker
  Its disk image lives in ~/Library/Containers, which epura never reads, so
  everything here comes from Docker itself (`docker system df -v`):
    - images no container uses       `docker image rm`      re-pull to use
    - stopped containers             `docker container rm`  their changes go
    - volumes no container uses      `docker volume rm`     DATA: databases live here
    - build cache                    `docker builder prune` rebuilds slower once
  Nothing is pre-ticked. Volumes always say what they might hold.

Xcode
    - DerivedData per project, flagging projects whose folder is gone
    - simulators: unavailable ones (their runtime is gone), never booted, idle
    - simulator runtimes not used in 6 months
    - device support files per iOS/watchOS version
  Simulators and runtimes are removed with `xcrun simctl`, so Xcode's own
  records stay right; folders go through clean's usual rules.
"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
import time

from . import space, tools
from .scan import Item, dir_size
from .tools import parse_docker_size

HOME = os.path.expanduser("~")
DEV = os.path.join(HOME, "Library/Developer")
DERIVED = os.path.join(DEV, "Xcode/DerivedData")
DEVICES = os.path.join(DEV, "CoreSimulator/Devices")
SUPPORT_DIRS = ("iOS DeviceSupport", "watchOS DeviceSupport", "tvOS DeviceSupport",
                "visionOS DeviceSupport")
IDLE_DAYS = 90


def _ago(ts: float | None) -> str:
    if not ts:
        return "never"
    days = int((time.time() - ts) // 86400)
    if days < 1:
        return "today"
    if days < 60:
        return f"{days} day{'s' if days != 1 else ''} ago"
    return f"{days // 30} months ago"


def _run(args: list[str], timeout: float = 30) -> str | None:
    if not shutil.which(args[0]) or (args[0] == "xcrun" and not tools.developer_tool("xcrun")):
        return None
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _command_item(command: tuple[str, ...], size: int, label: str, why: str) -> Item:
    return Item(path=" ".join(command), size=size, kind="command", tier="review",
                label=label, why=why, source="tool", command=command)


# ---- Docker ----

def docker_items(output: str | None = None) -> list[Item] | None:
    """What Docker can free, one item per image, container and volume. None
    when Docker isn't installed or isn't running."""
    if output is None:
        output = _run(["docker", "system", "df", "-v", "--format", "{{json .}}"], timeout=60)
        if output is None:
            return None
    try:
        data = json.loads(output)
    except ValueError:
        return None
    items = []
    for img in data.get("Images") or []:
        if str(img.get("Containers", "0")) not in ("0", ""):
            continue                                     # a container uses it
        repo, tag = img.get("Repository", ""), img.get("Tag", "")
        name = f"{repo}:{tag}" if repo and repo != "<none>" else "untagged image"
        size = parse_docker_size(img.get("UniqueSize") or img.get("Size") or "0")
        if size:
            items.append(_command_item(
                ("docker", "image", "rm", img.get("ID", "")), size, f"Image {name}",
                f"no container uses it; created {img.get('CreatedSince', '?')}. "
                "`docker pull` brings it back"))
    for c in data.get("Containers") or []:
        state = str(c.get("State", "")).lower()
        if state == "running":
            continue
        size = parse_docker_size(str(c.get("Size", "0")).split(" ")[0])
        if size:
            items.append(_command_item(
                ("docker", "container", "rm", c.get("ID", "")), size,
                f"Container {c.get('Names', '')}",
                f"stopped ({c.get('Status', state)}); changes made inside it go with it"))
    for v in data.get("Volumes") or []:
        if str(v.get("Links", "0")) not in ("0", ""):
            continue
        size = parse_docker_size(v.get("Size", "0"))
        if size:
            items.append(_command_item(
                ("docker", "volume", "rm", v.get("Name", "")), size,
                f"Volume {v.get('Name', '')[:24]}",
                "no container uses it, but volumes hold data (a database's files, "
                "uploads): check before you tick it"))
    cache = sum(parse_docker_size(b.get("Size", "0")) for b in data.get("BuildCache") or []
                if not b.get("InUse"))
    if cache:
        items.append(_command_item(
            ("docker", "builder", "prune", "--force"), cache, "Build cache",
            "layers from earlier builds; the next build is slower once"))
    return sorted(items, key=lambda i: -i.size)


# ---- Xcode ----

def derived_data(root: str = DERIVED) -> list[Item]:
    """One item per project's DerivedData, saying whether the project still
    exists and when it was last built."""
    items = []
    try:
        entries = list(os.scandir(root))
    except OSError:
        return []
    for e in entries:
        if not e.is_dir(follow_symlinks=False) or e.name in ("ModuleCache.noindex",):
            continue
        workspace, last = "", None
        try:
            with open(os.path.join(e.path, "info.plist"), "rb") as f:
                info = plistlib.load(f)
            workspace = info.get("WorkspacePath", "")
            last = info.get("LastAccessedDate")
            last = last.timestamp() if hasattr(last, "timestamp") else None
        except Exception:
            pass
        project = e.name.rsplit("-", 1)[0]
        gone = bool(workspace) and not os.path.exists(workspace)
        why = (f"its project is gone ({workspace.replace(HOME, '~')})" if gone
               else f"last built {_ago(last or e.stat().st_mtime)}; Xcode rebuilds it")
        items.append(Item(path=e.path, size=dir_size(e.path), kind="dir", tier="safe",
                          label=f"DerivedData · {project}", why=why, source="knowledge"))
    return sorted(items, key=lambda i: (-("gone" in i.why), -i.size))


def simulators(output: str | None = None, devices_root: str = DEVICES) -> list[Item]:
    """Simulators that are unavailable, never booted, or idle for months."""
    if output is None:
        output = _run(["xcrun", "simctl", "list", "devices", "--json"])
        if output is None:
            return []
    try:
        data = json.loads(output).get("devices", {})
    except (ValueError, AttributeError):
        return []
    items = []
    now = time.time()
    for runtime, devices in data.items():
        version = runtime.rsplit(".", 1)[-1].replace("-", " ", 1).replace("-", ".")
        for d in devices or []:
            if d.get("state") == "Booted":
                continue
            udid = d.get("udid", "")
            last = space._parse_time(d.get("lastBootedAt"))
            if not d.get("isAvailable", True):
                reason = "unavailable: the iOS version it runs is no longer installed"
            elif last is None:
                reason = "never booted"
            elif now - last > IDLE_DAYS * 86400:
                reason = f"last booted {_ago(last)}"
            else:
                continue
            size = d.get("dataPathSize")
            if not isinstance(size, int):
                path = d.get("dataPath") or os.path.join(devices_root, udid)
                size = dir_size(os.path.dirname(path) if path.endswith("/data") else path)
            items.append(_command_item(
                ("xcrun", "simctl", "delete", udid), size,
                f"Simulator {d.get('name', '?')} ({version})",
                f"{reason}; Xcode can create it again"))
    return sorted(items, key=lambda i: -i.size)


def runtimes(output: str | None = None) -> list[Item]:
    found = space.simulator_runtimes(output)
    if not found:
        return []
    return [_command_item(("xcrun", "simctl", "runtime", "delete", r.identifier), r.size,
                          f"Runtime {r.name}",
                          f"simulators for {r.name}, last used {_ago(r.last_used)}; "
                          "Xcode downloads it again when needed")
            for r in space.old_runtimes(found)]


def device_support(dev: str = DEV) -> list[Item]:
    """One item per OS version's device support files. The newest version of
    each platform is left out: it's the one your device most likely runs."""
    items = []
    for folder in SUPPORT_DIRS:
        root = os.path.join(dev, "Xcode", folder)
        try:
            names = [e.name for e in os.scandir(root) if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue

        def plain(n: str) -> str:
            """'iPhone15,2 17.5 (21F79)' or '17.5 (21F79)' -> '17.5'."""
            words = n.split(" ")
            return words[1] if "," in words[0] and len(words) > 1 else words[0]

        def version(n: str) -> tuple[int, ...]:
            return tuple(int(x) if x.isdigit() else 0 for x in plain(n).split("."))

        names.sort(key=version)
        platform = folder.split(" ")[0]
        for n in names[:-1]:
            path = os.path.join(root, n)
            items.append(Item(path=path, size=dir_size(path), kind="dir", tier="review",
                              label=f"{platform} {plain(n)} device support",
                              why="debug symbols for a device on this version; Xcode "
                                  "copies them again if you plug one in",
                              source="knowledge"))
    return sorted(items, key=lambda i: -i.size)


def xcode_items() -> list[Item]:
    return derived_data() + simulators() + runtimes() + device_support()
