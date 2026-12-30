"""The 0.6 commands: projects, need, grew, docker, xcode, compress, history and undo.

They reuse cli.py's building blocks (scanning, the checklist, the final
confirmation and its safety checks), so every change still goes through the
same `yes` and the same safety floor as `clean`.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
import time

from . import (
    cli,
    completion,
    compress,
    devtools,
    grew,
    history,
    icloud,
    kinds,
    knowledge,
    need,
    projects,
    roots,
    scan,
    space,
    term,
)
from .classify import human
from .safety import empty_trash, in_synced_folder, is_safe_to_trash, trash
from .scan import Item

_echo, _line, _n, _v, _ask = cli._echo, cli._line, cli._n, cli._v, cli._ask
_short = cli._short_path


def _signed(n: int) -> str:
    return ("+" if n >= 0 else "−") + human(abs(n))


def _when(ts: float) -> str:
    return time.strftime("%b %-d, %H:%M", time.localtime(ts))


def _fit(text: str, width: int) -> str:
    return text if len(text) <= width else text[:width - 1] + "…"


def _pick(title: str, hint: str, choices: list[term.Choice], tone: str = term.SAFE) -> list:
    """The checklist, with one group. Without a terminal (scripts and tests),
    a y/N question for each."""
    if not choices:
        return []
    if cli._tui_available():
        return term.ask(term.Checklist(title, [term.Group(title, hint, choices, tone=tone)])) or []
    return [c.value for c in choices
            if _ask(f"{human(c.size):>9}  {c.name}  {c.note}\n  Include this? [y/N] ") == "y"]


# ---- projects ----

def _project_items(p: projects.Project) -> list[Item]:
    out = []
    for path, size in p.rebuildable:
        hit = knowledge.look_up(path)
        if hit:
            tier, label, why = hit.tier, hit.label, hit.why
        else:
            tier, label, why = "review", "Python virtualenv", "recreate with a fresh venv + install"
        if kinds.irreplaceable(path):
            why = kinds.NO_LIST
        out.append(Item(path=path, size=size, kind="dir", tier=tier, label=label, why=why,
                        source="knowledge", touched=p.touched))
    return out


def _git_cell(p: projects.Project) -> str:
    if not p.git:
        return "not a git repo"
    return p.git.summary()


def cmd_projects(args) -> int:
    con = cli._console()
    if args.restore:
        return _restore(args.restore, con)
    look_in = [args.root] if args.root else None
    # --json prints JSON and nothing else.
    quiet = contextlib.redirect_stdout(io.StringIO()) if args.json else contextlib.nullcontext()
    with quiet, cli._status(con, "Finding your projects…"), icloud.no_downloads():
        paths = projects.find_projects(look_in, projects.PLACES if args.everywhere else ())
    if not paths and args.json:
        print("[]")
        return 0
    if not paths:
        _echo("No projects found in " + (_short(args.root) if args.root else
                                          "every folder in your home, except ~/Library and hidden ones")
              + ". Point at one with --root, or add a folder for good: epura roots --add DIR")
        return 0
    quiet = contextlib.redirect_stdout(io.StringIO()) if args.json else contextlib.nullcontext()
    with quiet, cli._status(con, f"Measuring {_n(len(paths), 'project')} and asking git about "
                                 "each…") as status:
        done = []

        def progress(p):
            done.append(p)
            if status is not None:
                status.update(f"Measuring projects and asking git about each… "
                              f"{len(done)}/{len(paths)} · {p.name}")
        found = projects.measure(paths, on_done=progress)

    if args.json:
        print(json.dumps([{
            "path": p.path, "bytes": p.size, "rebuildable_bytes": p.rebuildable_bytes,
            "rebuildable": [{"path": a, "bytes": b} for a, b in p.rebuildable],
            "last_touched": p.touched, "archivable": p.archivable,
            "git": p.git.__dict__ if p.git else None} for p in found], indent=2))
        return 0

    total = sum(p.size for p in found)
    slim = sum(p.rebuildable_bytes for p in found)
    archivable = [p for p in found if p.archivable]
    cli._title(con, f"{human(total)} in {_n(len(found), 'project')}",
               f"{human(slim)} of it rebuilds itself")
    width = cli._columns()
    names = [p.name for p in found]
    # Two projects with one name (a fork, a copy): add the folder they're in.
    title = {p.path: (f"{os.path.basename(os.path.dirname(p.path))}/{p.name}"
                      if names.count(p.name) > 1 else p.name) for p in found}
    name_w = max(12, min(28, max(map(len, title.values()))))
    git_w = max(12, width - name_w - 41)
    _line(con, f"\n  [dim]{'Project':<{name_w}}  {'Size':>9}  {'Rebuilds':>9}  {'Worked on':<13}  "
               "Git[/dim]")
    shown = found if args.all else found[:25]
    for p in shown:
        mark = "  → can archive" if p.archivable else ""
        line = (f"  {_fit(title[p.path], name_w):<{name_w}}  {human(p.size):>9}  "
                f"{human(p.rebuildable_bytes) if p.rebuildable else '—':>9}  "
                f"{cli._ago(p.touched) if p.touched else '?':<13}  ")
        git = _fit(_git_cell(p) + mark, git_w)
        style = "green" if p.archivable else ("yellow" if p.git and not p.git.safe else "dim")
        _line(con, f"{term.esc(line)}[{style}]{term.esc(git)}[/{style}]")
    if len(found) > len(shown):
        _echo(f"  … and {len(found) - len(shown)} smaller (--all lists them)")
    if archivable:
        _echo(f"\n  {_n(len(archivable), 'project')} can be archived "
              f"({human(sum(p.size for p in archivable))}): git has all of "
              f"{_v(len(archivable), 'it', 'them')}, and nobody's touched "
              f"{_v(len(archivable), 'it', 'them')} for {projects.ARCHIVE_DAYS}+ days.")

    action = "slim" if args.slim else "archive" if args.archive else None
    if action is None and cli._is_interactive() and (slim or archivable):
        _line(con)
        if slim:
            _line(con, f"  [bold]s[/bold]      remove what rebuilds itself, keep the code: {human(slim)}")
        if archivable:
            _line(con, "  [bold]a[/bold]      archive whole projects git has: "
                       f"{human(sum(p.size for p in archivable))}")
        _line(con, "  [bold]Enter[/bold]  stop here")
        answer = _ask("\n  Nothing is removed until you type 'yes'. ")
        action = {"s": "slim", "a": "archive" if archivable else None}.get(answer[:1])
    if action is None:
        if not cli._is_interactive():
            _echo("\nNext: epura projects --slim (remove what rebuilds itself) or "
                  "--archive (remove whole projects git has, to clone again later).")
        return 0
    if action == "slim":
        return _slim(found, args, con)
    return _archive(found, args, con)


def _slim(found: list[projects.Project], args, con) -> int:
    rows = [term.Choice(
        value=p, name=p.name, size=p.rebuildable_bytes, path=p.path,
        note=", ".join(sorted({os.path.basename(a) for a, _ in p.rebuildable}))
             + (f" · worked on {cli._ago(p.touched)}" if p.touched else ""),
        why=(kinds.NO_LIST[:1].upper() + kinds.NO_LIST[1:] + ". "
             if any(kinds.irreplaceable(a) for a, _ in p.rebuildable) else "")
            + "Your code and data stay. The next install or build makes these again.",
        ticked=p.idle_days >= projects.SLIM_DAYS
             and not any(kinds.irreplaceable(a) for a, _ in p.rebuildable))
            for p in found if p.rebuildable]
    if not rows:
        _echo("  Nothing in your projects rebuilds itself.")
        return 0
    picked = _pick("Remove what rebuilds itself", "your code and data stay", rows)
    queue = [it for p in picked for it in _project_items(p)]
    if not queue:
        _echo("  Nothing chosen. Nothing was changed.")
        return 0
    return cli._confirm_and_clean(queue, args, con, command="projects --slim")


def _archive(found: list[projects.Project], args, con) -> int:
    candidates = [p for p in found if p.archivable]
    if not candidates:
        _echo("  No project can be archived: each has something git doesn't, or was worked "
              f"on in the last {projects.ARCHIVE_DAYS} days.")
        return 0
    rows = [term.Choice(value=p, name=p.name, size=p.size, path=p.path,
                        note=f"{p.git.remote} · worked on {cli._ago(p.touched)}",
                        why="Goes to the Trash. `epura projects --restore` brings it back, or "
                            "clones it again.") for p in candidates]
    picked = _pick("Archive whole projects", "git has all of each one", rows, tone=term.CHECK)
    if not picked:
        _echo("  Nothing chosen. Nothing was changed.")
        return 0
    checked = []
    for p in picked:
        with cli._status(con, f"Asking {p.git.remote} that it has {p.name}…"):
            ok, why = projects.remote_has(p.path, p.git)
        if ok:
            checked.append(p)
        else:
            cli._did(con, None, "left alone", p.name, why)
    if not checked:
        return 0
    cli._title(con, f"About to archive {_n(len(checked), 'project')}, "
                    f"{human(sum(p.size for p in checked))}")
    _line(con)
    for p in checked:
        _line(con, f"    {human(p.size):>9}  {term.esc(_short(p.path))}", hang=15)
        _line(con, f"               [dim]from {term.esc(p.git.remote)} ({term.esc(p.git.branch)})"
                   "[/dim]", hang=15)
        if in_synced_folder(p.path):
            _line(con, f"               [{term.CHECK}]in iCloud Drive: removed from all your "
                       f"devices too[/{term.CHECK}]", hang=15)
    if getattr(args, "dry_run", False):
        _echo("\n  Dry run: nothing was moved.")
        return 0
    if _ask(f"\n  Type 'yes' to move {_v(len(checked), 'it', 'them')} to the Trash: ") != "yes":
        _echo("  Nothing was moved.")
        return 0
    run = history.Run("projects --archive")
    free_before, trashed = cli._free_bytes(), 0
    for p in checked:
        ok, reason = is_safe_to_trash(p.path)
        if not ok:
            cli._did(con, None, "skipped (protected)", _short(p.path), reason)
            continue
        try:
            landed = cli._run_watched(trash, p.path, con, f"Archiving {p.name}…")
            run.record("archived", p.path, p.size, p.name, trash_path=landed or "",
                       remote=p.git.remote, branch=p.git.branch)
            trashed += p.size
            cli._did(con, True, "archived", _short(p.path),
                     f"bring back: epura projects --restore {p.name}")
        except Exception as e:
            cli._did(con, False, "FAILED", _short(p.path), str(e))
    cli._invalidate_scan()
    cli._report_freed(free_before, trashed)
    return 0


def _restore(name: str, con) -> int:
    target = os.path.abspath(os.path.expanduser(name))
    entries = [e for e in history.entries() if e.action == "archived"
               and (e.path == target or os.path.basename(e.path) == name)]
    if not entries:
        _echo(f"No archived project called {name!r}. `epura history` shows what was archived.")
        return 1
    e = entries[-1]
    if os.path.lexists(e.path):
        _echo(f"{_short(e.path)} is already there.")
        return 0
    run = history.Run("projects --restore")
    if e.in_trash():
        history.restore(e, run)
        _echo(f"Put back {_short(e.path)} from the Trash.")
        return 0
    with cli._status(con, f"Cloning {e.remote}…"):
        ok, msg = projects.clone_back(e.remote, e.path, e.branch)
    if not ok:
        _echo(f"Couldn't clone {e.remote}: {msg}")
        return 1
    run.record("restored", e.path, 0, e.label, remote=e.remote, branch=e.branch)
    _echo(f"Cloned {e.remote} back to {_short(e.path)}"
          + (f" ({e.branch})" if e.branch and e.branch != "HEAD" else "")
          + ". Run its install step (npm install, a fresh venv, …) before you use it.")
    return 0


# ---- need ----

def cmd_need(args) -> int:
    con = cli._console()
    try:
        target = need.parse_size(args.size)
    except ValueError as e:
        _echo(str(e))
        return 2
    if args.json:
        return _need_json(args, target)
    free = cli._free_bytes()
    if free >= target:
        _echo(f"You already have {human(free)} free, more than {human(target)}. Nothing to do.")
        return 0
    cli._title(con, f"{human(target - free)} to find", f"you have {human(free)} free and want "
                                                       f"{human(target)}")
    result = None if args.rescan else cli._load_scan(args)
    if result is None:
        result = cli._scan(args, con)
    tinfo = space.trash_info()
    plan = need.make_plan(result.items, target, free, tinfo.size or 0, cli._model_stores(),
                          cli.REBUILDABLE, cli._is_stale)
    if not plan.steps:
        _echo("\nNothing epura can vouch for would help. `epura why` shows where the "
              "space is; `epura docker` and `epura xcode` look inside those tools.")
        return 1
    _line(con, "\n  [bold]The cheapest way there[/bold]")
    got = 0
    for i, step in enumerate(plan.steps, 1):
        got += step.bytes
        title = step.title[:1].upper() + step.title[1:]
        _line(con, f"  {i}. {human(step.bytes):>9}  {term.esc(title)}  "
                   f"[dim]{term.esc(step.cost)}[/dim]", hang=16)
        for it in step.items[:3]:
            _line(con, f"                [dim]{human(it.size):>9}  {term.esc(_short(it.path))}[/dim]",
                  hang=27)
        if len(step.items) > 3:
            _line(con, f"                [dim]          and {_n(len(step.items) - 3, 'more item')}[/dim]")
    _line(con, f"\n  That frees [bold {term.SAFE}]{human(plan.planned)}[/bold {term.SAFE}], for "
               f"{human(free + plan.planned)} free.", hang=2)
    if not plan.reaches:
        _echo(f"  It's {human(plan.gap - plan.planned)} short of {human(target)}. "
              "For the rest, look at `epura why`, `epura docker`, `epura xcode` "
              "and `epura projects --archive`.")
    if getattr(args, "dry_run", False):
        _echo("\n  Dry run: nothing was changed.")
        return 0
    queue = plan.items
    trash_step = any(s.key == "trash" for s in plan.steps)
    if queue:
        code = cli._confirm_and_clean(queue, args, con, result, command="need")
        if code:
            return code
    if trash_step:
        if _ask(f"\n  Empty the Trash ({human(tinfo.size or 0)}, can't be undone)? [y/N] ") == "y":
            ok, err = empty_trash()
            _echo("  Trash emptied." if ok else f"  Couldn't empty the Trash: {err}")
    now = cli._free_bytes()
    _echo(f"\n  {human(now)} free now" + (f": you have the {human(target)} you wanted."
                                           if now >= target else
                                           f", {human(target - now)} short of {human(target)}."))
    return 0


def _need_json(args, target: int) -> int:
    """The plan as data. Like --dry-run, it changes nothing."""
    free = cli._free_bytes()
    with contextlib.redirect_stdout(io.StringIO()):   # keep progress text out of the JSON
        result = None if args.rescan else cli._load_scan(args)
        if result is None:
            result = cli._scan(args, None)
    plan = need.make_plan(result.items, target, free, space.trash_info().size or 0,
                          cli._model_stores(), cli.REBUILDABLE, cli._is_stale)
    print(json.dumps({
        "target_bytes": target, "free_bytes": free, "planned_bytes": plan.planned,
        "reaches_target": plan.reaches,
        "steps": [{"step": s.key, "title": s.title, "cost": s.cost, "bytes": s.bytes,
                   "items": [{"path": i.path, "bytes": i.size, "label": i.label}
                             for i in s.items]} for s in plan.steps]}, indent=2))
    return 0 if plan.reaches else 1


# ---- grew ----

def _since_days(text: str | None) -> float | None:
    if not text:
        return None
    m = re.fullmatch(r"\s*(\d+)\s*([dwm]?)\s*", text.lower())
    if not m:
        raise ValueError(f"not a time span: {text!r} (try 7d, 2w or 1m)")
    return int(m.group(1)) * {"": 1, "d": 1, "w": 7, "m": 30}[m.group(2)]


def _span(seconds: float) -> str:
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {unit}{'s' if n != 1 else ''}"
    return "under a minute"


def _place_name(path: str, rest: bool = False) -> str:
    if rest:
        # A folder inside it is listed on its own line; this is everything else.
        return f"{_short(path)}  · the rest of it"
    hit = knowledge.look_up(path)
    short = _short(path)
    return f"{short}  · {hit.label}" if hit and hit.tier != "keep" else short


def cmd_grew(args) -> int:
    con = None if args.json else cli._console()
    try:
        since = _since_days(args.since)
    except ValueError as e:
        _echo(str(e))
        return 2
    snaps = grew.load_all()
    quiet = contextlib.redirect_stdout(io.StringIO()) if args.json else contextlib.nullcontext()
    with quiet, cli._status(con, "Measuring your disk (about half a minute; only reads)…") as status:
        def on_place(path):
            if status is not None:
                status.update(f"Measuring {_short(path)}…")
        with icloud.no_downloads():
            now = grew.take(on_place)
    grew.save(now)
    base = grew.baseline(snaps, now.when, since)
    if base is None and args.json:      # null: nothing to compare with yet
        print("null")
        return 0
    if base is None:
        _echo("Saved a first snapshot of where your space is. Run `epura grew` again "
              "later to see what changed; `epura watch --install` takes one each month "
              "for you.")
        return 0
    report = grew.compare(base, now)
    if args.json:
        print(json.dumps({"since": base.when, "now": now.when,
                          "free_change": report.free_delta,
                          "unmeasured_change": report.unmeasured,
                          "changes": [c.__dict__ for c in report.changes]}, indent=2))
        return 0
    span = _span(now.when - base.when)
    verb = "went down" if report.free_delta < 0 else "went up"
    cli._title(con, f"Free space {verb} by {human(abs(report.free_delta))}",
               f"since {_when(base.when)} ({span})")
    grown = [c for c in report.changes if c.delta > 0][:args.top]
    shrunk = [c for c in report.changes if c.delta < 0][:5]
    if grown:
        _line(con, "\n  [bold]Grew[/bold]")
        for c in grown:
            name = _place_name(c.path, c.rest)
            _line(con, f"  [yellow]{_signed(c.delta):>10}[/yellow]  {term.esc(name)}", hang=14)
    if shrunk:
        _line(con, "\n  [bold]Shrank[/bold]")
        for c in shrunk:
            name = _place_name(c.path, c.rest)
            _line(con, f"  [green]{_signed(c.delta):>10}[/green]  {term.esc(name)}", hang=14)
    if abs(report.unmeasured) >= grew.REPORT_MIN:
        # Unmeasured is a change in *used* space: more used means less free.
        what = "more used" if report.unmeasured > 0 else "less used"
        _echo(f"\n  {human(abs(report.unmeasured)):>10}  {what} in places epura can't "
              "measure: other apps' private data, Docker's disk, snapshots and macOS itself",
              hang=14)
    if not grown and not shrunk:
        _echo("\n  No folder changed by more than 50 MB.")
    elif grown:
        _line(con, "\n  [dim]To get space back: `epura`, or `epura need 30GB` for a plan.[/dim]")
    return 0


# ---- docker and xcode ----

def _tool_command(name: str, items: list | None, args, con, missing: str) -> int:
    if args.json:       # null: the tool isn't there to ask
        print(json.dumps(None if items is None else [
            {"label": i.label, "bytes": i.size, "why": i.why,
             **({"command": list(i.command)} if i.command else {"path": i.path})}
            for i in items], indent=2))
        return 0
    if items is None:
        _echo(missing)
        return 0
    if not items:
        _echo(f"Nothing to clean in {name}.")
        return 0
    cli._title(con, f"{human(sum(i.size for i in items))} in {name}", _n(len(items), "item"))
    if getattr(args, "list", False) or not cli._tui_available():     # the checklist lists them too
        _line(con)
        for it in items[:args.top]:
            _line(con, f"  {human(it.size):>9}  {term.esc(term.pad(it.label, 40))}  "
                       f"[dim]{term.esc(it.why)}[/dim]", hang=53)
        if len(items) > args.top:
            _echo(f"  … and {len(items) - args.top} more")
    if getattr(args, "list", False):
        return 0
    queue = cli._select_tui(items) if cli._tui_available() else cli._select_prompts(items)
    if not queue:
        _echo("\n  Nothing chosen. Nothing was changed.")
        return 0
    return cli._confirm_and_clean(queue, args, con, command=name.lower())


def cmd_docker(args) -> int:
    con = None if args.json else cli._console()
    quiet = contextlib.redirect_stdout(io.StringIO()) if args.json else contextlib.nullcontext()
    with quiet, cli._status(con, "Asking Docker what it stores…"):
        items = devtools.docker_items()
    return _tool_command("Docker", items, args, con,
                         "Docker isn't installed, or isn't running. Start Docker Desktop "
                         "(or colima) and try again.")


def cmd_xcode(args) -> int:
    con = None if args.json else cli._console()
    if not os.path.isdir(devtools.DEV):
        if args.json:
            print("null")
            return 0
        _echo("No Xcode data here (~/Library/Developer doesn't exist).")
        return 0
    quiet = contextlib.redirect_stdout(io.StringIO()) if args.json else contextlib.nullcontext()
    with quiet, cli._status(con, "Looking at DerivedData, simulators and device support…"):
        items = devtools.xcode_items()
    return _tool_command("Xcode", items, args, con, "")


# ---- compress ----

WORTH = 50 * 1024 ** 2      # a usual folder that saves less isn't offered
WORTH_NAMED = 1024 ** 2     # but one you named yourself is, for much less


def _compress_places(args):
    if not args.paths:
        return [p for p in compress.default_places() if not compress.refuse(p.path)]
    places = []
    for raw in args.paths:
        path = os.path.abspath(os.path.expanduser(raw))
        why = compress.refuse(path)
        if why:
            _echo(f"Leaving {_short(path)} alone: it {why}.")
        else:
            places.append(compress.Place(path, os.path.basename(path.rstrip("/")) or path))
    return places


def _compress_undo(places, args, con) -> int:
    for pl in places:
        _echo(f"Store the files under {_short(pl.path)} plain again? They take more space "
              "that way, and open exactly the same.")
        if args.dry_run:
            _echo("Nothing changed (--dry-run).")
            continue
        if not args.yes and _ask("[y/N] ") != "y":
            _echo("Nothing changed.")
            continue
        with cli._status(con, f"Storing {_short(pl.path)} plain…"):
            r = compress.compress(pl.path, undo=True)
        _echo(f"  {r.files:,} files stored plain again · {human(-r.saved)} more space used")
        for e in r.errors[:3]:
            _echo(f"    couldn't: {e}")
        history.Run("compress --undo").record("expanded", pl.path, r.saved, pl.label)
    cli._invalidate_scan()
    return 0


def cmd_compress(args) -> int:
    con = cli._console()
    places = _compress_places(args)
    if not places:
        _echo("Nothing to compress here." if not args.paths else "Nothing changed.")
        return 0 if not args.paths else 1
    if args.undo:
        if not args.paths:
            _echo("Name the folders to store plain again: epura compress --undo PATH")
            return 2
        return _compress_undo(places, args, con)

    running = compress.running_apps()
    skips = {pl.path: compress.app_skips(pl, running) for pl in places}
    with cli._status(con, "Measuring what compresses…") as st:
        for pl in places:
            if st:
                st.update(f"Measuring {_short(pl.path)} (compressing a sample of it)…")
            compress.measure(pl, skips[pl.path])
    least = WORTH_NAMED if args.paths else WORTH
    worth = sorted((pl for pl in places if pl.saving >= least), key=lambda p: -p.saving)
    rest = [pl for pl in places if pl.saving < least]
    if not worth and not any(pl.files for pl in places):
        _echo("No file here can be compressed now. epura leaves alone files changed in the "
              "last day, files under 8 KB, databases and logs, and what's already compressed.")
        return 0
    if not worth:
        _echo("Nothing here would get noticeably smaller: it's already compressed, "
              "or it's a kind of file that doesn't compress.")
        return 0
    total = sum(pl.saving for pl in worth)
    cli._title(con, f"About {human(total)} can go safely", "the same files, stored smaller")
    if args.dry_run or args.yes or not cli._tui_available():     # the checklist lists them too
        _line(con)
        for pl in worth:
            _line(con, f"  {human(pl.saving):>9}  {term.esc(term.pad(pl.label, 24))} [dim]of "
                       f"{human(pl.bytes)}, {term.esc(_short(pl.path))}[/dim]", hang=37)
    skipped = [s for pl in places for s in pl.skipped]
    if skipped:
        _line(con, f"\n  [dim]Left out: {term.esc(', '.join(skipped))}. Quit an app to include "
                   "it.[/dim]", hang=2)
    if rest:
        _line(con, "  [dim]Little to gain in: "
                   + term.esc(", ".join(_short(pl.path) for pl in rest)) + "[/dim]", hang=2)
    _line(con, "\n  [dim]Every file keeps its name, place and contents, and opens as before. One "
               "that's changed later is stored the normal way again, so run this now and then. "
               "The sizes are estimates.[/dim]", hang=2)
    if args.dry_run:
        _echo("\n  Nothing changed (--dry-run).")
        return 0
    picked = worth if args.yes else _pick(
        "Store these smaller", "every file opens as before",
        [term.Choice(value=pl, name=pl.label, size=pl.saving, path=pl.path, ticked=True,
                     note=_short(pl.path), why=f"{human(pl.bytes)} becomes about "
                                               f"{human(pl.bytes - pl.saving)}. Nothing is deleted.")
         for pl in worth])
    if not picked:
        _echo("\n  Nothing chosen. Nothing was changed.")
        return 0
    if compress.free_space() < compress.MIN_FREE:
        _echo(f"Compressing needs {human(compress.MIN_FREE)} free to work in, and there's "
              f"{human(compress.free_space())}. Free a little first (epura clean).")
        return 1
    about = human(sum(pl.saving for pl in picked))
    if not args.yes and _ask(
            f"\n  Compress {_n(len(picked), 'folder')} to free about {about}? Time Machine will "
            "back these files up once more. [y/N] ") != "y":
        _echo("  Nothing was changed.")
        return 0

    run = history.Run("compress")
    free_before, saved = compress.free_space(), 0
    for pl in picked:
        with cli._status(con, f"Compressing {_short(pl.path)}…") as st:
            def progress(r, st=st, pl=pl):
                if st:
                    st.update(f"Compressing {_short(pl.path)}… {r.files:,} files, "
                              f"{human(r.saved)} saved")
            r = compress.compress(pl.path, skips[pl.path], progress=progress)
        saved += r.saved
        left = f", {r.left:,} changed while it ran and were left as they were" if r.left else ""
        cli._did(con, True, f"{human(r.saved)} saved", _short(pl.path), f"{r.files:,} files{left}")
        for e in r.errors[:3]:
            _echo(f"    couldn't: {e}", hang=14)
        run.record("compressed", pl.path, r.saved, pl.label)
    gained = compress.free_space() - free_before
    _line(con, f"\n  [bold {term.SAFE}]Saved {human(saved)}.[/bold {term.SAFE}] Every file opens as "
               "before.", hang=2)
    if saved and gained < saved // 2:
        _echo(f"  Free space grew by {human(max(0, gained))} so far: local snapshots still "
              "hold the old copies, and macOS frees that space when they expire.")
    _line(con, "  [dim]To store a folder the normal way again: epura compress --undo PATH[/dim]")
    cli._invalidate_scan()
    return 0


# ---- history and undo ----

_ACTION_WORDS = {"trashed": "to Trash", "deleted": "deleted", "archived": "archived",
                 "cloned": "cloned", "ran": "ran", "restored": "put back",
                 "compressed": "compressed", "expanded": "plain again"}


def cmd_history(args) -> int:
    runs = [r for r in history.runs() if any(e.action != "restored" for e in r.items)]
    if args.json:
        print(json.dumps([{
            "run": r.id, "command": r.command, "started": r.started, "bytes": r.bytes,
            "items": [{"path": e.path, "action": e.action, "bytes": e.bytes, "label": e.label,
                       "put_back": e.path in r.restored(),
                       "can_put_back": e in r.can_undo()}
                      for e in r.items if e.action != "restored"]}
            for r in runs[:args.limit]], indent=2))
        return 0
    if not runs:
        _echo("epura hasn't changed anything yet.")
        return 0
    con = cli._console()
    cli._title(con, f"{human(sum(r.bytes for r in runs))} cleaned", f"in {_n(len(runs), 'run')}")
    for r in runs[:args.limit]:
        items = [e for e in r.items if e.action != "restored"]
        back = r.restored()
        ready = r.can_undo()
        undo = len(ready)
        items.sort(key=lambda e: e not in ready)     # what you could still get back, first
        _line(con, f"\n  [bold]{_when(r.started)}[/bold]  {human(r.bytes)}  "
                   f"[dim]{_n(len(items), 'item')}, epura {term.esc(r.command)}[/dim]", hang=2)
        for e in items[:args.items]:
            state = "put back" if e.path in back else _ACTION_WORDS.get(e.action, e.action)
            _line(con, f"    {human(e.bytes):>9}  [dim]{state:<11}[/dim] {term.esc(_short(e.path))}",
                  hang=27)
        if len(items) > args.items:
            _line(con, f"               [dim]and {len(items) - args.items} more[/dim]")
        if undo:
            _line(con, f"               [{term.SAFE}]{undo} can come back[/{term.SAFE}]  "
                       f"[dim]epura undo --run {r.id}[/dim]", hang=15)
    _line(con, "\n  [dim]`epura undo` puts back what the last run moved to the Trash.[/dim]")
    return 0


def _say_blocked(blocked: list) -> None:
    if not blocked:
        return
    _echo(f"{_n(len(blocked), 'item')} can't go back: something new is in "
          f"{_v(len(blocked), 'its', 'their')} old place, and undo never overwrites it. "
          f"{_v(len(blocked), 'It is', 'They are')} still in the Trash:")
    for e in blocked:
        _echo(f"  {_short(e.path)}  ← in the Trash as {_short(e.trash_path)}", hang=4)
    _echo("Move the new one away, then run `epura undo` again, or drag "
          f"{_v(len(blocked), 'it', 'them')} out of the Trash yourself.\n")


def cmd_undo(args) -> int:
    runs = history.runs()
    if args.run and not any(r.id == args.run for r in runs):
        _echo(f"No run called {args.run!r}. `epura history` shows the ids of runs that can "
              "be put back.")
        return 2
    target = next((r for r in runs if (r.can_undo() or r.blocked())
                   and (not args.run or r.id == args.run)), None)
    if target is None:
        _echo("Nothing to put back: no recent run has items still in the Trash. "
              "(Deleted caches can't be put back; they rebuild themselves.)")
        return 0
    todo = target.can_undo()
    _say_blocked(target.blocked())
    if not todo:
        return 1
    con = cli._console()
    cli._title(con, f"{_n(len(todo), 'item')} can come back, {human(sum(e.bytes for e in todo))}",
               f"from {_when(target.started)}, epura {target.command}")
    _line(con)
    for e in todo:
        _line(con, f"    {human(e.bytes):>9}  {term.esc(_short(e.path))}", hang=15)
    if args.dry_run:
        _echo("\n  Dry run: nothing was put back.")
        return 0
    if _ask(f"\n  Put {_v(len(todo), 'it', 'them')} back? [y/N] ") != "y":
        _echo("  Nothing was changed.")
        return 0
    run = history.Run("undo")
    back = 0
    for e in todo:
        try:
            history.restore(e, run)
            back += 1
            cli._did(con, True, "put back", _short(e.path))
        except OSError as err:
            cli._did(con, False, "FAILED", _short(e.path), str(err))
    _echo(f"\n  Put back {_n(back, 'item')}.")
    cli._invalidate_scan()
    return 0 if back == len(todo) else 1


# ---- roots ----

def cmd_roots(args) -> int:
    """`epura roots`: where epura looks for projects; --add and --remove yours."""
    if args.add:
        why = roots.why_not(args.add)
        if why:
            _echo(f"Can't add {args.add}: {why}.")
            return 2
        added = roots.add(args.add)
        _echo(f"epura now looks for projects in {args.add} too." if added
              else f"{args.add} is already on the list.")
        cli._invalidate_scan()
        return 0
    if args.remove:
        if roots.remove(args.remove):
            _echo(f"epura no longer looks in {args.remove}.")
            cli._invalidate_scan()
            return 0
        _echo(f"{args.remove} isn't a folder you added. `epura roots` lists them; to hide one "
              "of the usual places, use `epura ignore`.")
        return 1
    mine = {os.path.realpath(p) for p in roots.extra()}
    _echo("epura finds projects anywhere in your home folder, except ~/Library and hidden\n"
          "folders. `clean` also looks for big files and duplicates in:")
    for p in scan.project_roots():
        _echo(f"  {_short(p)}" + ("  · added by you" if os.path.realpath(p) in mine else ""))
    for p in roots.extra():
        if not os.path.isdir(p):
            _echo(f"  {_short(p)}  · added by you, but it's not there now")
    _echo("Want another folder checked for big files? epura roots --add DIR")
    return 0


def register(sub) -> None:
    """Add the commands to cli.py's argument parser."""
    pp = sub.add_parser("projects", help="every project: its size, what rebuilds itself, "
                                         "git state; slim or archive them")
    pp.add_argument("--slim", action="store_true", help="remove what rebuilds itself")
    pp.add_argument("--archive", action="store_true",
                    help="move whole projects git has to the Trash, to clone again later")
    pp.add_argument("--restore", metavar="NAME", help="bring an archived project back")
    pp.add_argument("--root", help="only projects under this folder")
    pp.add_argument("--everywhere", action="store_true",
                    help="also look in hidden folders, apps' own folders and external drives "
                         "(shown only, never removed)")
    pp.add_argument("--all", action="store_true", help="list every project, not the top 25")
    pp.add_argument("--json", action="store_true", help="print the list as JSON")
    pp.add_argument("--dry-run", action="store_true", help="show what would happen")

    np_ = sub.add_parser("need", help="get to this much free space, cheapest first "
                                      "(e.g. epura need 30GB)")
    np_.add_argument("size", help="free space you want: 30GB, 500MB, 1.5TB")
    np_.add_argument("--dry-run", action="store_true", help="show the plan, change nothing")
    np_.add_argument("--rescan", action="store_true", help="scan again instead of reusing")
    np_.add_argument("--json", action="store_true",
                     help="print the plan as JSON and change nothing (exit code 1: it falls short)")
    for flag, default in (("--min-size", 20), ("--big-size", 200), ("--dup-size", 50)):
        np_.add_argument(flag, type=int, default=default, help=argparse_suppress())
    np_.add_argument("--no-files", action="store_true", help=argparse_suppress())
    np_.add_argument("--no-ai", action="store_true", help=argparse_suppress())
    np_.add_argument("--root", default=None, help=argparse_suppress())
    np_.add_argument("--provider", default=None, help=argparse_suppress())

    gp = sub.add_parser("grew", help="what took your space since last time (only reads)")
    gp.add_argument("--since", help="compare with a snapshot at least this old: 7d, 2w, 1m")
    gp.add_argument("--top", type=int, default=10, help="how many growers to list")
    gp.add_argument("--json", action="store_true", help="print the changes as JSON")

    for name, text in (("docker", "Docker's images, containers, volumes and build cache, "
                                  "one by one"),
                       ("xcode", "Xcode's DerivedData, simulators, runtimes and device "
                                 "support, one by one")):
        tp = sub.add_parser(name, help=text)
        tp.add_argument("--list", action="store_true", help="only list, don't offer to clean")
        tp.add_argument("--top", type=int, default=20, help="how many to list")
        tp.add_argument("--json", action="store_true", help="print the list as JSON")
        tp.add_argument("--dry-run", action="store_true", help="show what would happen")

    cp = sub.add_parser("compress", help="store toolchains, conda, packages and apps "
                                         "compressed: same files, less space")
    cp.add_argument("paths", nargs="*", metavar="PATH",
                    help="folders to compress (default: the usual tool and app folders)")
    cp.add_argument("--undo", action="store_true", help="store PATH's files plain again")
    cp.add_argument("--dry-run", action="store_true", help="measure only, change nothing")
    cp.add_argument("--yes", action="store_true", help="don't ask before compressing")

    hp = sub.add_parser("history", help="what epura changed, and what can be put back")
    hp.add_argument("--limit", type=int, default=10, help="how many runs to show")
    hp.add_argument("--items", type=int, default=8, help="items shown per run")
    hp.add_argument("--json", action="store_true", help="print the runs as JSON")

    up = sub.add_parser("undo", help="put back the last run's items from the Trash")
    up.add_argument("--run", metavar="ID", help="a specific run (epura history shows the ids)")
    up.add_argument("--dry-run", action="store_true", help="show what would be put back")

    rp = sub.add_parser("roots", help="the folders epura looks for projects in; add your own")
    rp.add_argument("--add", metavar="DIR", help="look for projects in this folder too")
    rp.add_argument("--remove", metavar="DIR", help="stop looking in a folder you added")

    shells = sub.add_parser("completion", help="print a Tab-completion script for your shell",
                            epilog="zsh: " + completion.HOW["zsh"] + "  ·  bash: "
                                   + completion.HOW["bash"] + "  ·  fish: "
                                   + completion.HOW["fish"])
    shells.add_argument("shell", choices=completion.SHELLS)


def argparse_suppress():
    import argparse
    return argparse.SUPPRESS


COMMANDS = {"projects": cmd_projects, "need": cmd_need, "grew": cmd_grew,
            "docker": cmd_docker, "xcode": cmd_xcode, "history": cmd_history,
            "compress": cmd_compress,
            "undo": cmd_undo, "roots": cmd_roots}


def run(args) -> int | None:
    fn = COMMANDS.get(args.cmd)
    return fn(args) if fn else None


if __name__ == "__main__":
    sys.exit(cli.main())
