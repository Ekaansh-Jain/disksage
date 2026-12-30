"""What macOS says about open apps and memory, and the one way epura quits an app.

Everything here only reads, except quit_app(), which sends the same request as
the app's own Quit menu item (NSRunningApplication.terminate). There is no
force quit anywhere in epura: an app that wants to ask about unsaved work, or
says no, stays open.

park.py decides; this file only answers questions. A question macOS won't
answer returns None, which park.py treats as "don't touch it".
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache

from . import mactrash

_id = ctypes.c_void_p
_RUSAGE_V2 = 2


class _Usage(ctypes.Structure):
    """struct rusage_info_v2, from <sys/resource.h>."""
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
        "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins",
        "wired_size", "resident_size", "phys_footprint", "start_abstime", "exit_abstime",
        "child_user_time", "child_system_time", "child_pkg_idle_wkups",
        "child_interrupt_wkups", "child_pageins", "child_elapsed", "bytes_read",
        "bytes_written")]


@dataclass(frozen=True)
class App:
    """An app with a Dock icon."""
    pid: int
    name: str
    bundle_id: str
    path: str


@dataclass(frozen=True)
class Proc:
    pid: int
    exe: str
    started: int            # with the pid, identifies a process: pids get reused
    footprint: int          # memory it's charged for, compressed and swapped included
    resident: int           # what is in RAM uncompressed
    cpu: float              # seconds of CPU used since it started
    responsible: int        # the app macOS holds responsible for it (itself, if none)


@dataclass(frozen=True)
class Memory:
    total: int
    used: int               # what apps and macOS hold in RAM; file caches don't count
    compressed: int         # RAM the compressor takes
    stored: int             # what that memory was before it was compressed
    swap: int
    pressure: int           # 1 normal, 2 warning, 4 critical

    @property
    def available(self) -> int:
        return max(0, self.total - self.used)

    @property
    def ratio(self) -> float:
        return max(1.0, self.stored / self.compressed) if self.compressed else 1.0


def _output(*command: str, timeout: float = 10) -> str | None:
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                              errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


# ---- processes ----

@lru_cache(maxsize=1)
def _libproc():
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    base = ctypes.c_uint32 * 2
    scale = base()
    ctypes.CDLL(None).mach_timebase_info(scale)
    try:
        # Not in Apple's headers. Activity Monitor groups helpers under their app
        # this way, and Chromium uses it too. Without it, nothing can be parked.
        responsible = ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid
        responsible.argtypes, responsible.restype = [ctypes.c_int], ctypes.c_int
    except AttributeError:
        responsible = None
    return lib, scale[0] / scale[1] / 1e9, responsible


def process(pid: int) -> Proc | None:
    """One process, or None if it's gone or belongs to someone else."""
    lib, seconds, responsible = _libproc()
    usage = _Usage()
    if lib.proc_pid_rusage(pid, _RUSAGE_V2, ctypes.byref(usage)) != 0:
        return None
    path = ctypes.create_string_buffer(4096)
    lib.proc_pidpath(pid, path, 4096)
    owner = responsible(pid) if responsible else -1
    return Proc(pid, os.fsdecode(path.value), usage.start_abstime, usage.phys_footprint,
                usage.resident_size, (usage.user_time + usage.system_time) * seconds,
                owner if owner > 0 else pid)


def can_group() -> bool:
    return _libproc()[2] is not None


def processes() -> dict[int, Proc]:
    """Every process of yours. (macOS doesn't let an app measure other users'.)"""
    out = _output("/bin/ps", "-axo", "pid=") or ""
    found = (process(int(pid)) for pid in out.split())
    return {p.pid: p for p in found if p}


def ancestors(pid: int) -> set[int]:
    """`pid` and every process above it: the terminal or app epura runs in."""
    out = _output("/bin/ps", "-axo", "pid=,ppid=") or ""
    parent = {int(a): int(b) for a, b in (line.split() for line in out.splitlines())}
    seen: set[int] = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        pid = parent.get(pid, 0)
    return seen


# ---- apps ----

def _appkit():
    objc, send = mactrash._runtime()
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    return objc.objc_getClass, objc.sel_registerName, send, objc


def _text(send, sel, obj) -> str:
    raw = send(ctypes.c_char_p)(obj, sel(b"UTF8String")) if obj else None
    return raw.decode("utf-8", "replace") if raw else ""


