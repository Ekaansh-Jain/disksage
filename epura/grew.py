"""`epura grew`: what took your space since last time.

Each run measures the same places `epura why` does, one level deeper (the
folders inside each place), and saves the sizes. The next run compares: which
folders grew, which shrank, and how much changed in places epura can't
measure (other apps' private data, Docker's disk, snapshots).

The reminder (`epura watch --install`) takes one of these snapshots on each
run, so there's usually a baseline already. Only reads.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field

from .models import STATE_DIR
from .scan import dir_size
from .space import PRIVATE_LIBRARY, SYSTEM_PLACES

HOME = os.path.expanduser("~")
SNAPSHOT_DIR = os.path.join(STATE_DIR, "snapshots")
KEEP_SNAPSHOTS = 60             # every one of these, then the last of each day
KEEP_DAYS = 400                 # so a year ago can still be compared and drawn
CHILD_MIN = 10_000_000          # children smaller than this aren't saved
REPORT_MIN = 50_000_000         # changes smaller than this aren't worth a line


@dataclass
class Snapshot:
    when: float
    free: int
    used: int
    places: dict[str, int] = field(default_factory=dict)     # place -> size
    children: dict[str, dict[str, int]] = field(default_factory=dict)  # place -> {child: size}

    @property
    def measured(self) -> int:
        return sum(self.places.values())


def places() -> list[str]:
    """Home's top-level items (Library one folder at a time, skipping other
    apps' private data), then apps and package managers outside home."""
    out = []
    try:
        entries = sorted(os.scandir(HOME), key=lambda e: e.name)
    except OSError:
        entries = []
    for e in entries:
        if e.name in (".Trash", "Library") or e.is_symlink():
            continue
        out.append(e.path)
    library = os.path.join(HOME, "Library")
    try:
        for e in sorted(os.scandir(library), key=lambda e: e.name):
            if e.name not in PRIVATE_LIBRARY and e.is_dir(follow_symlinks=False):
                out.append(e.path)
    except OSError:
        pass
    out.extend(p for p in SYSTEM_PLACES if os.path.isdir(p) and p != "/Library")
    return out


def take(on_place=None, now: float | None = None) -> Snapshot:
    usage = shutil.disk_usage(HOME)
    snap = Snapshot(time.time() if now is None else now, usage.free, usage.used)
    seen: set = set()
    for place in places():
        if on_place:
            on_place(place)
        if not os.path.isdir(place) or os.path.islink(place):
            snap.places[place] = dir_size(place, seen=seen)
            continue
        total, kids = 0, {}
        try:
            with os.scandir(place) as it:
                entries = list(it)
        except OSError:
            entries = []
        for e in entries:
            size = dir_size(e.path, seen=seen)
            total += size
            if size >= CHILD_MIN:
                kids[e.name] = size
        snap.places[place] = total
        if kids:
            snap.children[place] = kids
    return snap


def save(snap: Snapshot, folder: str | None = None) -> str:
    folder = folder or SNAPSHOT_DIR
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, time.strftime("%Y%m%d-%H%M%S", time.localtime(snap.when))
                        + ".json")
    with open(path + ".tmp", "w") as f:
        json.dump(snap.__dict__, f)
    os.replace(path + ".tmp", path)
    for old in _spare(os.listdir(folder)):
        try:
            os.remove(os.path.join(folder, old))
        except OSError:
            pass
    return path


def _spare(names: list[str]) -> list[str]:
    """The snapshots to let go. Their names start with the day, YYYYMMDD."""
    older = sorted(n for n in names if n.endswith(".json"))[:-KEEP_SNAPSHOTS]
    last_of_day = {n[:8]: n for n in older}
    kept = set(sorted(last_of_day.values())[-KEEP_DAYS:])
    return [n for n in older if n not in kept]


def load_all(folder: str | None = None) -> list[Snapshot]:
    folder = folder or SNAPSHOT_DIR
    out = []
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
    except OSError:
        return []
    for n in names:
        try:
            with open(os.path.join(folder, n)) as f:
                out.append(Snapshot(**json.load(f)))
        except (OSError, ValueError, TypeError):
            continue
    return out


def baseline(snaps: list[Snapshot], now: float, since_days: float | None) -> Snapshot | None:
    """The snapshot to compare with: the newest one at least `since_days` old,
    or simply the newest one before now."""
    older = [s for s in snaps if s.when < now]
    if since_days is not None:
        cutoff = now - since_days * 86400
        old_enough = [s for s in older if s.when <= cutoff]
        return old_enough[-1] if old_enough else (older[0] if older else None)
    return older[-1] if older else None


@dataclass
class Change:
    path: str
    delta: int
    before: int
    after: int
    rest: bool = False           # the place minus the folders listed on their own


@dataclass
class Report:
    before: Snapshot
    after: Snapshot
    changes: list[Change]        # biggest first, growth and shrinkage
    unmeasured: int              # change in used space no measured place explains

    @property
    def free_delta(self) -> int:
        return self.after.free - self.before.free


def compare(before: Snapshot, after: Snapshot, min_change: int = REPORT_MIN) -> Report:
    """What changed, at the finest level that explains it: a folder inside a
    place when one did, and the rest of the place otherwise."""
    changes = []
    for place in sorted(set(before.places) | set(after.places)):
        b, a = before.places.get(place, 0), after.places.get(place, 0)
        if a == b:
            continue
        kb, ka = before.children.get(place, {}), after.children.get(place, {})
        explained = 0
        for name in set(kb) | set(ka):
            d = ka.get(name, 0) - kb.get(name, 0)
            if abs(d) >= min_change:
                changes.append(Change(os.path.join(place, name), d, kb.get(name, 0),
                                      ka.get(name, 0)))
                explained += d
        rest = (a - b) - explained
        if abs(rest) >= min_change:
            changes.append(Change(place, rest, b, a, rest=explained != 0))
    changes.sort(key=lambda c: -abs(c.delta))
    measured = after.measured - before.measured
    used = after.used - before.used
    return Report(before, after, changes, used - measured)
