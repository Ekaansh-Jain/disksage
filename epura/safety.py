"""The safety floor.

This layer sits UNDER the AI. No matter how confident the model is, nothing
here lets it delete something dangerous. The rules are dumb, deterministic, and
unbreakable on purpose:

  1. Only ever act inside the user's home directory.
  2. Never touch a protected path (keychains, sandbox data, top-level folders,
     cloud-synced folders, credentials), anything inside a macOS package, or
     anything you excluded, or a folder that holds something you excluded.
  3. Warn before removing a git repo that has unpushed or uncommitted work,
     or a folder whose files git tracks (that's source, not build output).
  4. Only caches that rebuild themselves (SAFE in the built-in list, never an
     AI label) are deleted outright: putting them in the Trash would free
     nothing until it's emptied. Everything that could be yours moves to the
     Trash (send2trash), so mistakes stay undoable.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from fnmatch import fnmatch

from . import icloud, ignore, tools, xattrs
from .scan import is_package_at

# Resolved, because every check below compares resolved paths (and so do the
# protected paths built from it). If HOME sits behind a symlink (macOS temp
# folders live under /var -> /private/var), an unresolved HOME made every path
# look "outside your home", so nothing could be cleaned at all.
HOME = os.path.realpath(os.path.expanduser("~"))

# Paths that must never be removed, even if the AI tags them "safe".
PROTECTED_GLOBS = [
    os.path.join(HOME, "Library/Keychains*"),
    os.path.join(HOME, "Library/Containers*"),
    os.path.join(HOME, "Library/Group Containers*"),
    os.path.join(HOME, "Library/Mail*"),
    os.path.join(HOME, "Library/Messages*"),
    os.path.join(HOME, "Library/Preferences*"),
    # Synced folders: deleting here deletes the file in the cloud and on your
    # other devices, and often frees nothing (the file may be a placeholder).
    os.path.join(HOME, "Library/Mobile Documents*"),         # iCloud Drive
    os.path.join(HOME, "Library/CloudStorage*"),             # Dropbox, OneDrive, Google Drive
    # iPhone/iPad backups: real data. Manage them in Finder instead.
    os.path.join(HOME, "Library/Application Support/MobileSync*"),
    # macOS's own personal data outside the app containers above: contacts,
    # call history, Safari, calendars, accounts, privacy settings.
    *(os.path.join(HOME, "Library/Application Support", name) + "*" for name in (
        "AddressBook", "CallHistoryDB", "CallHistoryTransactions", "Knowledge",
        "CloudDocs", "FileProvider", "iCloud", "com.apple.TCC",
        "com.apple.sharedfilelist", "Dock", "SyncServices",
    )),
    *(os.path.join(HOME, "Library", name) + "*" for name in (
        "Safari", "Calendars", "Accounts", "Cookies", "IdentityServices",
        "Suggestions", "Reminders", "Passes", "PersonalizationPortrait",
        "HomeKit", "Sharing", "Autosave Information",
    )),
    # Credentials and tool config.
    os.path.join(HOME, ".ssh*"),
    os.path.join(HOME, ".gnupg*"),
    os.path.join(HOME, ".aws*"),
    os.path.join(HOME, ".kube*"),
    os.path.join(HOME, ".config*"),
    os.path.join(HOME, ".cache/huggingface/token"),
    os.path.join(HOME, ".cache/huggingface/stored_tokens"),
    "*.photoslibrary",
]

# Top-level home folders whose *own* directory must never be deleted
# (we still allow deleting regenerable children inside them, e.g. node_modules).
PROTECTED_ROOTS = {
    os.path.join(HOME, name)
    for name in (
        "Documents", "Desktop", "Downloads", "Pictures", "Movies",
        "Music", "Library", "Applications", "Public", "Developer",
    )
}


def _within_home(path: str) -> bool:
    real = os.path.realpath(path)
    return real == HOME or real.startswith(HOME + os.sep)


def inside_package(path: str) -> bool:
    """True if any folder above `path` is a macOS package. A file inside a
    Photos library, an app or a Final Cut library is that app's data."""
    parts = os.path.realpath(path).split(os.sep)
    return any(is_package_at(os.sep.join(parts[:i])) for i in range(2, len(parts)))


def is_safe_to_trash(path: str) -> tuple[bool, str]:
    """Deterministic veto. Returns (allowed, reason_if_blocked)."""
    real = os.path.realpath(path)

    if not os.path.exists(path):
        return False, "path no longer exists"
    if not _within_home(path):
        return False, "outside your home directory"
    if real == HOME:
        return False, "this is your home directory"
    if real in PROTECTED_ROOTS:
        return False, "protected top-level folder"
    if is_package_at(real) or inside_package(real):
        return False, "inside a macOS package (library, app or bundle)"
    for glob in PROTECTED_GLOBS:
        if fnmatch(real, glob) or fnmatch(path, glob):
            return False, "protected system/app data"
    if ignore.is_ignored(path) or ignore.is_ignored(real):
        return False, "you excluded it"
    if ignore.holds(path):
        return False, "holds something you excluded"
    return True, ""