def apps() -> list[App]:
    """The apps with a Dock icon. Menu bar and background apps aren't listed."""
    if sys.platform != "darwin":
        return []
    cls, sel, send, objc = _appkit()
    pool = objc.objc_autoreleasePoolPush()
    try:
        # The list is cached in this process and only changes when its run loop
        # runs, so let it catch up with apps that quit or opened since.
        loop = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        loop.CFRunLoopRunInMode.argtypes = [_id, ctypes.c_double, ctypes.c_bool]
        mode = _id.in_dll(loop, "kCFRunLoopDefaultMode")
        for _ in range(20):
            if loop.CFRunLoopRunInMode(mode, 0.01, True) != 4:      # 4: handled something
                break
        space = send(_id)(cls(b"NSWorkspace"), sel(b"sharedWorkspace"))
        listed = send(_id)(space, sel(b"runningApplications"))
        out = []
        for i in range(send(ctypes.c_ulong)(listed, sel(b"count"))):
            app = send(_id, ctypes.c_ulong)(listed, sel(b"objectAtIndex:"), i)
            if send(ctypes.c_long)(app, sel(b"activationPolicy")) != 0:
                continue
            url = send(_id)(app, sel(b"bundleURL"))
            path = _text(send, sel, send(_id)(url, sel(b"path"))) if url else ""
            pid = send(ctypes.c_int)(app, sel(b"processIdentifier"))
            if process(pid) is None:
                continue                    # quit, but still in the cached list
            out.append(App(pid,
                           _text(send, sel, send(_id)(app, sel(b"localizedName"))),
                           _text(send, sel, send(_id)(app, sel(b"bundleIdentifier"))), path))
        return out
    finally:
        objc.objc_autoreleasePoolPop(pool)


def quit_app(pid: int) -> bool:
    """Ask an app to quit, exactly as its Quit menu item does. True means the
    request was sent, not that it quit: the app can ask you something first."""
    cls, sel, send, objc = _appkit()
    pool = objc.objc_autoreleasePoolPush()
    try:
        app = send(_id, ctypes.c_int)(
            cls(b"NSRunningApplication"),
            sel(b"runningApplicationWithProcessIdentifier:"), pid)
        return bool(app and send(ctypes.c_bool)(app, sel(b"terminate")))
    finally:
        objc.objc_autoreleasePoolPop(pool)


def open_app(path: str, arguments: tuple[str, ...] = ()) -> bool:
    command = ["/usr/bin/open", path]
    if arguments:
        command += ["--args", *arguments]
    return _output(*command, timeout=30) is not None


def recent_order() -> list[str]:
    """Names of apps with windows, the one used last first."""
    out = _output("/usr/bin/lsappinfo", "visibleProcessList") or ""
    return [name.replace("_", " ") for name in re.findall(r'-"([^"]*)"', out)]


def open_files(pid: int) -> list[str] | None:
    """Paths a process has open."""
    out = _output("/usr/sbin/lsof", "-n", "-P", "-a", "-p", str(pid), "-Fn")
    return None if out is None else [line[1:] for line in out.splitlines()
                                     if line.startswith("n/")]


# ---- is it busy? ----

def awake_pids(text: str | None = None) -> set[int] | None:
    """Processes keeping the Mac awake (calls, playback, downloads, exports), or
    None if macOS didn't say."""
    if text is None:
        text = _output("/usr/bin/pmset", "-g", "assertions")
    if not text or "Listed by owning process" not in text:
        return None
    found: set[int] = set()
    holding = False
    for line in text.split("Listed by owning process", 1)[1].splitlines():
        if line.startswith("Kernel Assertions"):
            break
        owner = re.match(r"\s*pid (\d+)\(", line)
        if owner:
            holding = "UserIsActive" not in line
            if holding:
                found.add(int(owner.group(1)))
        # coreaudiod and others hold one on behalf of the app that needs it.
        behalf = re.search(r"Created for PID: (\d+)", line)
        if behalf and holding:
            found.add(int(behalf.group(1)))
    return found


class _Address(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32),
                ("element", ctypes.c_uint32)]


def audio_pids() -> set[int]:
    """Processes playing or recording sound now. Empty before macOS 14.2, which
    can't say; awake_pids() still covers most playback there."""
    lib = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")

    def read(obj: int, name: bytes) -> list[int]:
        where = _Address(int.from_bytes(name, "big"), int.from_bytes(b"glob", "big"), 0)
        size = ctypes.c_uint32(0)
        if lib.AudioObjectGetPropertyDataSize(obj, ctypes.byref(where), 0, None,
                                              ctypes.byref(size)):
            return []
        data = (ctypes.c_uint32 * (size.value // 4))()
        if lib.AudioObjectGetPropertyData(obj, ctypes.byref(where), 0, None,
                                          ctypes.byref(size), data):
            return []
        return list(data)

    return {pid for client in read(1, b"prs#")
            if any(read(client, b"piro")) or any(read(client, b"piri"))
            for pid in read(client, b"ppid")}


# ---- memory ----

def parse_vm_stat(text: str) -> dict[str, int]:
    page = int(re.search(r"page size of (\d+)", text).group(1))
    return {name.strip('" '): int(count) * page
            for name, count in re.findall(r"^(.+?):\s+(\d+)\.", text, re.M)}


def memory() -> Memory:
    vm = parse_vm_stat(_output("/usr/bin/vm_stat") or "")
    values = (_output("/usr/sbin/sysctl", "-n", "hw.memsize",
                      "kern.memorystatus_vm_pressure_level", "vm.swapusage") or "").splitlines()
    swap = re.search(r"used = ([\d.]+)M", values[2])
    held = vm["Pages occupied by compressor"]
    used = (vm["Anonymous pages"] - vm.get("Pages purgeable", 0)
            + vm["Pages wired down"] + held)
    return Memory(int(values[0]), used, held, vm["Pages stored in compressor"],
                  int(float(swap.group(1)) * 2**20) if swap else 0, int(values[1]))
