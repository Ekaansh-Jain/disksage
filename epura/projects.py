"""`epura projects`: every project, what it costs, and what you can do about it.

For each project folder (one with .git, package.json, pyproject.toml, …):

  - its size, and how much of it rebuilds itself (node_modules, virtualenvs,
    target, build output) — "slim" removes just that;
  - when you last worked on it;
  - its git state: is everything committed and pushed, and is anything here
    that git doesn't have (.env, data/, models/)?

A project can be archived — removed whole, to be cloned again later — only
when git has all of it: a remote, nothing uncommitted, no commits that aren't
on a remote (on any branch), no stash, and nothing outside git except folders
that rebuild themselves. Before archiving, epura asks the remote itself
that it has the current commit. The remote and branch are kept in epura's
history, so `epura projects --restore NAME` brings it back.
"""

from __future__ import annotations

import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import ignore, tools
from .scan import (
    CRUFT_DIR_NAMES,
    PROJECT_MARKERS,
    PROJECT_ROOTS,
    dir_size,
    is_package,
    is_project_output,
    project_last_touched,
)

MAX_DEPTH = 4               # how deep below a project root a project can sit
ARCHIVE_DAYS = 90           # untouched this long before archiving is offered
SLIM_DAYS = 30              # stale enough to pre-tick slimming

# Folders that rebuild from the project's own files. Removing them is "slim".
REBUILDABLE = {"node_modules", ".venv", "venv", "target", "build", "dist", ".next",
               ".nuxt", ".gradle", ".turbo", "__pycache__", ".pytest_cache",
               ".mypy_cache", ".ruff_cache", ".parcel-cache", ".svelte-kit",
               ".angular", "DerivedData", ".dart_tool"}

# What can sit in a project, ignored by git, without being anything you'd lose.
DISPOSABLE = REBUILDABLE | {".DS_Store", ".ipynb_checkpoints", ".idea", ".vscode",
                            ".cache", "coverage", ".coverage", ".nyc_output", ".tox",
                            ".eggs", "htmlcov", ".hypothesis", ".expo", ".vercel"}
DISPOSABLE_SUFFIXES = (".pyc", ".pyo", ".egg-info", ".log", ".tsbuildinfo")

_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}


@dataclass
class GitState:
    remote: str = ""                  # origin's URL (or the first remote's)
    branch: str = ""
    head: str = ""
    uncommitted: int = 0              # changed or new files git would show
    unpushed: int = 0                 # commits on any branch that no remote has
    stashes: int = 0
    not_in_git: list[str] = field(default_factory=list)   # ignored, and not disposable
    error: str = ""

    @property
    def safe(self) -> bool:
        """True when git has everything: archiving loses nothing."""
        return (bool(self.remote) and not self.error and not self.uncommitted
                and not self.unpushed and not self.stashes and not self.not_in_git)

    def summary(self) -> str:
        if self.error:
            return self.error
        parts = []
        if self.uncommitted:
            parts.append(f"{self.uncommitted} uncommitted")
        if self.unpushed:
            parts.append(f"{self.unpushed} unpushed")
        if self.stashes:
            parts.append(f"{self.stashes} stashed")
        if self.not_in_git:
            shown = ", ".join(self.not_in_git[:2]) + ("…" if len(self.not_in_git) > 2 else "")
            parts.append(f"not in git: {shown}")
        if not self.remote:
            parts.append("no remote")
        return " · ".join(parts) if parts else "all pushed"


@dataclass
class Project:
    path: str
    size: int = 0
    rebuildable: list[tuple[str, int]] = field(default_factory=list)
    touched: float = 0.0
    git: GitState | None = None

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def rebuildable_bytes(self) -> int:
        return sum(s for _, s in self.rebuildable)

    @property
    def idle_days(self) -> int:
        return int((time.time() - self.touched) // 86400) if self.touched else 0

    @property
    def archivable(self) -> bool:
        return bool(self.git and self.git.safe and self.idle_days >= ARCHIVE_DAYS)

    def why_not_archivable(self) -> str:
        if not self.git:
            return "not a git repository"
        if not self.git.safe:
            return self.git.summary()
        if self.idle_days < ARCHIVE_DAYS:
            return f"worked on in the last {ARCHIVE_DAYS} days"
        return ""


# ---- finding projects ----

def _is_project(path: str, names: set[str]) -> bool:
    return ".git" in names or any(m in names for m in PROJECT_MARKERS if "/" not in m)


def find_projects(roots: list[str] | None = None) -> list[str]:
    """Project folders under your project roots. A project inside another
    (a monorepo's packages) belongs to the outer one."""
    found = []
    for root in roots if roots is not None else PROJECT_ROOTS:
        if not os.path.isdir(root):
            continue
        stack = [(root, 0)]
        while stack:
            folder, depth = stack.pop()
            try:
                with os.scandir(folder) as it:
                    entries = list(it)
            except OSError:
                continue
            names = {e.name for e in entries}
            if folder != root and _is_project(folder, names):
                found.append(folder)
                continue
            if depth >= MAX_DEPTH:
                continue
            for e in entries:
                try:
                    if (e.is_dir(follow_symlinks=False) and not e.name.startswith(".")
                            and e.name not in CRUFT_DIR_NAMES and not is_package(e.name)
                            and not ignore.is_ignored(e.path)):
                        stack.append((e.path, depth + 1))
                except OSError:
                    continue
    real = {}
    for p in found:
        real.setdefault(os.path.realpath(p), p)
    return sorted(real.values())


def _rebuildable_in(project: str) -> list[str]:
    """Folders inside a project that rebuild themselves, without looking
    inside them. Virtualenvs count whatever they're named (env311/)."""
    out = []
    for dirpath, dirnames, _ in os.walk(project):
        keep = []
        for d in dirnames:
            full = os.path.join(dirpath, d)
            if d == ".git" or is_package(d) or os.path.islink(full):
                continue
            if (d in REBUILDABLE and (d not in {"build", "dist", "target"}
                                      or is_project_output(full))) \
                    or os.path.exists(os.path.join(full, "pyvenv.cfg")):
                out.append(full)
                continue
            keep.append(d)
        dirnames[:] = keep
        if dirpath.count(os.sep) - project.count(os.sep) >= 5:
            dirnames[:] = []
    return out


def _git(repo: str, *args: str, timeout: float = 10) -> tuple[int, str]:
    if not tools.developer_tool("git"):
        return 1, "Git is not installed"
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                           timeout=timeout, env={**os.environ, **_GIT_ENV})
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def _disposable(rel: str) -> bool:
    parts = rel.rstrip("/").split("/")
    return any(p in DISPOSABLE or p.endswith(DISPOSABLE_SUFFIXES) for p in parts)


