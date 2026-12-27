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

import contextlib
import glob
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import icloud, ignore, kinds, tools
from . import roots as extra_roots
from .scan import (
    CRUFT_DIR_NAMES,
    HOME,
    PROJECT_ROOTS,
    dir_size,
    is_dataless,
    is_guarded,
    is_package,
    is_project_output,
    once_each,
    project_last_touched,
    project_roots,
)

VOLUMES = "/Volumes"
MAX_DEPTH = 8               # how deep below a project root a project can sit
ARCHIVE_DAYS = 90           # untouched this long before archiving is offered
SLIM_DAYS = 30              # stale enough to pre-tick slimming

# Folders that rebuild from the project's own files. Removing them is "slim".
REBUILDABLE = {"node_modules", ".venv", "venv", "target", "build", "dist", ".next",
               ".nuxt", ".gradle", ".turbo", "__pycache__", ".pytest_cache",
               ".mypy_cache", ".ruff_cache", ".parcel-cache", ".svelte-kit",
               ".angular", "DerivedData", ".dart_tool", ".tox", ".nox", ".build", "Pods"}
# Names other things have too: these need the project's own files beside them.
NEEDS_EVIDENCE = {"build", "dist", "target", ".build", "Pods"}

# What can sit in a project, ignored by git, without being anything you'd lose.
DISPOSABLE = REBUILDABLE | {".DS_Store", ".ipynb_checkpoints", ".idea", ".vscode",
                            ".cache", "coverage", ".coverage", ".nyc_output", ".tox",
                            ".eggs", "htmlcov", ".hypothesis", ".expo", ".vercel", ".terraform"}
DISPOSABLE_SUFFIXES = (".pyc", ".pyo", ".egg-info", ".log", ".tsbuildinfo")

# LC_ALL: git's errors in English, so icloud.NOT_DOWNLOADED can be recognised.
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}


@dataclass
class GitState:
    remote: str = ""                  # origin's URL (or the first remote's)
    branch: str = ""
    head: str = ""
    uncommitted: int = 0              # changed or new files git would show
    unpushed: int = 0                 # commits on any branch that no remote has
    stashes: int = 0
    not_in_git: list[str] = field(default_factory=list)   # ignored, and not disposable
    worktrees: int = 0                # other folders checked out from this repo
    error: str = ""

    @property
    def safe(self) -> bool:
        """True when git has everything: archiving loses nothing."""
        return (bool(self.remote) and not self.error and not self.uncommitted
                and not self.unpushed and not self.stashes and not self.not_in_git
                and not self.worktrees)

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
        if self.worktrees:
            parts.append(f"{self.worktrees} linked worktree{'s' if self.worktrees != 1 else ''}")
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
    look_only: str = ""       # why nothing here is offered for removal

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
        return bool(not self.look_only and self.git and self.git.safe and self.idle_days >= ARCHIVE_DAYS)

    def why_not_archivable(self) -> str:
        if not self.git:
            return "not a git repository"
        if not self.git.safe:
            return self.git.summary()
        if self.idle_days < ARCHIVE_DAYS:
            return f"worked on in the last {ARCHIVE_DAYS} days"
        return ""


# ---- finding projects ----

# Folders in your home that hold apps' data or installed apps, not projects.
_NOT_PLACES = {"Library", "Applications", "node_modules"}
# Where tools keep virtualenvs away from the projects that use them.
_ENV_PLACES = ("", ".virtualenvs", ".venvs", ".local/share/virtualenvs", ".conda/envs",
               "Library/Caches/pypoetry/virtualenvs", ".pyenv/versions/*/envs",
               "miniconda3/envs", "anaconda3/envs", "miniforge3/envs", "mambaforge/envs",
               "micromamba/envs", "opt/anaconda3/envs", "opt/miniconda3/envs")
# More folders than this side by side is a dataset or an archive, not projects.
_TOO_MANY = 2000


@dataclass
class Survey:
    projects: list[str] = field(default_factory=list)
    envs: list[str] = field(default_factory=list)     # virtualenvs no project here owns
    closed: list[str] = field(default_factory=list)   # places macOS wouldn't let us look in


