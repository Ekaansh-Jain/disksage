"""Native app plans. Only a freshly enumerated, explicitly reviewed action can run."""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import shutil
import threading
import time
from argparse import Namespace
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from . import (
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
    llm,
    models,
    need,
    packages,
    projects,
    safety,
    scan,
    space,
    tools,
    watch,
)
from .classify import human, tilde

SNAPSHOT_EVERY = 6 * 3600


def stamp(path):
    return desktop.identity(path) if path and os.path.lexists(path) else ""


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
        messages = []
        finished = []
        if gone:
            messages.append(f"{len(gone)} changed since review and stayed in place.")
        try:
            for token, fn in self.actions.items():
                if token not in self.selected:
                    continue
                try:
                    path, original, stamps = self.checks[token]
                    if [stamp(path), stamp(original)] != stamps:
                        raise ValueError("Changed during cleanup")
                    note = fn()
                    if note:
                        messages.append(str(note))
                    finished.append(token)
                except Exception as exc:
                    messages.append(f"{self.titles[token]} — {exc}")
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
            "history",
            "restore",
        }:
            result += f" Free space increased by {human(delta)}."
        return {
            "result": "\n".join([result, *messages]),
            "done": finished,
            "problems": messages,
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
            items, count = desktop.findings(self.request, progress, self.only)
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
        found = {}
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
                self.add(
                    title, detail, size, files[0].path, models.STORE_NAMES[store], blocked=why
                )
            else:
                item = scan.Item(path, size, label=title, why=detail or name)
                self.file(item, models.STORE_NAMES[store])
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
        note = f"{result.files:,} files · {human(abs(result.saved))} {'added' if undo else 'saved'}"
        if result.errors:
            note += " · " + ", ".join(result.errors[:3])
        return note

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
        if entry.trash_path and os.path.lexists(entry.trash_path):
            history.restore(entry, self.run)
        elif entry.action == "archived" and entry.remote:
            ok, message = projects.clone_back(entry.remote, entry.path, entry.branch)
            if not ok:
                raise ValueError(message)
            self.run.record("restored", entry.path, 0, entry.label)
        else:
            raise ValueError("No longer in Trash")

    def timeline(self):
        for run in history.runs():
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
                    step="undone" if e.path in back and e.action != "restored" else e.action,
                )

    def download_list(self):
        if self.mode == "unsort":
            log = downloads._load_log()
            if log.get("moves"):
                self.add(
                    "Undo sorting",
                    f"Restore {len(log['moves'])} recorded moves. Existing files stay.",
                    action="Undo sort",
                    fn=self.unsort,
                    extra=log,
                )
            return
        root = self.root or downloads.DOWNLOADS
        files, folders = downloads.scan(root)
        files = [f for f in files if not ignore.is_ignored(f.path)]
        self.summary = f"{len(files)} files · {folders} folders left alone"
        if self.mode == "sort":
            moves = downloads.plan_sort(files, root)
            if not moves:
                self.summary = (
                    "No files ready to organize. Recent and incomplete downloads stay in place."
                )
            for src, dst in moves:
                self.add(
                    Path(src).name,
                    "Move to " + tilde(dst),
                    path=src,
                    group=Path(dst).parent.name,
                    action="Organize",
                    fn=partial(self.sort, src, dst, root),
                    extra=dst,
                )
        else:
            for f in files:
                item = scan.Item(f.path, f.on_disk, kind="file", label=f.kind, original=f.original)
                token = self.file(
                    item, f.kind, cli._download_note(f), when=f.last_seen, tag=f.group, safe=f.ticked
                )
                self.groups.append((token, f))

    @staticmethod
    def sort(src, dst, root):
        if os.path.islink(os.path.dirname(dst)) or ignore.is_ignored(src):
            raise ValueError("Ignored file or linked destination")
        if not downloads.apply_sort([(src, dst)], root):
            raise ValueError("File changed or destination occupied")

    @staticmethod
    def unsort():
        count, stuck = downloads.undo_sort()
        return f"{count} restored · {len(stuck)} skipped"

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
        self.series = [[s.when, s.free] for s in [*snapshots, now][-90:]]
        base = grew.baseline(snapshots, now.when, since)
        if base is None:
            self.summary = "First snapshot saved. Measure again later to see what changed."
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

    def why(self):
        r = space.report()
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
        for name, size in (r.volumes or {}).items():
            self.add(
                name.capitalize(),
                "APFS volume usage includes files listed separately.",
                size,
                group="Volume",
            )
        if r.unmeasured > 0:
            self.add(
                "Private and unmeasured",
                "System and private app data",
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
            self.summary = "Current provider · " + llm.describe()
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
                extra=[info.items, info.size],
            )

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
            key = self.request.get("secret", "").strip()
            if not key:
                raise ValueError("Enter an API key.")
            values = {"EPURA_PROVIDER": value, value.upper() + "_API_KEY": key}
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
    **dict.fromkeys(("downloads", "sort", "unsort"), Plan.download_list),
    **dict.fromkeys(("ignore", "doctor", "setup", "watch", "reminders", "trash"), Plan.settings),
    "history": Plan.timeline,
    "cleanup": Plan.cleanup,
    "manage": Plan.manage,
    "library": Plan.library,
    "grew": Plan.growth,
    "why": Plan.why,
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
        home=scan.HOME,
    )