def git_state(repo: str) -> GitState | None:
    """The repo's state, from git alone (no network). None if it isn't a repo."""
    if not os.path.exists(os.path.join(repo, ".git")):
        return None
    st = GitState()
    code, remotes = _git(repo, "remote")
    names = remotes.split()
    if code == 0 and names:
        remote = "origin" if "origin" in names else names[0]
        _, url = _git(repo, "remote", "get-url", remote)
        st.remote = url.strip()
    _, st.branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    st.branch = st.branch.strip()
    code, st.head = _git(repo, "rev-parse", "HEAD")
    st.head = st.head.strip() if code == 0 else ""
    # "traditional" lists an ignored folder once (venv/) instead of walking
    # into it: seconds faster on a big virtualenv.
    code, status = _git(repo, "status", "--porcelain", "--ignored=traditional",
                        "--untracked-files=normal", timeout=180)
    if code != 0:
        st.error = ("git took too long to answer" if "timed out" in status
                    else "git couldn't read this repository")
        return st
    ignored = []
    for line in status.splitlines():
        if line.startswith("!! "):
            ignored.append(line[3:].strip('"'))
        elif line.strip():
            st.uncommitted += 1
    st.not_in_git = sorted({p for p in ignored if not _disposable(p)
                            and not os.path.exists(os.path.join(repo, p, "pyvenv.cfg"))})
    _, unpushed = _git(repo, "rev-list", "--branches", "--not", "--remotes")
    st.unpushed = len(unpushed.split())
    _, stashes = _git(repo, "stash", "list")
    st.stashes = len(stashes.splitlines())
    return st


def remote_has(repo: str, state: GitState, timeout: float = 20) -> tuple[bool, str]:
    """Ask the remote itself that it has this branch at the current commit.
    Local refs only say what was last pushed; the remote may have been deleted."""
    if not state.remote or not state.head:
        return False, "no remote or no commits"
    code, out = _git(repo, "ls-remote", state.remote, timeout=timeout)
    if code != 0:
        return False, "couldn't reach the remote (offline, or it needs a login)"
    shas = {line.split()[0] for line in out.splitlines() if line.strip()}
    if state.head in shas:
        return True, ""
    return False, "no branch on the remote points at the current commit (push first)"


def measure(paths: list[str], with_git: bool = True, on_done=None) -> list[Project]:
    """Size, rebuildable folders, last change and git state of each project.
    Git and sizing wait on the disk and on git, so projects run side by side."""
    def one(path: str) -> Project:
        p = Project(path)
        seen: set = set()
        p.size = dir_size(path, seen=seen)
        from .safety import tracked_file_count
        for folder in _rebuildable_in(path):
            if not tracked_file_count(folder):
                p.rebuildable.append((folder, dir_size(folder, seen=set())))
        p.touched = project_last_touched(os.path.join(path, "x"))
        code, last_commit = _git(path, "log", "-1", "--format=%ct") \
            if os.path.exists(os.path.join(path, ".git")) else (1, "")
        if code == 0 and last_commit.strip().isdigit():
            p.touched = max(p.touched, float(last_commit.strip()))
        if with_git:
            p.git = git_state(path)
        if on_done:
            on_done(p)
        return p

    with ThreadPoolExecutor(max_workers=6) as pool:
        out = list(pool.map(one, paths))
    return sorted(out, key=lambda p: -p.size)


def clone_back(remote: str, path: str, branch: str = "") -> tuple[bool, str]:
    """`git clone` an archived project to where it was."""
    if os.path.lexists(path):
        return False, f"something is already at {path}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not tools.developer_tool("git"):
        return False, "Git is not installed"
    args = ["git", "clone", *(["--branch", branch] if branch and branch != "HEAD" else []),
            remote, path]
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=1800,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return r.returncode == 0, (r.stderr.strip().splitlines() or [""])[-1]