# ---- iCloud Drive ----
# With "Desktop & Documents Folders" on, ~/Desktop and ~/Documents are iCloud
# Drive folders that live at their usual paths. macOS marks such a folder (and
# any other File Provider folder: Dropbox, OneDrive, …) with this attribute.
# Removing something inside one removes it from every device, and moving a big
# folder to the Trash can wait minutes, or forever, on the sync service.
_FILE_PROVIDER_XATTR = b"com.apple.file-provider-domain-id"
_synced_dirs: dict[str, bool] = {}


def _has_file_provider_xattr(folder: str) -> bool:
    """True if `folder` carries the File Provider attribute (macOS only)."""
    return xattrs.has(folder, _FILE_PROVIDER_XATTR)


def in_synced_folder(path: str) -> bool:
    """True if `path` is inside a folder that iCloud Drive (or another File
    Provider app) syncs. Checks the path's folders up to, not including, home."""
    real = os.path.realpath(path).rstrip(os.sep)
    folder = os.path.dirname(real) if not os.path.isdir(real) else real
    seen = []
    while folder.startswith(HOME + os.sep):
        if folder in _synced_dirs:
            found = _synced_dirs[folder]
            break
        seen.append(folder)
        if _has_file_provider_xattr(folder):
            found = True
            break
        folder = os.path.dirname(folder)
    else:
        found = False
    for f in seen:
        _synced_dirs[f] = found
    return found


def git_risk(path: str) -> str | None:
    """If path is (or contains) a git repo with work not on a remote, describe
    the risk. Returns None when there's nothing to lose."""
    git_dir = path if os.path.basename(path) == ".git" else os.path.join(path, ".git")
    repo = os.path.dirname(git_dir) if os.path.basename(path) == ".git" else path
    if not os.path.lexists(git_dir):
        return None
    # A linked worktree has a file there. Its commits are in the main project;
    # what isn't committed is only here.
    linked = not os.path.isdir(git_dir)
    if not tools.developer_tool("git"):
        return "could not verify git state"
    # Never let git block on a credential/terminal prompt, and don't take locks.
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
    unsure = "could not verify git state — check manually before deleting"

    def ask(*args: str) -> str:
        # check=True: a git that failed also prints nothing, and that must
        # never read as "nothing to lose".
        with icloud.no_downloads():
            return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                                  timeout=8, env=env, check=True).stdout.strip()
    try:
        unpushed = "" if linked else ask("rev-list", "--branches", "--not", "--remotes")
        stashed = "" if linked else ask("stash", "list")
        dirty = ask("status", "--short", "--untracked-files=no")
    except Exception:
        return unsure

    parts = []
    if unpushed:
        n = len(unpushed.splitlines())
        parts.append(f"{n} commit{'' if n == 1 else 's'} not pushed to any remote")
    if dirty:
        n = len(dirty.splitlines())
        parts.append(f"{n} uncommitted change{'' if n == 1 else 's'}")
    if stashed:
        n = len(stashed.splitlines())
        parts.append(f"{n} stash{'' if n == 1 else 'es'}")
    return "; ".join(parts) if parts else None


def repo_at_risk(path: str) -> tuple[str, str] | None:
    """The first Git project anywhere in `path` with work that's nowhere else,
    and what that is. git_risk() only looks at the folder itself."""
    if not os.path.isdir(path) or os.path.islink(path):
        return None
    for folder, dirs, files in os.walk(path):
        if ".git" in dirs or ".git" in files:
            if risk := git_risk(folder):
                return folder, risk
            dirs[:] = [d for d in dirs if d != ".git"]
        elif "HEAD" in files and {"objects", "refs"} <= set(dirs):
            dirs[:] = []        # a repository without a folder of its files
            if risk := _only_here(folder):
                return folder, risk
    return None


