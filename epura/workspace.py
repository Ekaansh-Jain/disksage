"""Native app plans. Only a freshly enumerated, explicitly reviewed action can run."""

from __future__ import annotations

import errno
import hashlib
import itertools
import json
import os
import shutil
import threading
import time
from argparse import Namespace
from contextlib import contextmanager
from dataclasses import asdict
from functools import partial
from pathlib import Path

from . import (
    agents,
    apps,
    automatic,
    classify,
    cli,
    commands,
    compress,
    config,
    desktop,
    devtools,
    downloads,
    grew,
    history,
    ignore,
    kinds,
    leftovers,
    llm,
    macapps,
    models,
    need,
    offload,
    packages,
    park,
    projects,
    rules,
    safety,
    scan,
    space,
    tools,
    watch,
)
from . import keep as safekeeping
from .classify import human, tilde

SNAPSHOT_EVERY = 6 * 3600


def stamp(path):
    return desktop.identity(path) if path and os.path.lexists(path) else ""


# Where installed languages and their tools live: something else runs on them.
TOOL_HOMES = (
    ".pyenv", ".nvm", ".rustup", ".rbenv", ".asdf", ".volta", ".fnm", ".sdkman", ".cargo/bin",
    ".local/bin", ".local/share/uv/python", ".local/share/uv/tools", ".local/share/mise",
    ".local/share/fnm", ".local/share/pipx", ".local/pipx",
)


def _touches(path, places):
    """True when `path` is one of these places, inside one, or holds one."""
    return any(path == p or path.startswith(p + os.sep)
               or p.startswith(path + os.sep) and os.path.lexists(p) for p in places)


# Asked to sort now, a file only has to have been quiet for this long (seconds).
BY_HAND = 30


def plainly(exc):
    """Why something couldn't be done, without error numbers or long paths."""
    if not isinstance(exc, OSError) or not exc.errno:
        return str(exc) or type(exc).__name__
    name = os.path.basename(os.fsdecode(exc.filename)) if exc.filename else ""
    about = f"“{name}” inside it" if name else "something inside it"
    if exc.errno in (errno.EACCES, errno.EPERM):
        return f"macOS doesn’t let Epura change {about}"
    if exc.errno == errno.ENOENT:
        return "It’s already gone"
    if exc.errno in (errno.EBUSY, errno.ENOTEMPTY, errno.ETXTBSY):
        return "An app is using it right now. Quit the app and try again."
    if exc.errno == errno.ENOSPC:
        return "The disk is too full to finish"
    return exc.strerror or str(exc)


