"""`epura need 30GB`: get to that much free space, giving up as little as possible.

Takes what a scan found and spends it cheapest first, stopping as soon as the
target is reached:

  1. caches that rebuild themselves          nothing lost
  2. extra copies of files                   nothing lost (one copy stays)
  3. rebuildable folders, stale projects     rebuild if you go back to one
  4. old language versions, device support   reinstall if a project needs it
  5. rebuildable folders, recent projects    rebuild next time you work on it
  6. local AI models                          re-download

The Trash comes first when it holds something: those are things you already
chose to delete. Anything epura can't vouch for (AI labels, your own big
files, folders with files git tracks, projects touched in the last day, a
language version one of your projects pins) is never put in a plan. Within a step
the biggest items go first, so the plan stays short.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field

from . import kinds

STEPS = (
    ("trash", "already in the Trash", "gone for good: the Trash can't be undone"),
    ("cache", "caches that rebuild themselves", "nothing lost"),
    ("copy", "extra copies of files", "nothing lost: one copy stays"),
    ("stale", "rebuildable folders in projects untouched for a month",
     "rebuild if you go back to one"),
    ("tooling", "old language versions and device support files",
     "reinstall if a project needs it"),
    ("recent", "rebuildable folders in projects you work on",
     "rebuild next time you work on it"),
    ("models", "local AI models", "download again to use"),
)
# A project touched this recently is open right now: deleting its virtualenv or
# node_modules breaks what you're running. No plan takes those.
IN_USE_SECONDS = 24 * 3600

COST = {key: cost for key, _, cost in STEPS}
TITLE = {key: title for key, title, _ in STEPS}

TOOLING_LABELS = ("Old Node version", "Old Python version", "Old Rust toolchain",
                  "Xcode device support", "Android system images", "Simulator caches")


@dataclass
class Step:
    key: str
    items: list = field(default_factory=list)
    bytes: int = 0

    @property
    def title(self) -> str:
        return TITLE[self.key]

    @property
    def cost(self) -> str:
        return COST[self.key]


@dataclass
class Plan:
    target: int            # free space wanted
    free: int              # free now
    steps: list[Step]
    available: int         # what all eligible items add up to

    @property
    def gap(self) -> int:
        return max(0, self.target - self.free)

    @property
    def planned(self) -> int:
        return sum(s.bytes for s in self.steps)

    @property
    def reaches(self) -> bool:
        return self.planned >= self.gap

    @property
    def items(self) -> list:
        return [i for s in self.steps if s.key != "trash" for i in s.items]


def parse_size(text: str) -> int:
    """'30GB', '30 gb', '30G', '500MB', '1.5T', or a bare number of GB."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?|\.\d+)\s*([kmgt]?)b?\s*", text.strip().lower())
    if not m:
        raise ValueError(f"not a size: {text!r} (try 30GB or 500MB)")
    unit = m.group(2) or "g"
    return int(float(m.group(1)) * {"k": 10**3, "m": 10**6, "g": 10**9, "t": 10**12}[unit])


def step_of(it, model_stores: set[str], rebuildable: set[str], stale) -> str | None:
    """Which step an item belongs to, or None if a plan should never take it."""
    if getattr(it, "pinned", ""):
        return None           # a project of yours asks for exactly this version
    if getattr(it, "tracked", 0) or it.source in ("ai", "name-only") or it.kind == "command":
        return None
    if it.tier == "safe" and it.source == "knowledge":
        return "cache"
    if it.tier == "duplicate" or it.kind == "duplicate":
        return "copy"
    if it.tier != "review" or it.source != "knowledge" or it.kind != "dir":
        return None
    name = os.path.basename(it.path)
    if kinds.irreplaceable(it.path):
        return None           # nothing lists what was in this virtualenv
    if name in rebuildable:
        touched = getattr(it, "touched", 0.0)
        if touched and time.time() - touched < IN_USE_SECONDS:
            return None
        return "stale" if stale(it) else "recent"
    if it.label.startswith(TOOLING_LABELS):
        return "tooling"
    real = os.path.realpath(it.path)
    if any(real == s or real.startswith(s + os.sep) for s in model_stores):
        return "models"
    return None


def make_plan(items: list, target: int, free: int, trash_bytes: int,
              model_stores: set[str], rebuildable: set[str], stale) -> Plan:
    by_step: dict[str, list] = {key: [] for key, _, _ in STEPS}
    for it in items:
        key = step_of(it, model_stores, rebuildable, stale)
        if key:
            by_step[key].append(it)
    available = trash_bytes + sum(i.size for v in by_step.values() for i in v)
    gap = max(0, target - free)
    steps, got = [], 0
    if trash_bytes and got < gap:
        steps.append(Step("trash", [], trash_bytes))
        got += trash_bytes
    for key, _, _ in STEPS[1:]:
        if got >= gap:
            break
        step = Step(key)
        left = sorted(by_step[key], key=lambda i: -i.size)
        while left and got < gap:
            # One item that covers the rest? Take the smallest such, so a 1 GB
            # gap doesn't cost a 20 GB folder. Otherwise the biggest, and go on.
            enough = [i for i in left if i.size >= gap - got]
            it = enough[-1] if enough else left[0]
            left.remove(it)
            step.items.append(it)
            step.bytes += it.size
            got += it.size
        if step.items:
            steps.append(step)
    return Plan(target, free, steps, available)
