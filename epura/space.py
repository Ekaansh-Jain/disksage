"""`epura why`: where your disk's space is, and what keeps it after you delete.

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
        if not tools.developer_tool("xcrun"):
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


# ---- where the used space is ----

# The startup disk's volumes, as df reports them. Every one shares the same
# space, so their used sizes add up to what the disk has used.
VOLUMES = {
    "/": "system",
    "/System/Volumes/Preboot": "preboot",
    "/System/Volumes/VM": "vm",
    "/System/Volumes/Update": "update",
    "/System/Volumes/Data": "data",
}

# ~/Library folders that hold other apps' private data. Reading them makes
# macOS ask for permission (or is slow, or both), so they're never measured.
PRIVATE_LIBRARY = {
    "Containers", "Group Containers", "Mail", "Messages", "Safari", "Cookies",
    "Calendars", "Accounts", "IdentityServices", "Suggestions", "Reminders", "Passes",
    "PersonalizationPortrait", "HomeKit", "Sharing", "Metadata", "Biome", "Daemon Containers",
}
# Folders outside home worth measuring: apps, shared app data, package managers.
SYSTEM_PLACES = ("/Applications", "/Library", "/opt/homebrew", "/usr/local")


def volumes(output: str | None = None) -> dict[str, int] | None:
    """Used bytes of each volume on the startup disk, by role (see VOLUMES).
    None when df can't say (not macOS)."""
    if output is None:
        if sys.platform != "darwin":
            return None
        try:
            output = subprocess.run(["df", "-k", *VOLUMES], capture_output=True, text=True,
                                    timeout=15).stdout
        except (OSError, subprocess.SubprocessError):
            return None
    used = {}
    for line in output.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 6 and fields[-1] in VOLUMES and fields[2].isdigit():
            used[VOLUMES[fields[-1]]] = int(fields[2]) * 1024
    return used if "data" in used else None


@dataclass
class Place:
    path: str
    size: int
    parts: list[tuple[str, int]] = field(default_factory=list)   # biggest inside, for app data


def measure_places(on_place=None) -> list[Place]:
    """Bytes on disk of everything in your home folder (each top-level item,
    and ~/Library's folders one by one, except other apps' private data),
    plus /Applications, /Library and package managers. Hard links count once.
    `on_place(path)` is called before each one, for progress."""
    seen: set[tuple[int, int]] = set()
    places: list[Place] = []

    def measure(path: str, parts: bool = False) -> None:
        if on_place:
            on_place(path)
        try:
            if os.path.islink(path):
                return
            if parts and os.path.isdir(path):
                inner = []
                with os.scandir(path) as it:
                    children = list(it)
                for child in children:
                    inner.append((child.name, dir_size(child.path, seen=seen)))
                inner.sort(key=lambda x: -x[1])
                places.append(Place(path, sum(n for _, n in inner), inner[:3]))
            else:
                places.append(Place(path, dir_size(path, seen=seen)))
        except OSError:
            pass

    try:
        home_entries = sorted(os.scandir(HOME), key=lambda e: e.name)
    except OSError:
        home_entries = []
    for entry in home_entries:
        if entry.name in ("Library", ".Trash"):
            continue
        measure(entry.path)
    library = os.path.join(HOME, "Library")
    try:
        library_entries = sorted(os.scandir(library), key=lambda e: e.name)
    except OSError:
        library_entries = []
    for entry in library_entries:
        if entry.name in PRIVATE_LIBRARY or not entry.is_dir(follow_symlinks=False):
            continue
        measure(entry.path, parts=entry.name == "Application Support")
    for path in SYSTEM_PLACES:
        if os.path.isdir(path):
            measure(path)
    return sorted((p for p in places if p.size > 0), key=lambda p: -p.size)


@dataclass
class Report:
    capacity: Capacity
    snapshots: Snapshots | None
    trash: TrashInfo
    docker: tools.DockerReport | None
    runtimes: list[Runtime] | None
    synced_desktop: bool
    volumes: dict[str, int] | None = None
    places: list[Place] = field(default_factory=list)

    @property
    def unmeasured(self) -> int:
        """Data-volume bytes no measured folder accounts for: other apps'
        private data, system files outside the measured places, and space
        snapshots keep."""
        if not self.volumes:
            return 0
        return max(0, self.volumes["data"] - sum(p.size for p in self.places))


def report(on_place=None, places: list[Place] | None = None) -> Report:
    """Everything `why` says. `places` are sizes somebody just measured."""
    from .safety import in_synced_folder
    return Report(capacity(), local_snapshots(), trash_info(), tools.docker_report(),
                  simulator_runtimes(),
                  any(in_synced_folder(os.path.join(HOME, d)) for d in ("Desktop", "Documents")),
                  volumes(), measure_places(on_place) if places is None else places)