def _is_place(path: str) -> bool:
    """A folder things are kept in (Desktop, ~/code), so never one project, even
    with a package.json somebody left in it by accident."""
    return path == HOME or os.path.dirname(path) == HOME and (
        path in PROJECT_ROOTS or os.path.basename(path) in
        {"Downloads", "Pictures", "Movies", "Music", "Public"}) or path in extra_roots.extra()


def _holds_repos(entries) -> bool:
    """True when at least two of the folders here are repositories of their own."""
    count = 0
    for e in entries:
        with contextlib.suppress(OSError):
            if e.is_dir(follow_symlinks=False) and e.name not in CRUFT_DIR_NAMES:
                count += os.path.lexists(os.path.join(e.path, ".git"))
    return count > 1


def kept_envs() -> list[str]:
    """Virtualenvs in the places conda, Poetry, Pipenv and others keep them."""
    found = []
    for place in _ENV_PLACES:
        for env in glob.glob(os.path.join(HOME, place, "*")) + (
                glob.glob(os.path.join(HOME, ".*")) if not place else []):
            if (os.path.isdir(env) and not os.path.islink(env) and kinds.is_env(env)
                    and not ignore.is_ignored(env)):
                found.append(env)
    return found


def tool_envs() -> list[str]:
    """Every virtualenv kept away from its project, and the ones pipx and uv
    make for the tools they install. For seeing what runs on what: excluded
    ones count too, because they'd break all the same."""
    places = (*_ENV_PLACES, ".local/pipx/venvs", ".local/share/pipx/venvs",
              "Library/Application Support/pipx/venvs", ".local/share/uv/tools")
    return [env for place in places if place
            for env in glob.glob(os.path.join(HOME, place, "*")) if kinds.is_env(env)]


# Places skipped unless you ask, because tools and apps fill them with parts of
# their own that look like projects.
PLACES = ("hidden", "apps", "drives")
_LOOK_ONLY_WHY = "In a folder that apps and tools manage, so it’s only shown"


def _optional_roots(places) -> list[str]:
    out = []
    with contextlib.suppress(OSError):
        if "hidden" in places:
            out += sorted(e.path for e in os.scandir(HOME) if e.name.startswith(".")
                          # Clean Up already goes through ~/.cache.
                          and e.name not in (".Trash", ".cache")
                          and e.is_dir(follow_symlinks=False))
    if "apps" in places:
        out += [os.path.join(HOME, "Library", "Application Support"),
                os.path.join(HOME, "Applications")]
    with contextlib.suppress(OSError):
        if "drives" in places:
            # The startup disk is in here too, as a link to /.
            out += sorted(e.path for e in os.scandir(VOLUMES)
                          if e.is_dir(follow_symlinks=False) and not e.name.startswith("."))
    return out


def look_only(path: str) -> str:
    """Why something here is shown but never offered for removal, or ""."""
    if not path.startswith(HOME + os.sep):
        return "Outside your home folder, so it’s only shown"
    top = os.path.relpath(path, HOME).split(os.sep)[0]
    return _LOOK_ONLY_WHY if top.startswith(".") or top in _NOT_PLACES else ""


