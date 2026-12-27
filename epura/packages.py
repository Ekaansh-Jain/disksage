"""`epura dedupe --packages`: the same package files, stored once.

Every virtualenv keeps its own copy of torch, numpy and friends, and every
node_modules its own copy of the same packages. Where the bytes are identical,
epura turns the extra copies into APFS clones (as `dedupe` does for models):
every project keeps a working file at the same path, nothing is deleted, and
if a project later upgrades a package, APFS gives it its own copy again.

Only what's provably the same is touched: files are matched by size, then by a
hash of their whole contents, and `models.replace_with_clone` checks SHA-256
again right before it swaps a file. Files that are already clones of each other
(uv makes those), hard links, cloud placeholders and anything in iCloud Drive
or another synced folder are left alone.
"""

from __future__ import annotations

import os
import stat
from collections import defaultdict
from dataclasses import dataclass

from . import dedup, ignore, kinds, projects, xattrs
from .scan import is_dataless, project_roots, size_on_disk, walk_projects

MIN_FILE = 64 * 1024     # smaller files save little and cost a read each


@dataclass(frozen=True)
class PackageFile:
    path: str
    size: int          # length: identical files have equal lengths
    private: int       # bytes only this file uses: what cloning it frees
    clone_id: int      # files that already share their bytes share this
    env: str           # the virtualenv or node_modules it's in


def environments(roots: list[str] | None = None) -> list[str]:
    """Every node_modules and virtualenv in your projects, wherever they are."""
    cruft = walk_projects(roots if roots is not None
                          else [*project_roots(), *projects.elsewhere()]).cruft
    return sorted(p for p in cruft
                  if os.path.basename(p) == "node_modules" or kinds.is_env(p))


def package_files(envs: list[str], min_size: int = MIN_FILE) -> list[PackageFile]:
    from .safety import in_synced_folder
    out = []
    excluded = ignore.is_ignored if ignore.patterns() else lambda path: False
    for env in envs:
        if in_synced_folder(env) or ignore.is_ignored(env):
            continue
        for dirpath, dirnames, filenames in os.walk(env):
            dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
            for name in filenames:
                path = os.path.join(dirpath, name)
                if excluded(path):
                    continue
                try:
                    st = os.lstat(path)
                except OSError:
                    continue
                if (not stat.S_ISREG(st.st_mode) or st.st_size < min_size
                        or st.st_nlink > 1 or is_dataless(st)):
                    continue
                info = xattrs.clone_info(path)
                private, clone_id = info if info else (size_on_disk(st), st.st_ino)
                if private <= 0:
                    continue      # its bytes are already shared: cloning frees nothing
                out.append(PackageFile(path, st.st_size, private, clone_id, env))
    return out


@dataclass
class Group:
    keep: PackageFile
    copies: list[PackageFile]

    @property
    def reclaimable(self) -> int:
        return sum(c.private for c in self.copies)


def plan(files: list[PackageFile]) -> list[Group]:
    """Groups of identical files, biggest saving first. The keeper is the copy
    in the environment with the most files already (so most stay untouched)."""
    by_size: dict[int, list[PackageFile]] = defaultdict(list)
    for f in files:
        by_size[f.size].append(f)
    candidates = [f for same in by_size.values()
                  if len({x.clone_id for x in same}) > 1 for f in same]
    by_path = {f.path: f for f in candidates}
    per_env: dict[str, int] = defaultdict(int)
    for f in files:
        per_env[f.env] += 1
    groups = []
    for paths in dedup.find_duplicates([(f.path, f.size) for f in candidates]):
        members = sorted((by_path[p] for p in paths),
                         key=lambda f: (-per_env[f.env], len(f.path), f.path))
        keep = members[0]
        copies = [f for f in members[1:] if f.clone_id != keep.clone_id]
        if copies:
            groups.append(Group(keep, copies))
    return sorted(groups, key=lambda g: -g.reclaimable)


def by_package(groups: list[Group]) -> list[tuple[str, int, int]]:
    """(package, files, bytes) for the summary: site-packages/torch/… → torch."""
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for g in groups:
        for c in g.copies:
            rel = os.path.relpath(c.path, c.env).split(os.sep)
            if "site-packages" in rel:
                rel = rel[rel.index("site-packages") + 1:]
            name = rel[0]
            if name.startswith("@") and len(rel) > 1:    # npm scopes: @babel/core
                name = f"{name}/{rel[1]}"
            totals[name][0] += 1
            totals[name][1] += c.private
    return sorted(((k, n, b) for k, (n, b) in totals.items()), key=lambda x: -x[2])
