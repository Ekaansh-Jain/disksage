"""What epura did, and putting it back.

Every change epura makes is appended to one line of JSON in
~/.local/state/epura/history.jsonl: what happened to which path, how big it
was, and for anything moved to the Trash, where it landed there. Runs are
grouped by a run id, so `epura undo` can put back the last run's items.

What can be undone:
  - trashed:  yes, while it's still in the Trash (moved back to where it was)
  - archived: yes, from the Trash; once the Trash is emptied, `epura
              projects --restore` clones it again from its remote
  - deleted:  no; these were caches that rebuild themselves
  - offloaded: nothing to undo; iCloud has the file, and opening it brings
              this Mac's copy back
  - cloned:   nothing to undo; every file is still there
  - ran:      no; another tool's own cleanup command
"""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import time
from dataclasses import dataclass, field

from . import xattrs
from .models import STATE_DIR

HISTORY_FILE = os.path.join(STATE_DIR, "history.jsonl")
UNDOABLE = {"trashed", "archived"}


@dataclass
class Entry:
    run: str
    command: str
    action: str             # trashed | deleted | archived | cloned | ran | offloaded | restored
    path: str
    bytes: int = 0
    time: float = 0.0
    label: str = ""
    trash_path: str = ""    # where a trashed item landed in the Trash
    remote: str = ""        # an archived project's git remote, for re-cloning
    branch: str = ""        # and the branch it was on
    trash_id: str = ""      # which file that was, so another with its name isn't mistaken for it

    @property
    def undoable(self) -> bool:
        return self.action in UNDOABLE and bool(self.trash_path)


    def in_trash(self) -> bool:
        """True while the very thing Epura put in the Trash is still there.
        Another file with its name may have taken its place since."""
        if not self.trash_path or not os.path.lexists(self.trash_path):
            return False
        if self.trash_id:
            return self.same_file()
        # Written before ids were kept: what got there later is something else.
        added = xattrs.added_time(self.trash_path)
        return added is None or not self.time or added <= self.time + 60


    def same_file(self) -> bool:
        """What's at its place in the Trash is the very file that was put there.
        Only its number on the disk says so: macOS can give the disk itself
        another one after a restart."""
        return bool(self.trash_id) and (
            file_id(self.trash_path).partition(":")[2] == self.trash_id.partition(":")[2])


_count = itertools.count()


def _new_id() -> str:
    """Unique even for two runs in one second of one process (the first keeps
    the short form)."""
    n = next(_count)
    return time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}" + (f"-{n}" if n else "")


@dataclass
class Run:
    """One run of a command that changes things. Use `record()` per item."""
    command: str
    id: str = field(default_factory=lambda: _new_id())

    def record(self, action: str, path: str, size: int = 0, label: str = "",
               trash_path: str = "", remote: str = "", branch: str = "") -> None:
        append(Entry(self.id, self.command, action, path, size, time.time(), label,
                     trash_path, remote, branch, file_id(trash_path)))


def file_id(path: str) -> str:
    """Names one file whatever it's called: its disk and its number there."""
    try:
        st = os.lstat(path) if path else None
    except OSError:
        return ""
    return f"{st.st_dev}:{st.st_ino}" if st else ""


def append(entry: Entry) -> None:
    """Add one line. History is a convenience: failing to write it must never
    stop a clean that's half done."""
    with contextlib.suppress(OSError):
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(HISTORY_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry.__dict__) + "\n")


def entries() -> list[Entry]:
    out = []
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    data = json.loads(line)
                    out.append(Entry(**{k: data[k] for k in Entry.__dataclass_fields__
                                        if k in data}))
                except (ValueError, TypeError, KeyError):
                    continue          # a torn line from an interrupted write
    except OSError:
        pass
    return out


@dataclass
class RunSummary:
    id: str
    command: str
    started: float
    items: list[Entry]

    @property
    def bytes(self) -> int:
        return sum(e.bytes for e in self.items if e.action != "restored")

    def restored(self) -> set[str]:
        return {e.path for e in self.items if e.action == "restored"}

    def can_undo(self) -> list[Entry]:
        """Trashed or archived items not put back yet, still in the Trash, with
        nothing in their old place."""
        back = self.restored()
        return [e for e in self.items if e.undoable and e.path not in back
                and e.in_trash() and not os.path.lexists(e.path)]

    def blocked(self) -> list[Entry]:
        """Items still in the Trash that can't go back: something new is in
        their old place, and undo never overwrites it."""
        back = self.restored()
        return [e for e in self.items if e.undoable and e.path not in back
                and e.in_trash() and os.path.lexists(e.path)]


def runs() -> list[RunSummary]:
    """Every run, newest first."""
    by_id: dict[str, RunSummary] = {}
    for e in entries():
        if e.run not in by_id:
            by_id[e.run] = RunSummary(e.run, e.command, e.time, [])
        by_id[e.run].items.append(e)
    return sorted(by_id.values(), key=lambda r: -r.started)


def restore(entry: Entry, run: Run) -> None:
    """Move a trashed item back where it was. Raises OSError if it can't."""
    if os.path.lexists(entry.path):
        raise FileExistsError(f"something is already at {entry.path}")
    if not entry.in_trash():
        raise FileNotFoundError("It’s no longer in the Trash")
    os.makedirs(os.path.dirname(entry.path), exist_ok=True)
    os.rename(entry.trash_path, entry.path)
    run.record("restored", entry.path, entry.bytes, entry.label)
    # The restore belongs to the run it undoes too, so that run knows it.
    append(Entry(entry.run, entry.command, "restored", entry.path, 0, time.time(),
                 entry.label))