def survey(roots: list[str] | None = None, places=()) -> Survey:
    """Every project under `roots` (your whole home folder when not given), and
    the virtualenvs that belong to none of them. `places` adds some of PLACES.
    In hidden and app folders only Git repositories count: everything else that
    looks like a project there is a part of some tool.

    A project inside another (a monorepo's packages) belongs to the outer one.
    A folder with only hints (notebooks, a virtualenv) is a project when there
    are no other projects in it. If it has a virtualenv of its own it may hold
    one: a repo cloned next to the notebooks that use it."""
    out = Survey()
    found: list[str] = []
    loose: dict[str, bool] = {}
    envs: list[str] = [] if roots is not None else kept_envs()
    # The home folder first: a place you added inside it is already covered then.
    stack = [(r, 0) for r in reversed(roots if roots is not None
                                      else [HOME, *extra_roots.extra()])]
    seen: set[tuple[int, int]] = set()
    optional = _optional_roots(places) if roots is None else []
    # A hidden folder can be a repository itself (~/.oh-my-zsh); a drive or your
    # home folder is a place things are kept in.
    tops = {r for r, _ in stack} | {r for r in optional if os.path.dirname(r) != HOME}
    stack = [(r, 0) for r in reversed(optional)] + stack
    with icloud.no_downloads():
        while stack:
            folder, depth = stack.pop()
            try:
                st = os.stat(folder)
                if (st.st_dev, st.st_ino) in seen:
                    continue
                seen.add((st.st_dev, st.st_ino))
                with os.scandir(folder) as it:
                    entries = list(it)
            except PermissionError:
                if os.path.dirname(folder) == HOME:
                    out.closed.append(folder)
                continue
            except OSError:
                continue
            names = {e.name for e in entries}
            place = folder in tops or _is_place(folder)
            if not place:
                if kinds.is_toolkit(folder, names):
                    continue
                strict = look_only(folder) == _LOOK_ONLY_WHY and roots is None
                if ".git" in names or (not strict and kinds.is_project(names)
                                       and not _holds_repos(entries)):
                    found.append(folder)
                    continue
            below, own_env = [], False
            for e in entries:
                try:
                    if not e.is_dir(follow_symlinks=False) or ignore.is_ignored(e.path):
                        continue
                except OSError:
                    continue
                if folder == HOME and (e.name in _NOT_PLACES or e.name.startswith(".")):
                    continue
                if kinds.is_env(e.path):
                    envs.append(e.path)
                    own_env = True
                elif not (e.name.startswith(".") or e.name in CRUFT_DIR_NAMES
                          or is_package(e.name) or is_guarded(e.path)
                          or e.name.endswith((".backupdb", ".backup"))  # Time Machine
                          or e.path.endswith("/go/pkg")):  # Go's downloads
                    below.append((e.path, depth + 1))
            # "Some page_files" is what a browser saves beside a web page.
            if not place and not strict and not folder.endswith("_files") and (
                    own_env or kinds.is_hint(names)):
                loose[folder] = own_env
            if depth < MAX_DEPTH and len(below) <= _TOO_MANY:
                stack.extend(below)
    chosen = set(found)
    for folder, own_env in sorted(loose.items(), key=lambda x: -x[0].count(os.sep)):
        inside = {p for p in chosen if p.startswith(folder + os.sep)}
        if len(inside) <= int(own_env):
            chosen = (chosen - inside) | {folder}
    out.projects = sorted(chosen)
    out.envs = [e for e in once_each(sorted(envs), follow_symlinks=True)
                if not any(e.startswith(p + os.sep) for p in chosen)]
    return out


def find_projects(roots: list[str] | None = None, places=()) -> list[str]:
    return survey(roots, places).projects


def elsewhere() -> list[str]:
    """Projects that aren't in one of the usual places (scan.project_roots)."""
    usual = tuple(os.path.realpath(r) + os.sep for r in project_roots())
    return [p for p in find_projects() if not os.path.realpath(p).startswith(usual)]


def env_last_used(env: str) -> float:
    """When packages were last added to a virtualenv: 0.0 if unknown."""
    times = [0.0]
    for path in (env, *glob.glob(os.path.join(env, "lib", "python*", "site-packages"))):
        with contextlib.suppress(OSError):
            times.append(os.stat(path).st_mtime)
    return max(times)


# ---- what a project's app keeps outside it ----

def _app_names(project: str) -> list[str]:
    """What the app built here calls itself, for apps that keep their data in
    ~/Library/Application Support under that name (Electron, Tauri)."""
    names = []

    def read(*parts):
        path = os.path.join(project, *parts)
        try:
            if is_dataless(os.lstat(path)):
                return ""
            with open(path, encoding="utf-8", errors="replace") as f:
                return f.read(200_000)
        except OSError:
            return ""

    def table(text):
        try:
            data = json.loads(text)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    package = table(read("package.json"))
    needs = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
    if "electron" in needs:
        built = package.get("build") if isinstance(package.get("build"), dict) else {}
        for config in ("electron-builder.yml", "electron-builder.yaml", "electron-builder.json"):
            hit = re.search(r"""^\s*["']?productName["']?\s*:\s*["']?([^"'\n,#]+)""",
                            read(config), re.M)
            names.append(hit.group(1).strip() if hit else "")
        names += [built.get("productName"), package.get("productName"), package.get("name")]
    tauri = table(read("src-tauri", "tauri.conf.json"))
    names += [tauri.get("identifier"),
              ((tauri.get("tauri") or {}).get("bundle") or {}).get("identifier")]
    return [n for n in names if isinstance(n, str) and n and os.sep not in n and n[0] != "."]