class Plan:
    def __init__(self, request, emit=None):
        self.request = request
        self.emit = emit
        self.mode = request["mode"]
        self.root = os.path.realpath(request["root"]) if request.get("root") else ""
        if self.root and not os.path.isdir(self.root):
            raise ValueError("The selected folder is no longer available.")
        self.rows = {}
        self.actions = {}
        self.checks = {}
        self.summary = ""
        self.series = []
        self.run = history.Run(self.mode)
        self.records = {}
        self.selected = set(request.get("ids", []))
        # Before anything is removed only these are looked at again, not the
        # whole disk. The window names them; what they are is worked out here.
        self.only = set(request.get("paths", [])) or None if self.selected else None
        self.groups = []
        self.cloned = False
        self.live = False  # send rows as they're found, not all at the end
        self.titles = {}
        self.troubles = []  # what went wrong, said once it's over
        self.notice = ""  # something to say beside a list that's still good

    def add(
        self,
        title,
        detail="",
        size=0,
        path="",
        group="",
        action="",
        fn=None,
        *,
        extra="",
        blocked="",
        original="",
        also=None,
        **about,
    ):
        """List one thing. `also` is a second (action, fn) offered for it, as a
        separate reviewed operation; `about` only informs the window."""
        if blocked:
            action = ""
        # Do not trust a path or command supplied by the window. Match the complete
        # reviewed operation and the current filesystem identities on a new plan.
        key = [self.mode, title, path, group, action, original, extra]
        if action:
            key.extend([stamp(path), stamp(original)])
        token = self.token(key)
        row = self.rows[token] = dict(
            id=token,
            name=title,
            detail=detail,
            size=size,
            path=path,
            group=group,
            action=action,
            blocked=blocked,
            original=original,
            **dict(direct="", safe=False, step="", when=0.0, part=0, tag="", parent="") | about,
        )
        if action and fn:
            self.actions[token] = fn
            self.checks[token] = (path, original, key[-2:])
            if also:
                key[4] = also[0]
                row["direct"] = second = self.token(key)
                self.actions[second] = also[1]
                self.checks[second] = self.checks[token]
                self.titles[second] = title
        self.titles[token] = title
        if self.emit and self.live:
            self.emit({"row": row})
        return token

    @staticmethod
    def token(key):
        return hashlib.sha256(json.dumps(key).encode()).hexdigest()

    @contextmanager
    def reporting(self, progress):
        """Send running counts to the window while a scan works."""
        if not self.emit:
            yield
            return
        done = threading.Event()

        def tell():
            while not done.wait(0.15):
                self.emit({"progress": {"files": progress.files, "bytes": progress.bytes}})

        thread = threading.Thread(target=tell, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()

    def step(self, note, done, of):
        if self.emit:
            self.emit({"progress": {"note": note, "done": done, "of": of}})

    def apply(self):
        if self.request.get("confirm") != "yes" or not self.selected:
            raise ValueError("Review and confirm a selection first.")
        gone = self.selected - self.actions.keys()
        if gone == self.selected:
            raise ValueError("The selection changed since review. Refresh and review it again.")
        if self.mode == "downloads":
            chosen = [f for token, f in self.groups if token in self.selected]
            if downloads.last_copies(chosen, [f for _, f in self.groups]):
                raise ValueError("You selected every copy. Keep one copy of each file.")
        before = cli._free_bytes()
        messages = self.troubles
        notes = []
        finished = []
        if gone:
            messages.append(f"{len(gone)} item{'s' if len(gone) != 1 else ''} moved or changed "
                            "since you looked, so nothing was done to "
                            f"{'them' if len(gone) != 1 else 'it'}.")
        together = self.mode in ("sort", "unsort", "sorting")
        try:
            if together:
                self.sort_together(finished, messages)
            for token, fn in self.actions.items():
                if together or token not in self.selected:
                    continue
                try:
                    path, original, stamps = self.checks[token]
                    if [stamp(path), stamp(original)] != stamps:
                        raise ValueError("Changed during cleanup")
                    note = fn()
                    if note:
                        notes.append(str(note))
                    finished.append(token)
                except Exception as exc:
                    messages.append(f"{self.titles[token]} — {plainly(exc)}")
                self.step(self.titles[token], len(finished), len(self.selected))
        finally:
            cli._invalidate_scan()
        delta = cli._free_bytes() - before
        result = f"Completed {len(finished)} of {len(self.selected)}."
        if delta > 0 and self.mode not in {
            "setup",
            "ignore",
            "reminders",
            "sort",
            "unsort",
            "sorting",
            "rule",
            "automatic",
            "history",
            "restore",
            "memory",
            "agents",
            "keeping",
        }:
            result += f" Free space increased by {human(delta)}."
        return {
            "result": "\n".join([result, *notes, *messages]),
            "done": finished,
            "problems": messages,
            "notes": notes,
            "freed": max(0, delta),
        }

    def remove(self, item, permanent=False, project=None):
        path = item.path
        reason = desktop.blocked(item, set())
        if reason:
            raise ValueError(reason)
        if project:
            ok, why = projects.remote_has(path, project.git)
            if not ok:
                raise ValueError(why)
        elif safety.git_risk(path) or safety.tracked_file_count(path):
            raise ValueError("Git data here needs review.")
        elif item.tier == "review" and (found := safety.repo_at_risk(path)):
            raise ValueError(f"The Git project “{os.path.basename(found[0])}” in it has work "
                             f"that’s only here: {found[1]}")
        if permanent:
            if not cli._deletes_directly(item):
                raise ValueError("Only verified caches can be deleted directly.")
            safety.remove_regenerable(path)
            self.run.record("deleted", path, item.size, item.label)
        else:
            dest = safety.trash(path)
            self.run.record(
                "archived" if project else "trashed",
                path,
                item.size,
                item.label,
                trash_path=dest or "",
                remote=project.git.remote if project else "",
                branch=project.git.branch if project else "",
            )

    def file(
        self, item, group, detail="", *, permanent=False, project=None, nested=None, blocked="",
        **about
    ):
        path = item.path
        name = item.label or Path(path).name
        if item.kind != "dir" or item.source == "unknown":
            name = os.path.basename(path)
        elif group in ("Projects", "Project build files", "Build files"):
            name = f"{Path(path).parent.name} / {Path(path).name}"
        action = "Archive" if project else "Delete permanently" if permanent else "Move to Trash"
        return self.add(
            name,
            detail or item.why,
            item.size,
            path,
            group,
            action,
            partial(self.remove, item, permanent, project),
            blocked=blocked or desktop.blocked(item, nested or set()),
            original=item.original,
            # Not the size: caches grow by the minute. The identity and what
            # epura knows about the item must still match.
            extra=[item.tier, [project.git.head, project.git.remote] if project else ""],
            **about,
        )

    def cleanup(self):
        """The window's one list of what can go, each thing under one heading."""
        progress = scan.ScanProgress()
        with self.reporting(progress):
            trouble = []
            items, count = desktop.findings(self.request, progress, self.only, trouble)
        if trouble:
            why = trouble[0].replace("check it with `epura setup`", "check it in Settings › AI")
            self.notice = f"The unknown folders have no names from AI: {why}."
        stores = cli._model_stores()
        nested = {str(p) for i in items for p in Path(i.path).parents}
        self.summary = f"{count:,} files scanned"
        for item in sorted(items, key=lambda i: -i.size):
            also = None
            if cli._deletes_directly(item):
                also = ("Delete permanently", partial(self.remove, item, True))
            self.file(
                item,
                desktop.section(item, stores),
                nested=nested,
                also=also,
                safe=cli._default_checked(item),
                step=need.step_of(item, stores, cli.REBUILDABLE, cli._is_stale) or "",
                when=item.touched,
            )

    def item(self):
        """One file or folder picked on the disk map. It's nobody's suggestion, so
        this is stricter than Clean Up: nothing apps, tools or Git still need."""
        path = str(self.request.get("value", "")).rstrip("/")
        if not path.startswith("/") or not os.path.lexists(path):
            return
        folder = os.path.isdir(path)
        item = scan.Item(path, int(self.request.get("size", 0)), "dir" if folder else "file",
                         source="unknown")
        owner = classify._owner(path)
        if owner and leftovers.running().uses(owner):
            item.in_use = owner
        real = os.path.realpath(path)
        above, name = os.path.split(real)
        if path.lower().endswith(".app"):
            blocked = ("Remove apps in Apps, so what they keep goes too"
                       if os.path.dirname(path) in apps.FOLDERS
                       else "Epura only removes apps from the Applications folders. Use Finder")
        elif _touches(real, [os.path.join(safety.HOME, ".Trash")]):
            blocked = "It’s in the Trash already"
        elif _touches(real, [os.path.realpath(history.STATE_DIR)]):
            blocked = "Epura keeps its history here"
        elif above == os.path.join(safety.HOME, "Library"):
            blocked = "macOS and your apps need this folder. Look inside it instead"
        elif above == safety.HOME and name.startswith("."):
            blocked = "Tools keep their settings here. Look inside it instead"
        elif _touches(real, [os.path.join(safety.HOME, p) for p in TOOL_HOMES]):
            blocked = "Your tools run from here. Clean Up lists the old versions that can go"
        elif ".git" in real.split(os.sep):
            blocked = "It’s part of a Git project"
        else:
            blocked = desktop.blocked(item, set())
            if not blocked and safety.tracked_file_count(path):
                blocked = "Git tracks files in it. You can archive it in Projects"
            if not blocked and (found := safety.repo_at_risk(path)):
                blocked = f"The Git project “{os.path.basename(found[0])}” has work that’s only here: {found[1]}"
        self.file(item, "Disk Map", blocked=blocked)

    def manage(self):
        """Projects with what can be done to each, measured once."""
        roots = [self.root] if self.root else None
        looked = projects.survey(roots, self.request.get("places", ()))
        kept = set(projects.kept_envs())
        paths, envs = looked.projects, looked.envs
        for place in looked.closed:
            self.add(os.path.basename(place), path=place, group="Closed")
        if self.only is not None:
            envs = [e for e in envs if e in self.only]
            paths = [p for p in paths if any(o == p or o.startswith(p + "/") for o in self.only)]
        count = itertools.count(1)
        outside = {}
        found = projects.measure(
            paths, on_done=lambda p: self.step(p.name, next(count), len(paths))
        )
        for project in found:
            self.add(
                project.name,
                commands._git_cell(project),
                project.size,
                project.path,
                "Project",
                blocked=project.look_only,
                part=project.rebuildable_bytes,
                when=project.touched,
                tag="icloud" if safety.in_synced_folder(project.path) else "",
            )
            if data := projects.app_data(project.path):
                if data not in outside:
                    outside[data] = scan.dir_size(data)
                self.add(tilde(data), size=outside[data], path=data, group="App data",
                         parent=project.path, extra=project.path)
            for item in commands._project_items(project):
                kind = (
                    "node"
                    if os.path.basename(item.path) == "node_modules"
                    else "python"
                    if kinds.is_env(item.path)
                    else "build"
                )
                self.file(
                    item, "Build files", parent=project.path, when=project.touched, tag=kind
                )
            if project.archivable:
                self.file(
                    scan.Item(project.path, project.size, label=project.name),
                    "Archive",
                    "Verify the remote, then move to the Trash",
                    project=project,
                    parent=project.path,
                )

        for env in envs:
            about = projects.Project(
                env, rebuildable=[(env, scan.dir_size(env))], touched=projects.env_last_used(env)
            )
            for item in commands._project_items(about):
                self.file(
                    item, "Build files", parent=about.path, when=about.touched, tag="python",
                    blocked="" if env in kept else projects.look_only(env),
                )

    def overview(self):
        items, count = desktop.findings(self.request)
        stores = cli._model_stores()
        nested = {str(p) for i in items for p in Path(i.path).parents}
        self.summary = f"{count:,} files scanned"
        if self.mode == "need":
            target = need.parse_size(self.request.get("value", ""))
            free = cli._free_bytes()
            eligible = [i for i in items if not desktop.blocked(i, nested)]
            trash = space.trash_info().size or 0
            plan = need.make_plan(
                eligible, target, free, trash, stores, cli.REBUILDABLE, cli._is_stale
            )
            self.summary = (
                f"{human(free)} available · {human(plan.gap)} needed · "
                f"{human(plan.planned)} in this plan after emptying Trash"
            )
            if trash and plan.gap:
                self.summary += (
                    f"\nIncludes {human(trash)} already in Trash. Empty it separately in History."
                )
            if not plan.reaches:
                self.summary += f"\nThis plan falls short by {human(plan.gap - plan.planned)}."
            for step in plan.steps:
                for it in step.items:
                    self.file(it, step.title, step.cost + " · " + it.why)
            return
        for item in sorted(items, key=lambda i: -i.size):
            direct = self.mode == "clean" and cli._deletes_directly(item)
            self.file(item, desktop.category(item, stores), nested=nested, permanent=direct)

    def run_tool(self, tool, size):
        ok, message = tools.run(tool)
        if not ok:
            raise ValueError(message or "Command failed")
        self.run.record("ran", tool.display, size, tool.tool)

    def developer(self):
        if self.mode == "tools":
            for command in tools.available():
                self.add(
                    command.display,
                    command.removes,
                    group=command.tool,
                    action="Run cleanup",
                    fn=partial(self.run_tool, command, 0),
                )
            return
        items = devtools.docker_items() if self.mode == "docker" else devtools.xcode_items()
        if items is None:
            self.summary = "Docker is unavailable. Start Docker Desktop or Colima and refresh."
            return
        for it in items:
            if it.kind == "command":
                cmd = tools.NativeCleanup(it.command[0], it.command, it.why)
                self.add(
                    it.label,
                    it.why + "\n" + cmd.display,
                    it.size,
                    "",
                    it.label.split()[0],
                    "Remove permanently",
                    partial(self.run_tool, cmd, it.size),
                    extra=[cmd.command, it.size],
                )
            else:
                self.file(it, "Xcode")

    def clone(self, keep, copy, size):
        if (
            not safety.is_safe_to_trash(copy.path)[0]
            or safety.in_synced_folder(copy.path)
            or ignore.is_ignored(copy.path)
        ):
            raise ValueError("Protected or synced file")
        if not models.replace_with_clone(keep.path, copy.path):
            raise ValueError("Files changed or cannot be cloned on this volume")
        self.run.record("cloned", copy.path, size, "APFS clone")
        if self.mode == "dedupe":
            models.record_clone(self.records, keep.path, copy.path)
            self.cloned = True

    def library(self):
        """Each AI model once, however many files it has. One that has a folder to
        itself can go to the Trash; the rest need the app that keeps them."""
        dirs = {k: os.path.realpath(v) for k, v in models.model_dirs().items()}
        found, mixed = {}, set()
        for f in models.all_model_files(cli.MB):
            for name in f.names[:1] or ("Not used by any model",):
                found.setdefault((f.store, name), []).append(f)
        for (store, name), files in found.items():
            if sum(f.on_disk for f in files) < 50 * cli.MB:
                continue  # a tokenizer somebody looked at, not a model
            home, path, why = dirs[store], "", ""
            if store == "ollama":
                why = f"Ollama shares files between models. Remove it with: ollama rm {name}"
            else:
                inside = os.path.relpath(files[0].path, home).split(os.sep)
                own = inside[:1] if store == "huggingface" else inside[:-1]
                # Hugging Face can keep every model's files in one shared
                # folder, hub/blobs. Only a folder named for this model is its own.
                named = store == "lmstudio" or own[0].endswith("--" + name.replace("/", "--"))
                if own and own[0] != os.pardir and named:
                    path = os.path.join(home, *own)
                if not path or any(
                    len(f.names) > 1 or not f.path.startswith(path + os.sep) for f in files
                ):
                    path, why = "", (
                        "Its files are in a folder it shares with other models, "
                        "so it can’t be removed on its own."
                    )
            size = sum(f.on_disk for f in files)
            title = name.split("/")[-1]
            detail = files[0].file_name if len(files) == 1 else f"{len(files)} files"
            if why:
                mixed.add(store)
                self.add(
                    title, detail, size, files[0].path, models.STORE_NAMES[store], blocked=why
                )
            else:
                item = scan.Item(path, size, label=title, why=detail or name)
                self.file(item, models.STORE_NAMES[store])
        for store in sorted(mixed):
            # Not one by one, then, but all of them at once.
            name = models.STORE_NAMES[store]
            self.file(scan.Item(dirs[store], scan.dir_size(dirs[store]), label=f"All {name} models",
                                why="You’d download them again"), name, tag="store")
        for k in models.keepers(owners=projects.find_projects()):
            self.add(
                k.name,
                f"{k.files} model file{'' if k.files == 1 else 's'}",
                k.size,
                k.path,
                "Other apps" if k.is_app else "Your folders",
                blocked=(
                    f"{k.name} keeps these for itself and may need them, so remove them from there."
                    if k.is_app
                    else "Epura can’t tell whether you could download these again. Open the "
                    "folder to decide."
                ),
            )

    def duplicates(self):
        if self.mode == "packages":
            envs = packages.environments([self.root] if self.root else None)
            groups = packages.plan(packages.package_files(envs))
            pairs = [(g.keep, c, c.private, Path(c.path).name) for g in groups for c in g.copies]
        else:
            files, plan, self.records = cli._duplicate_plan(
                self.request.get("duplicate", 50) * cli.MB
            )
            if self.mode == "models":
                copies = {c.path for _, _, todo, _ in plan for c in todo}
                for f in files:
                    self.add(
                        f.title,
                        "Duplicate" if f.path in copies else "Local model",
                        f.on_disk,
                        f.path,
                        models.STORE_NAMES[f.store],
                    )
                return
            pairs = [(k, c, c.on_disk, c.title) for k, _, todo, _ in plan for c in todo]
        self.summary = (
            "APFS shares identical bytes. Each app keeps its own file at the same path."
            if pairs
            else "No unshared copies found."
        )
        for keep, copy, size, name in pairs:
            if ignore.is_ignored(copy.path) or ignore.is_ignored(keep.path):
                continue
            self.add(
                name,
                "Share storage with " + tilde(keep.path),
                size,
                copy.path,
                "Duplicate",
                "Create APFS clone",
                partial(self.clone, keep, copy, size),
                original=keep.path,
                blocked="Synced folder" if safety.in_synced_folder(copy.path) else "",
            )

    def compress_one(self, place, undo):
        if not undo and compress.free_space() < compress.MIN_FREE:
            raise ValueError(f"Requires {human(compress.MIN_FREE)} free")
        skips = compress.app_skips(place, compress.running_apps())
        result = compress.compress(place.path, skips, undo=undo)
        self.run.record("expanded" if undo else "compressed", place.path, result.saved, place.label)
        if result.errors:
            if not result.files:
                raise ValueError("; ".join(result.errors[:3]))
            self.troubles.append(f"{place.label} — {len(result.errors)} "
                                 f"folder{'' if len(result.errors) == 1 else 's'} stayed as "
                                 f"they were: {'; '.join(result.errors[:3])}")
        return (f"{result.files:,} file{'' if result.files == 1 else 's'} · "
                f"{human(abs(result.saved))} {'added' if undo else 'saved'}")

    def compression(self):
        undo = self.mode == "expand"
        if undo and not self.root:
            self.summary = "Choose a folder to store its compressed files plain again."
            return
        if self.root and (reason := compress.refuse(self.root)):
            raise ValueError(reason)
        places = commands._compress_places(Namespace(paths=[self.root] if self.root else []))
        if self.only is not None:
            places = [p for p in places if p.path in self.only]
        self.live = True
        running = compress.running_apps()
        self.summary = (
            "Storing files plain again uses more space."
            if undo
            else "Estimated savings from a sample. Time Machine will back these files up again."
        )
        if not places:
            self.summary = (
                "No eligible folders found. Choose a tool or application folder to measure."
            )
        for n, pl in enumerate(places):
            self.step(pl.label, n, len(places))
            if not undo and self.only is None:
                compress.measure(pl, compress.app_skips(pl, running))
            detail = "Unpack files in place" if undo else f"{human(pl.bytes)} measured"
            if pl.skipped:
                detail += " · Skipping " + ", ".join(pl.skipped)
            self.add(
                pl.label,
                detail,
                pl.saving,
                pl.path,
                "Folder",
                "Expand" if undo else "Compress",
                partial(self.compress_one, pl, undo),
                blocked="" if undo or pl.saving or self.only is not None else "Nothing to save here",
                part=pl.bytes,
            )

    def project_list(self):
        if self.mode == "restore":
            seen = set()
            for e in reversed(history.entries()):
                if e.action == "archived" and e.path not in seen and not os.path.lexists(e.path):
                    seen.add(e.path)
                    self.add(
                        Path(e.path).name,
                        "Restore from Trash or clone the recorded Git remote",
                        e.bytes,
                        e.path,
                        "Archived",
                        "Restore",
                        partial(self.restore, e),
                        extra=e.run,
                    )
            return
        paths = projects.find_projects([self.root] if self.root else None)
        for project in projects.measure(paths):
            note = f"{commands._git_cell(project)} · {human(project.rebuildable_bytes)} rebuildable"
            if project.touched:
                note += " · " + cli._ago(project.touched)
            if self.mode == "projects":
                self.add(project.name, note, project.size, project.path, "Project")
            elif self.mode == "slim":
                for item in commands._project_items(project):
                    self.file(item, "Projects")
            elif project.archivable:
                self.file(
                    scan.Item(project.path, project.size, label=project.name),
                    "Archive",
                    note + " · Verify remote and move to Trash",
                    project=project,
                )

    def restore(self, entry):
        if os.path.lexists(entry.path):
            raise ValueError("Path already occupied")
        if entry.in_trash():
            history.restore(entry, self.run)
        elif entry.action == "archived" and entry.remote:
            ok, message = projects.clone_back(entry.remote, entry.path, entry.branch)
            if not ok:
                raise ValueError(message)
            self.run.record("restored", entry.path, 0, entry.label)
        else:
            raise ValueError("No longer in Trash")

    def timeline(self):
        runs = history.runs()
        plain = {}      # when each compressed folder was last stored plain again
        for e in (e for run in runs for e in run.items if e.action == "expanded"):
            plain[e.path] = max(e.time, plain.get(e.path, 0))
        for run in runs:
            undoable = run.can_undo()
            back = run.restored()
            taken = {e.path for e in run.items if e.action != "restored"}
            for n, e in enumerate(run.items):
                if e.action == "restored" and e.path in taken:
                    continue  # said on the item itself, as "undone"
                name = Path(e.path).name
                # "npm cache" says more than "_cacache"; a file's own name says it all.
                known = e.label and ("/Library/" in e.path or not Path(e.path).suffix)
                if e.action == "ran":
                    name = e.path
                elif name in cli.REBUILDABLE or name in kinds.MADE:
                    name = f"{Path(e.path).parent.name} / {name}"
                elif name.endswith(".app"):
                    name = name[:-4]
                elif known and e.command != "downloads":
                    name = e.label
                self.add(
                    name,
                    "" if e.action == "ran" else tilde(e.path),
                    abs(e.bytes),
                    e.path,
                    commands._when(e.time),
                    "Put back" if e in undoable else "",
                    partial(self.restore, e),
                    extra=[e.run, n, stamp(e.trash_path)],
                    when=e.time,
                    tag=e.run,
                    step="undone" if e.path in back and e.action != "restored"
                    else "plain" if e.action == "compressed" and e.time < plain.get(e.path, 0)
                    else e.action,
                    # Still taking up space, whatever History calls it.
                    part=abs(e.bytes) if e.in_trash() else 0,
                )

    def download_list(self):
        root = self.root or downloads.DOWNLOADS
        if self.mode in ("unsort", "sorting"):
            return self.sorted_files(root if self.mode == "sorting" else None)
        files, folders = downloads.scan(root)
        files = [f for f in files if not ignore.is_ignored(f.path)]
        self.summary = f"{len(files)} files · {folders} folders left alone"
        if self.mode == "sort":
            moves = downloads.plan_sort(files, root, quiet=BY_HAND)
            for src, dst in moves:
                self.add(
                    Path(src).name,
                    "Move to " + tilde(dst),
                    path=src,
                    group=Path(dst).parent.name,
                    action="Organize",
                    fn=partial(downloads.apply_sort, src, dst, root, self.run.id),
                    extra=dst,
                )
        else:
            for f in files:
                item = scan.Item(f.path, f.on_disk, kind="file", label=f.kind, original=f.original)
                token = self.file(
                    item, f.kind, cli._download_note(f), when=f.last_seen, tag=f.group, safe=f.ticked,
                    # No record of opening isn't "never opened": say which it is.
                    step="opened" if f.opened else "",
                )
                self.groups.append((token, f))

    def sort_together(self, finished, messages):
        """Sort files, or put them back, in one go: the log that makes it
        undoable is written once, not once for every file."""
        todo = {}
        for token, fn in self.actions.items():
            if token not in self.selected:
                continue
            path, original, stamps = self.checks[token]
            if [stamp(path), stamp(original)] != stamps:
                messages.append(f"{self.titles[token]} — Changed during cleanup")
            else:
                todo[token] = fn.args
        steps = itertools.count(1)

        def step(name):
            self.step(name, next(steps), len(self.selected))

        if self.mode == "sort":
            moves, problems = {}, []
            root, batch = next(iter(todo.values()), (0, 0, "", ""))[2:]
            for token, (src, dst, *_) in todo.items():
                if os.path.islink(os.path.dirname(dst)) or ignore.is_ignored(src):
                    messages.append(f"{self.titles[token]} — Ignored file or linked destination")
                else:
                    moves[token] = (src, dst)
            if not moves:
                return
            done = set(downloads.apply_sort(
                list(moves.values()), root, batch=batch, problems=problems, step=step))
            why = dict(p.split(": ", 1) for p in problems)
            for token, move in moves.items():
                if move in done:
                    finished.append(token)
                else:
                    reason = why.get(os.path.basename(move[0]), "Another file is there now")
                    messages.append(f"{self.titles[token]} — {reason}")
            return
        always = automatic.load().sort
        for keep in (False, True):
            part = {t: a for t, a in todo.items() if (a[0].auto or always) == keep}
            if part:
                root = next(iter(part.values()))[1]
                downloads.put_back({m.dst for m, _ in part.values()}, root, remember=keep,
                                   step=step)
        for token, (move, _) in todo.items():
            if os.path.lexists(move.dst):
                messages.append(f"{self.titles[token]} — macOS wouldn’t move it back")
            else:
                finished.append(token)

    def sorted_files(self, root):
        """Every file epura sorted, newest first, each with its way back."""
        for move in downloads.sorted_moves(root):
            self.add(
                Path(move.dst).name,
                "From " + tilde(os.path.dirname(move.src)),
                scan.size_on_disk(os.lstat(move.dst)) if move.here else 0,
                move.dst,
                os.path.relpath(os.path.dirname(move.dst), root or os.path.dirname(move.src)),
                "Put back",
                partial(downloads.put_back, move, root),
                extra=[move.src, move.when],
                blocked="" if move.here else "You’ve moved or deleted it since",
                when=move.when,
                tag=move.batch,
                step="auto" if move.auto else "hand",
            )
        if self.mode == "sorting" and not self.selected:
            self.sorting_rules(root)

    def sorting_rules(self, root):
        """The rules, and what each folder has in it."""
        book = rules.load()
        files, folders = downloads.collect(root)
        files = [f for f in files if not ignore.is_ignored(f.path)]
        plan: dict[str, list[str]] = {}
        for src, dst in downloads.plan_sort(files, root, book=book, quiet=BY_HAND):
            plan.setdefault(os.path.dirname(dst), []).append(os.path.basename(src))
        now = time.time()
        busy = sum(downloads.still_arriving(f, now, BY_HAND) for f in files
                   if os.path.dirname(f.path) == root)
        loose = [f for f in files if os.path.dirname(f.path) == root]
        site, count = downloads.suggest(files, book)
        spots = {}
        for kind, name in downloads.SORT_FOLDERS.items():
            spots.setdefault(name, dict(folder=name, kind=kind, rules=[]))
        for rule in book.rules:
            spots.setdefault(rule.folder, dict(folder=rule.folder, kind="", rules=[]))[
                "rules"].append(asdict(rule))
        for spot in spots.values():
            path = rules.target(spot["folder"], root)
            spot["path"] = path
            spot["files"], spot["bytes"] = downloads._quick_count_one(path)
            coming = plan.get(path, [])
            spot["next"], spot["names"] = len(coming), coming[:100]
            spot["off"] = bool(spot["kind"]) and spot["kind"] in book.off
        self.summary = json.dumps(dict(
            spots=list(spots.values()), site=site, count=count, root=root,
            loose=len(loose), waiting=sum(map(len, plan.values())), arriving=busy,
            folders=folders,
            **asdict(automatic.view()),
        ))

    def rule_change(self):
        """Add, try out or remove one sorting rule."""
        ask, book = self.request, rules.load()
        what = ask.get("op", "")
        if what in ("try", "add"):
            rule = rules.checked(ask.get("by", ""), ask.get("value", ""),
                                 ask.get("folder", "") or "Folder")
            if what == "try":
                root = self.root or downloads.DOWNLOADS
                fits = [f for f in downloads.collect(root)[0] if rule.fits(f)]
                for f in sorted(fits, key=lambda f: -f.added):
                    self.add(f.name, f.origin, f.on_disk, f.path, f.kind, when=f.added)
                return
            if ask.get("folder", "").startswith("/") and not os.path.isdir(rule.folder):
                raise ValueError("That folder isn’t there any more.")
            old = str(ask.get("id", ""))
            same = [r for r in book.rules if r.id != old and (r.by, r.value) == (rule.by, rule.value)]
            if same:
                raise ValueError(f"A rule already sends these to {same[0].folder}.")
            if old and any(r.id == old for r in book.rules):
                rule.id = old
                book.rules = [rule if r.id == old else r for r in book.rules]
            else:
                rule.id = self.token([rule.by, rule.value, rule.folder])[:12]
                book.rules.append(rule)
            name = rule.folder
        elif what == "first":
            # The first rule that fits a file decides, so order is a choice.
            name = str(ask.get("id", ""))
            book.rules.sort(key=lambda r: r.id != name)
        elif what == "remove":
            name = str(ask.get("id", ""))
            book.rules = [r for r in book.rules if r.id != name]
        elif what in ("off", "on"):
            name = ask.get("value", "")
            if name not in downloads.SORT_FOLDERS:
                raise ValueError("Choose a kind of file.")
            book.off = [k for k in book.off if k != name] + ([name] if what == "off" else [])
        elif what == "no thanks":
            name = str(ask.get("value", ""))
            book.no_thanks = [*book.no_thanks, name][-200:]
        else:
            raise ValueError("Choose what to change.")
        self.add(name, action="Save", fn=partial(rules.save, book), extra=[what, asdict(book)])

    def care(self):
        """What Epura may do on its own: show it, change it, or do it now."""
        if self.mode == "automatic run":
            self.summary = json.dumps([asdict(n) for n in automatic.run()])
            return
        values = self.request.get("set")
        if values:
            self.add("Automatic", action="Save", fn=lambda: automatic.change(**values) and None,
                     extra=values)
        elif not self.selected:
            self.summary = json.dumps(asdict(automatic.view()))

    def applications(self):
        """Each app, then under it the app itself and what it keeps."""
        measure = None if self.only else automatic.measure
        failed = set()
        for app in apps.survey(measure, self.only):
            total = app.size + sum(p.size for p in app.pieces if p.counts)
            self.add(app.name, app.version, total, app.path, "App", blocked=app.blocked,
                     part=app.size, when=app.used, tag=app.cask, original=app.id)
            self.add(app.name, app.version, app.size, app.path, "The app", "Move to Trash",
                     partial(self.remove_app, app, failed), blocked=app.blocked, parent=app.path)
            self.app_pieces(app, app.path, failed)
            for path in app.walled:
                self.add(os.path.basename(path), size=0, path=path, group="Stays",
                         blocked="macOS keeps this private to the app", parent=app.path)
        found = None
        for bid, gone in automatic.state()["gone"].items():
            found = found or [apps.read(p) for p in apps.paths()]
            left = apps.left_behind(bid, gone["name"], gone["names"], automatic.measure, found)
            if left.pieces:
                self.add(gone["name"], "", sum(p.size for p in left.pieces), left.pieces[0].path,
                         "Left behind", when=gone["when"], original=bid)
                self.app_pieces(left, left.pieces[0].path, failed)

    def app_pieces(self, app, parent, failed):
        for piece in app.pieces:
            also = None
            if piece.kind == apps.CACHE:
                also = ("Delete permanently", partial(self.remove_piece, app, piece, failed, True))
            self.add(tilde(piece.path), size=piece.size, path=piece.path, group=piece.kind,
                     action="Move to Trash", fn=partial(self.remove_piece, app, piece, failed),
                     blocked=apps.piece_blocked(piece) or (
                         # Asked to remove it all the same, remove_piece says why not.
                         app.blocked if app.open and not self.selected else ""), parent=parent, also=also,
                     # Two apps can use one folder, and each lists it.
                     extra=parent, safe=piece.kind == apps.CACHE)

    def remove_app(self, app, failed):
        try:
            landed = apps.remove(app)
        except Exception:
            failed.add(app.path)
            raise
        self.run.record("trashed", app.path, app.size or automatic.measure([landed])[0]
                        if landed else 0, app.name, trash_path=landed or "")
        automatic.forget_app(app.id)

    def remove_piece(self, app, piece, failed, permanent=False):
        if app.path in failed:
            raise ValueError(f"Stayed, because {app.name} is still here")
        if why := apps.piece_blocked(piece):
            raise ValueError(why)
        if app.path and any(p.startswith(app.path) for p in compress.running_apps()):
            raise ValueError(f"{app.name} is open. Quit it first.")
        size = automatic.measure([piece.path])[0]
        label = f"{app.name or app.names[0]} · {piece.kind.lower()}"
        if permanent:
            safety.remove_regenerable(piece.path)
            self.run.record("deleted", piece.path, size, label)
        else:
            self.run.record("trashed", piece.path, size, label,
                            trash_path=safety.trash(piece.path) or "")

    def cloud(self):
        for f in sorted(offload.find(only=self.only), key=lambda f: -f.size):
            self.add(os.path.basename(f.path), tilde(os.path.dirname(f.path)), f.size, f.path,
                     "Also in iCloud", "Remove Download", partial(self.offload, f), when=f.opened)

    def offload(self, f):
        offload.evict(f.path)
        self.run.record("offloaded", f.path, f.size, "Kept in iCloud")

    def held(self):
        """The quick answers to "why isn't more free?": nothing is measured
        that takes longer than a moment."""
        capacity, trash = space.capacity(), space.trash_info()
        shots, docker = space.local_snapshots(), tools.docker_report()
        if trash.size:
            self.add("Trash", f"{trash.items or 0} items", trash.size, group="trash")
        if shots and shots.time_machine:
            self.add("Time Machine", str(len(shots.time_machine)), group="snapshots")
        if shots and shots.system_update:
            self.add("macOS update", str(len(shots.system_update)), group="update")
        if capacity.purgeable:
            self.add("Purgeable", "", capacity.purgeable, group="purgeable")
        if any(safety.in_synced_folder(os.path.join(scan.HOME, d))
               for d in ("Desktop", "Documents")):
            self.add("iCloud Drive", "", group="icloud")
        if docker and docker.reclaimable:
            self.add("Docker", "", docker.reclaimable, group="docker")

    def growth(self):
        since = commands._since_days(self.request.get("value"))
        snapshots = grew.load_all()
        now = self.measured() or grew.take()
        # The window measures at every launch. Saving each time would push the
        # older snapshots out, and with them anything to compare with.
        if not self.request.get("snapshot") or not snapshots or (
            now.when - snapshots[-1].when > SNAPSHOT_EVERY
        ):
            grew.save(now)
        self.series = [[s.when, s.free] for s in [*snapshots, now]]
        base = grew.baseline(snapshots, now.when, since)
        if base is None:
            self.summary = "First snapshot saved. Measure again later to see what changed."
            self.notice = "There’s nothing to compare with yet. Changes show from your next scan."
            return
        report = grew.compare(base, now)
        self.summary = (
            f"Since {commands._when(base.when)} · {commands._signed(report.free_delta)} "
            f"free · {commands._signed(report.unmeasured)} outside measured folders"
        )
        for c in report.changes:
            self.add(
                commands._place_name(c.path, c.rest),
                f"{human(c.before)} → {human(c.after)}",
                abs(c.delta),
                c.path,
                "Grew" if c.delta > 0 else "Shrank",
                when=base.when,
            )

    def measured(self):
        """The sizes the window's disk map just measured, so the same folders
        aren't read twice. Only ever compared and shown."""
        data = self.request.get("snapshot")
        if not data:
            return None
        usage = shutil.disk_usage(grew.HOME)
        return grew.Snapshot(
            time.time(),
            usage.free,
            usage.used,
            {str(k): int(v) for k, v in data["places"].items()},
            {
                str(k): {str(n): int(v) for n, v in kids.items() if v >= grew.CHILD_MIN}
                for k, kids in data["children"].items()
            },
        )

    VOLUMES = {
        "system": ("macOS", "The system itself, which can’t be changed"),
        "preboot": ("macOS startup files", "What your Mac starts from, and updates on their way"),
        "vm": ("Swapped memory", "macOS manages this by itself"),
        "update": ("macOS update files", "macOS manages these by itself"),
    }

    def places(self):
        """The folder sizes on the window's disk map, so opening "why" doesn't
        read the whole disk again. None when it has none to give."""
        data = self.request.get("snapshot")
        if not data:
            return None
        kids = data.get("children", {})
        return sorted(
            (space.Place(str(path), int(size), sorted(
                ((str(n), int(v)) for n, v in kids.get(path, {}).items()),
                key=lambda x: -x[1])[:3] if path.endswith("/Application Support") else [])
             for path, size in data["places"].items() if size > 0),
            key=lambda p: -p.size)

    def why(self):
        r = space.report(places=self.places())
        self.summary = f"{human(r.capacity.purgeable)} purgeable · {human(r.capacity.free)} free"
        for place in r.places:
            name = tilde(place.path)
            self.add(
                cli._PLACE_NAMES.get(name, name),
                ", ".join(f"{part} {human(n)}" for part, n in place.parts[:6]),
                place.size,
                place.path,
                "Folder",
            )
        # Not the data volume: it's what all the folders above are on.
        for name, size in (r.volumes or {}).items():
            if name in self.VOLUMES:
                self.add(*self.VOLUMES[name], size, group="Volume")
        if r.unmeasured > 0:
            self.add(
                "Private data",
                "Mail, Messages, sandboxed apps, snapshots, the Trash and system files that "
                "Epura doesn’t read",
                r.unmeasured,
                group="Volume",
            )
        self.add(
            "Trash",
            "Items still take space until emptied."
            if r.trash.items is not None
            else "macOS denied access.",
            r.trash.size or 0,
            group="System",
        )
        if r.snapshots:
            self.add(
                "Snapshots",
                f"{len(r.snapshots.time_machine)} Time Machine snapshots and "
                f"{len(r.snapshots.system_update)} update snapshots may retain deleted data.",
                group="System",
            )
        if r.synced_desktop:
            self.add(
                "iCloud Drive", "Desktop and Documents need to finish syncing.", group="System"
            )
        if r.docker:
            self.add("Docker", "Estimated reclaimable space", r.docker.reclaimable, group="Tools")
        for runtime in space.old_runtimes(r.runtimes or []):
            self.add(runtime.name, "Old simulator runtime", runtime.size, group="Tools")

    def settings(self):
        value = self.request.get("value", "").strip()
        if self.mode == "ignore":
            if value:
                if "\n" in value or "\r" in value or not value.startswith(("~/", "/")):
                    raise ValueError("Choose a path in your home folder or enter an absolute glob.")
                self.add(
                    value, "Hide from future scans", action="Ignore", fn=lambda: self.rule(value)
                )
            for path in ignore.listed():
                self.add(
                    path,
                    "Excluded from scans",
                    action="Stop ignoring",
                    fn=partial(self.rule, path, True),
                )
        elif self.mode == "doctor":
            self.summary = llm.describe()
            servers = llm.detect_local_servers()
            if not servers:
                self.summary += " · No local servers detected"
            for server in servers:
                self.add(
                    server["name"],
                    server["base_url"] + "\n" + ", ".join(server["models"]),
                    group="Local",
                )
        elif self.mode == "setup":
            self.summary = json.dumps(llm.current())
            self.add(
                value or "Off",
                "Replace provider settings. Cloud providers receive paths and sizes only when AI labeling is enabled.",
                action="Save provider",
                fn=partial(self.provider, value),
                extra=value,
            )
        elif self.mode == "watch":
            now, last = watch.measure(), watch.load_last()
            watch.save(now)
            self.summary = watch.message(now, last) + cli._watch_growth()
        elif self.mode == "reminders":
            status = watch.status()
            self.summary = (
                f"Current schedule · Once a {status.every}"
                if status.installed
                else "Reminders are off"
            )
            if status.broken:
                self.summary += " · " + status.broken
            if value in watch.SCHEDULES:
                self.add(
                    f"Once a {value}",
                    "Send a disk usage notification at 10 AM. No cleanup.",
                    action="Set reminder",
                    fn=partial(self.schedule, value),
                )
            elif status.installed:
                self.add(
                    "Disable notifications",
                    "Remove the epura launch agent.",
                    action="Turn off",
                    fn=self.disable,
                )
        elif self.mode == "trash":
            info = space.trash_info()
            self.add(
                "Empty all Trash",
                "Permanently erase everything in Finder’s Trash, including items unrelated to epura. This cannot be undone.",
                info.size or 0,
                action="Empty Trash permanently",
                fn=self.empty,
                # Not what's in it: the Trash changes all the time, and all of it goes.
                blocked="The Trash is empty" if info.items == 0 else "",
                part=info.items or 0,
            )

    def memory(self):
        """What each open app holds, which can be parked, and which are."""
        shelf = park.shelf()
        for entry in shelf:
            self.add(
                entry.name,
                path=entry.path,
                group="Parked",
                action="Bring back",
                fn=partial(self.parked, park.unpark, entry),
                extra=entry.when,
                when=entry.when,
                part=entry.held,
                step="parked",
            )
        if self.selected and self.selected <= self.actions.keys():
            return
        # Right before parking, park.park() does every check again and says which
        # one fails. So here an app only has to be the one that was reviewed.
        for c in park.look(0 if self.selected else None):
            about = dict(
                size=c.ram,
                path=c.app.path,
                group="App",
                part=c.held,
                tag="suggested" if c.suggested else "",
            )
            reviewed = (c.returns,) if not c.blocked else (True, False)
            if c.blocked and not self.selected:
                self.add(c.app.name, blocked=c.blocked, step="left", **about)
                continue
            for returns in reviewed:
                self.add(
                    c.app.name,
                    c.note,
                    action="Park",
                    fn=partial(self.parked, park.park, c),
                    extra=[c.app.pid, c.started, returns],
                    step="returns" if returns else "fresh",
                    **about,
                )
        now = macapps.memory()
        self.summary = json.dumps(
            dict(total=now.total, used=now.used, swap=now.swap, pressure=now.pressure)
        )

    # ---- agents ----

    def agent_list(self):
        """Every session of the last two weeks, and what agents deleted."""
        found = [] if self.selected else agents.sessions()
        for k in safekeeping.tidy():
            taken = k.kind == "deleted" and os.path.lexists(k.path)
            self.add(
                os.path.basename(k.path),
                tilde(os.path.dirname(k.path)) if k.kind == "deleted" else tilde(k.path),
                k.size,
                k.path,
                "Kept",
                "Put back",
                partial(self.agent_put_back, k),
                extra=k.id,
                blocked="Something else is there now" if taken else "",
                when=k.when,
                part=k.count,
                step=k.kind,
                tag=k.tool,
                parent=k.session,
            )
        self.summary = json.dumps(dict(
            sessions=[dict(
                id=s.id, tool=s.tool, by=agents.NAMES[s.tool], title=s.title, folder=s.folder,
                root=s.root, project=s.project, copy=s.copy, branch=s.branch, state=s.state,
                since=s.since, started=s.started, pid=s.pid, why=s.why, shares=s.shares)
                for s in found],
            keeping=safekeeping.status(), days=safekeeping.DAYS))

    def agent_put_back(self, kept):
        before = kept.count
        note = safekeeping.put_back(kept)
        if not note or kept.count < before:
            self.run.record("restored", kept.path, kept.size)
        if note:
            raise ValueError(note)

    def agent_copies(self):
        """Copies of projects that agents made: which can go, and why others stay."""
        only = {os.path.realpath(p) for p in self.only} if self.only else None
        measure = partial(desktop.native_sizes, stop=set(), progress=scan.ScanProgress())
        for c in agents.copies(measure, only):
            self.add(
                c.name, c.branch, c.size, c.path, c.project, "Move to Trash",
                partial(self.agent_copy_gone, c), blocked=c.blocked, when=c.used, tag=c.project)

    def agent_copy_gone(self, copy):
        # Looked at again just now, so nothing appeared in it since you agreed.
        landed = safety.trash(copy.path)
        self.run.record("trashed", copy.path, copy.size, "Project copy", trash_path=landed)

    def agent(self):
        """One session: what it did, or the lines it changed."""
        session = agents.find(str(self.request.get("value") or ""))
        if not session:
            raise ValueError("That session isn’t there any more")
        if self.mode == "agent":
            self.summary = json.dumps(agents.details(session))
        elif not session.root:
            raise ValueError("Its folder isn’t in Git, so there’s nothing to compare with")
        elif self.request.get("file"):
            self.summary = json.dumps(agents.diff(session.root, str(self.request["file"])))
        else:
            self.summary = json.dumps(agents.changes(session.root))

    def keeping(self):
        """Keep what agents delete: on or off."""
        on = self.request.get("on") is True
        self.add("Keep what agents delete", action="Save", fn=partial(safekeeping.change, on), extra=on)

    @staticmethod
    def parked(change, what):
        result = change(what)
        if not result.parked:
            name = what.name if isinstance(what, park.Parked) else what.app.name
            raise ValueError(result.message.removeprefix(name + " ").removeprefix("is "))

    @staticmethod
    def empty():
        ok, message = safety.empty_trash()
        if not ok:
            raise ValueError(message)

    @staticmethod
    def rule(path, remove=False):
        if not (ignore.remove if remove else ignore.add)(path):
            raise ValueError("Rule is already in that state.")

    @staticmethod
    def disable():
        if not watch.uninstall():
            raise ValueError("No reminder to remove.")

    @staticmethod
    def schedule(every):
        ok, message = watch.install(every)
        if not ok:
            raise ValueError(message)

    def provider(self, value):
        if value == "local":
            url = self.request.get("url", "").strip()
            model = self.request.get("model", "").strip()
            if not url.startswith(("http://", "https://")) or not model:
                raise ValueError("Enter a full server URL and model.")
            values = dict(EPURA_PROVIDER=value, EPURA_LOCAL_BASE_URL=url, EPURA_LOCAL_MODEL=model)
        elif value in ("gemini", "groq"):
            about = llm.PROVIDERS[value]
            # Left empty, the key that's saved already stays.
            key = self.request.get("secret", "").strip() or (
                os.environ.get(about["api_key_env"], "")
                if os.environ.get("EPURA_PROVIDER", "").strip().lower() == value else "")
            if not key:
                raise ValueError("Enter an API key.")
            values = {"EPURA_PROVIDER": value, about["api_key_env"]: key}
            if model := os.environ.get(about["model_env"], "").strip():
                values[about["model_env"]] = model
        elif value == "off":
            values = {"EPURA_AI": "off"}
        else:
            raise ValueError("Choose a provider.")
        if any("\n" in v or "\r" in v for v in values.values()):
            raise ValueError("Use single-line settings.")
        config.save(values)


HANDLERS = {
    **dict.fromkeys(("overview", "clean", "need"), Plan.overview),
    **dict.fromkeys(("projects", "archive", "slim", "restore"), Plan.project_list),
    **dict.fromkeys(("docker", "xcode", "tools"), Plan.developer),
    **dict.fromkeys(("dedupe", "models", "packages"), Plan.duplicates),
    **dict.fromkeys(("compress", "expand"), Plan.compression),
    **dict.fromkeys(("downloads", "sort", "unsort", "sorting"), Plan.download_list),
    **dict.fromkeys(("automatic", "automatic run"), Plan.care),
    "rule": Plan.rule_change,
    "apps": Plan.applications,
    "icloud": Plan.cloud,
    "held": Plan.held,
    **dict.fromkeys(("ignore", "doctor", "setup", "watch", "reminders", "trash"), Plan.settings),
    "history": Plan.timeline,
    "cleanup": Plan.cleanup,
    "manage": Plan.manage,
    "item": Plan.item,
    "library": Plan.library,
    "grew": Plan.growth,
    "why": Plan.why,
    "memory": Plan.memory,
    "agents": Plan.agent_list,
    "copies": Plan.agent_copies,
    **dict.fromkeys(("agent", "changes"), Plan.agent),
    "keeping": Plan.keeping,
}


def dispatch(request, emit=None):
    plan = Plan(request, emit)
    handler = HANDLERS[plan.mode]
    handler(plan)
    if request.get("ids"):
        try:
            return plan.apply()
        finally:
            if plan.cloned:
                models.save_clones(plan.records)
    usage = shutil.disk_usage(scan.HOME)
    return dict(
        rows=list(plan.rows.values()),
        total=usage.total,
        free=usage.free,
        series=plan.series,
        summary=plan.summary,
        notice=plan.notice,
        home=scan.HOME,
    )