def _only_here(bare: str) -> str | None:
    if not tools.developer_tool("git"):
        return "could not verify git state"
    try:
        with icloud.no_downloads():
            found = subprocess.run(
                ["git", "-C", bare, "rev-list", "--count", "--branches", "--not", "--remotes"],
                capture_output=True, text=True, timeout=8, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "could not verify git state"
    return None if found == "0" else "commits that may be nowhere else"


def _in_a_repo(folder: str) -> bool:
    """True if `folder` or any folder above it holds a .git."""
    while True:
        if os.path.lexists(os.path.join(folder, ".git")):
            return True
        parent = os.path.dirname(folder)
        if parent == folder:
            return False
        folder = parent


# tracked_file_count's answer when there's a repo but git couldn't read it.
# Not 0: "couldn't tell" must never pass for "git tracks nothing here".
CANT_TELL = -1


def tracked_file_count(path: str, timeout: float = 8.0) -> int:
    """How many files under `path` the surrounding git repo tracks, or
    CANT_TELL when there is a repo but git failed or took too long.

    git_risk() only notices a .git *inside* a folder. A committed build/ or
    dist/ folder has none, yet its files are source, not output — so ask the
    repo around it. Returns 0 outside a repo."""
    real = os.path.realpath(path).rstrip(os.sep)
    parent, name = os.path.split(real)
    if not _in_a_repo(parent):
        return 0
    if not tools.developer_tool("git"):
        return CANT_TELL
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
    try:
        with icloud.no_downloads():
            result = subprocess.run(["git", "-C", parent, "ls-files", "-z", "--", name],
                                    capture_output=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return CANT_TELL
    if result.returncode != 0:
        return CANT_TELL
    return result.stdout.count(b"\0")


def trash(path: str) -> str:
    """Reversible delete. Returns where it landed in the Trash ("" if macOS
    didn't say). Raises on failure so the caller can report it.

    On macOS this uses the system's own FileManager.trashItem (as Finder-era
    apps do today); send2trash is the fallback, and the only way elsewhere.
    Where macOS refuses, send2trash's older route sometimes still works (it
    has on iCloud Drive), so it gets a turn before the error is reported."""
    from send2trash import send2trash

    from . import mactrash
    try:
        return mactrash.trash(path)
    except mactrash.Unavailable:
        pass
    except OSError as native:
        try:
            send2trash(path)
        except Exception:
            raise native from None
        return _find_in_trash(path)
    send2trash(path)
    return _find_in_trash(path)


def _find_in_trash(path: str) -> str:
    """Where send2trash put `path`: ~/.Trash/<name>, or <name> plus a number
    when the name was taken. The newest match wins."""
    trash_dir = os.path.join(os.path.expanduser("~"), ".Trash")
    stem, ext = os.path.splitext(os.path.basename(path.rstrip(os.sep)))
    try:
        names = [n for n in os.listdir(trash_dir) if n.startswith(stem)
                 and n.endswith(ext)]
    except OSError:
        return ""
    found = [os.path.join(trash_dir, n) for n in names]
    return max(found, key=lambda p: os.lstat(p).st_mtime, default="")


def remove_regenerable(path: str) -> None:
    """Permanently delete a cache that rebuilds itself.

    Only for items whose SAFE tier came from the built-in list (never from the
    AI), and only after is_safe_to_trash() said yes. Raises on failure so the
    caller can report it."""
    delete(path)


def delete(path: str) -> None:
    """Delete a file, link or folder for good. Some tools keep their own folders
    read-only (virtualenv's and Go's caches do), which stops even their owner
    from emptying them, so those are made writable first."""
    if not stat.S_ISDIR(os.lstat(path).st_mode):
        os.remove(path)  # a file, or a symlink (removes the link, not its target)
        return
    try:
        shutil.rmtree(path)
    except PermissionError:
        if not _unlock(path):
            raise
        shutil.rmtree(path)


def _unlock(path: str) -> bool:
    """Make your own read-only folders in `path` writable. Links are never
    followed, and other people's folders are left as they are."""
    changed, todo = False, [path]
    while todo:
        folder = todo.pop()
        try:
            st = os.lstat(folder)
            if not stat.S_ISDIR(st.st_mode):
                continue
            if st.st_uid == os.getuid() and st.st_mode & 0o700 != 0o700:
                os.chmod(folder, stat.S_IMODE(st.st_mode) | 0o700)
                changed = True
            with os.scandir(folder) as it:
                todo += [e.path for e in it if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
    return changed


def _home_is_real() -> bool:
    import pwd
    try:
        real = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return False
    return os.path.realpath(os.path.expanduser("~")) == os.path.realpath(real)


def empty_trash(timeout: float = 900) -> tuple[bool, str]:
    """macOS only: empty the Trash through Finder, like Finder > Empty Trash.
    The first time, macOS asks whether your terminal may control Finder.
    Returns (succeeded, error message)."""
    if sys.platform != "darwin":
        return False, "emptying the Trash is only supported on macOS"
    if not _home_is_real():
        # Finder empties the account's own Trash, not the one under $HOME that
        # epura measured and moved things into.
        return False, "HOME isn't your account's home folder, so Finder would empty a different Trash"
    try:
        result = subprocess.run(
            ["osascript", "-e", 'tell application "Finder" to empty trash'],
            capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    return result.returncode == 0, result.stderr.strip()