def app_data(project: str) -> str:
    """The folder where the app built in `project` keeps its data, or ""."""
    support = os.path.join(HOME, "Library", "Application Support")
    try:
        real = {n.lower(): n for n in os.listdir(support)}
    except OSError:
        return ""
    for name in _app_names(project):
        if name.lower() in real:
            return os.path.join(support, real[name.lower()])
    return ""


def _rebuildable_in(project: str) -> list[str]:
    """Folders inside a project that rebuild themselves, without looking
    inside them. Virtualenvs count whatever they're named (env311/)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(project):
        made = kinds.made_here({*dirnames, *filenames})
        keep = []
        for d in dirnames:
            full = os.path.join(dirpath, d)
            if d == ".git" or is_package(d) or os.path.islink(full):
                continue
            if d in made or (d in REBUILDABLE and (d not in NEEDS_EVIDENCE
                                                   or is_project_output(full))) \
                    or kinds.is_env(full):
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
        with icloud.no_downloads():
            r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                               timeout=timeout, env={**os.environ, **_GIT_ENV})
        if icloud.NOT_DOWNLOADED in r.stderr:
            # Whatever git printed, it's missing the files it couldn't read.
            return r.returncode or 1, icloud.NOT_DOWNLOADED
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def _disposable(rel: str) -> bool:
    parts = rel.rstrip("/").split("/")
    return any(p in DISPOSABLE or p.endswith(DISPOSABLE_SUFFIXES) for p in parts)


def _comes_back(repo: str, rel: str) -> bool:
    path = os.path.join(repo, rel.rstrip("/"))
    return bool(kinds.describe(path)) and not kinds.irreplaceable(path)


def _offloaded(folder: str) -> bool:
    """True if anything in `folder` is a placeholder for a file in iCloud."""
    for dirpath, _, names in os.walk(folder):
        for name in names:
            try:
                if is_dataless(os.lstat(os.path.join(dirpath, name))):
                    return True
            except OSError:
                continue
    return False


def _why_unreadable(repo: str, output: str) -> str:
    # Git words this differently depending on which of its files is missing
    # ("not a git repository", "bad object main"), so look at the files too.
    if icloud.NOT_DOWNLOADED in output or _offloaded(os.path.join(repo, ".git")):
        return "partly in iCloud, not on this Mac"
    return ("git took too long to answer" if "timed out" in output
            else "git couldn't read this repository")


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
        st.error = _why_unreadable(repo, status)
        return st
    ignored = []
    for line in status.splitlines():
        if line.startswith("!! "):
            ignored.append(line[3:].strip('"'))
        elif line.strip():
            st.uncommitted += 1
    st.not_in_git = sorted({p for p in ignored if not _disposable(p) and not _comes_back(repo, p)
                            and not os.path.exists(os.path.join(repo, p, "pyvenv.cfg"))})
    # A failed command also prints nothing, which must not read as "all pushed".
    code, unpushed = _git(repo, "rev-list", "--branches", "--not", "--remotes", timeout=60)
    if code != 0:
        st.error = _why_unreadable(repo, unpushed)
        return st
    st.unpushed = len(unpushed.split())
    code, stashes = _git(repo, "stash", "list")
    if code != 0:
        st.error = _why_unreadable(repo, stashes)
        return st
    st.stashes = len(stashes.splitlines())
    # Folders made with `git worktree add` stop working when this one moves.
    try:
        st.worktrees = len(os.listdir(os.path.join(repo, ".git", "worktrees")))
    except OSError:
        pass        # none, or .git is a file: this is a linked worktree itself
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
        p.look_only = look_only(path)
        for folder in () if p.look_only else _rebuildable_in(path):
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

    with icloud.no_downloads(), ThreadPoolExecutor(max_workers=6) as pool:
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
