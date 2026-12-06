"""`disksage why`: where space goes that no folder shows.

After a big clean, free space often rises by less than what was deleted.
The usual reasons are outside any folder a scan can see:

  - purgeable space: macOS counts some space as used until an app needs it
    (local snapshots, caches it can drop), so "free" understates what's
    available;
  - local snapshots: Time Machine and Software Update keep a snapshot of the
    disk, and every file deleted after it still takes space until the
    snapshot goes;
  - the Trash, until it's emptied;
  - Docker's disk image, which never shrinks by itself;
  - Xcode simulator runtimes, which Xcode keeps after you stop using them.

Everything here only reads. Each finding says what would free it.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field

from . import mactrash, tools
from .scan import dir_size

HOME = os.path.expanduser("~")
TRASH = os.path.join(HOME, ".Trash")
OLD_RUNTIME_DAYS = 180


@dataclass
class Capacity:
    total: int
    free: int                     # what statfs (and df) call available
    important: int | None = None  # what macOS will make available for a real need

    @property
    def purgeable(self) -> int:
        return max(0, (self.important or 0) - self.free)


def capacity(path: str = "/") -> Capacity:
    """The disk's size and free space, plus what macOS reports it could free
    on demand (NSURLVolumeAvailableCapacityForImportantUsageKey)."""
    usage = shutil.disk_usage(path)
    return Capacity(usage.total, usage.free, _important_capacity(path))


def _important_capacity(path: str) -> int | None:
    try:
        objc, send = mactrash._runtime()
    except OSError:
        return None
    _id = ctypes.c_void_p
    cls, sel = objc.objc_getClass, objc.sel_registerName
    pool = objc.objc_autoreleasePoolPush()
    try:
        def string(text):
            return send(_id, ctypes.c_char_p)(cls(b"NSString"), sel(b"stringWithUTF8String:"),
                                              text.encode())
        url = send(_id, _id)(cls(b"NSURL"), sel(b"fileURLWithPath:"), string(path))
        value, error = _id(), _id()
        ok = send(ctypes.c_byte, ctypes.POINTER(_id), _id, ctypes.POINTER(_id))(
            url, sel(b"getResourceValue:forKey:error:"), ctypes.byref(value),
            string("NSURLVolumeAvailableCapacityForImportantUsageKey"), ctypes.byref(error))
        if not ok or not value:
            return None
        number = send(ctypes.c_longlong)(value, sel(b"longLongValue"))
        return number if number > 0 else None
    except Exception:
        return None
    finally:
        objc.objc_autoreleasePoolPop(pool)


@dataclass
class Snapshots:
    time_machine: list[str] = field(default_factory=list)
    system_update: list[str] = field(default_factory=list)
    other: list[str] = field(default_factory=list)


def local_snapshots(output: str | None = None) -> Snapshots | None:
    """The local APFS snapshots of the startup disk, by who made them.
    None when tmutil isn't available (not macOS)."""
    if output is None:
        if not shutil.which("tmutil"):
            return None
        try:
            output = subprocess.run(["tmutil", "listlocalsnapshots", "/"], capture_output=True,
                                    text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return None
    found = Snapshots()
    for line in output.splitlines():
        name = line.strip()
        if not name.startswith("com.apple."):
            continue                                    # the "Snapshots for …" heading
        if name.startswith("com.apple.TimeMachine."):
            found.time_machine.append(name)
        elif name.startswith("com.apple.os.update-"):
            found.system_update.append(name)
        else:
            found.other.append(name)
    return found


@dataclass
class TrashInfo:
    items: int | None             # None: macOS didn't let us look
    size: int | None


def trash_info(trash: str = TRASH) -> TrashInfo:
    """What's in your Trash. Reading ~/.Trash directly needs Full Disk Access
    on recent macOS; without it, Finder is asked for the number of items."""
    try:
        entries = [e.path for e in os.scandir(trash)
                   if e.name not in (".DS_Store", ".localized")]
        return TrashInfo(len(entries), sum(_size(p) for p in entries))
    except FileNotFoundError:
        return TrashInfo(0, 0)
    except OSError:
        pass
    if sys.platform != "darwin":
        return TrashInfo(None, None)
    try:
        result = subprocess.run(
            ["osascript", "-e", 'tell application "Finder" to get count of items of trash'],
            capture_output=True, text=True, timeout=15)
        return TrashInfo(int(result.stdout.strip()), None)
    except (OSError, subprocess.SubprocessError, ValueError):
        return TrashInfo(None, None)


def _size(path: str) -> int:
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if os.path.isdir(path) and not os.path.islink(path):
        return dir_size(path)
    return getattr(st, "st_blocks", 0) * 512 or st.st_size


@dataclass
class Runtime:
    name: str
    identifier: str
    size: int
    last_used: float | None       # None: never used, as far as Xcode knows


def simulator_runtimes(output: str | None = None) -> list[Runtime] | None:
    """Xcode's simulator runtimes, from `xcrun simctl runtime list -j`
    (Xcode 15 and later). None when Xcode isn't installed."""
    if output is None:
        if not shutil.which("xcrun"):
            return None
        try:
            result = subprocess.run(["xcrun", "simctl", "runtime", "list", "-j"],
                                    capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        output = result.stdout
    try:
        data = json.loads(output)
    except ValueError:
        return None
    runtimes = []
    for identifier, info in (data.items() if isinstance(data, dict) else []):
        if not isinstance(info, dict) or info.get("deletable") is False:
            continue
        platform = str(info.get("platformIdentifier", "")).rsplit(".", 1)[-1]
        platform = platform.replace("simulator", "").replace("Simulator", "") or "Simulator"
        name = f"{platform} {info.get('version', '')}".strip()
        runtimes.append(Runtime(name, identifier, int(info.get("sizeBytes") or 0),
                                _parse_time(info.get("lastUsedAt"))))
    return runtimes


def _parse_time(text) -> float | None:
    if not isinstance(text, str) or not text:
        return None
    from datetime import datetime
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def old_runtimes(runtimes: list[Runtime], now: float | None = None,
                 days: int = OLD_RUNTIME_DAYS) -> list[Runtime]:
    now = time.time() if now is None else now
    return [r for r in runtimes if r.last_used is None or now - r.last_used > days * 86400]


@dataclass
class Report:
    capacity: Capacity
    snapshots: Snapshots | None
    trash: TrashInfo
    docker: tools.DockerReport | None
    runtimes: list[Runtime] | None
    synced_desktop: bool


def report() -> Report:
    from .safety import in_synced_folder
    return Report(capacity(), local_snapshots(), trash_info(), tools.docker_report(),
                  simulator_runtimes(),
                  any(in_synced_folder(os.path.join(HOME, d)) for d in ("Desktop", "Documents")))
