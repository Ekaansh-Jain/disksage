"""Command line interface.

    epura               in a terminal: scan, show what can be freed, then offer
                        to clean right away using the same scan. When piped,
                        it's the read-only report.
    epura scan          read-only report: a summary first, `--details` for every
                        item, `--json` for scripts and agents
    epura clean         pick what to remove from a checklist: caches that rebuild
                        themselves are deleted, everything else goes to the
                        Trash. Reuses a scan from the last 10 minutes
                        (`--rescan` to scan again)
    epura models        every local model, and the ones stored by more than one app
    epura dedupe        store duplicate models once, as APFS clones
    epura compress      store toolchains, conda, packages and apps compressed on
                        disk: the same files, in 30-55% less space
    epura downloads     the loose files in ~/Downloads: copies, installers you've
                        used, and what you haven't opened in months
    epura setup         pick an AI provider for unrecognized folders (optional)
    epura doctor        show the AI provider and the local model servers it sees

Flags (scan, clean):
    --min-size MB      ignore folders smaller than this (default 20)
    --provider NAME    force local | groq | gemini
    --no-ai            built-in list only, never call an AI
    --root PATH        scan only this folder, for project folders
                       (node_modules, .venv, build…) and big files
    --dry-run          (clean) show what would happen, change nothing
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import io
import json
import os
import re
import shutil
import sys
import textwrap
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields

from . import (
    __version__,
    automatic,
    config,
    downloads,
    history,
    icloud,
    ignore,
    kinds,
    knowledge,
    llm,
    migrate,
    models,
    need,
    projects,
    space,
    term,
    tools,
    watch,
)
from .classify import annotate_known, annotate_with_ai, build_file_items, human
from .safety import (
    CANT_TELL,
    empty_trash,
    git_risk,
    in_synced_folder,
    is_safe_to_trash,
    remove_regenerable,
    tracked_file_count,
    trash,
)
from .scan import (
    CRUFT_DIR_NAMES,
    Item,
    ScanProgress,
    is_project_output,
    pinned_versions,
    project_last_touched,
    project_roots,
    scan_dirs,
    used_versions,
    walk_projects,
)

HOME = os.path.expanduser("~")
_REAL_HOME = os.path.realpath(HOME)
MB = 1024 * 1024

# What each tier means to you, in one word: CACHE rebuilds itself, COPY is an
# extra copy of a file that stays, CHECK is yours to look at, KEEP is never
# touched.
TIER_STYLE = {
    "safe":      ("green",     "CACHE"),
    "duplicate": ("magenta",   "COPY "),
    "review":    ("yellow",    "CHECK"),
    "keep":      ("dim",       "KEEP "),
}
TIER_LEGEND = ("CACHE rebuilds itself · COPY an extra copy · CHECK look before you tick it · "
               "KEEP never touched")
TIER_ORDER = {"safe": 0, "duplicate": 1, "review": 2, "keep": 3}

# `clean` reuses a scan this recent, so `scan` followed by `clean` doesn't make
# you wait twice.
SCAN_REUSE_SECONDS = 10 * 60

# Stand-in path for the checklist entry that runs Docker's own cleanup.
DOCKER_ITEM = "docker:system-prune"


def _n(count: int, word: str, plural: str | None = None) -> str:
    """'1 file', '3 files' (or the given plural: 'copy' -> 'copies')."""
    return f"{count:,} {word if count == 1 else (plural or word + 's')}"


def _v(count: int, singular: str, plural: str) -> str:
    """The verb that goes with `count`: 'stays' or 'stay'."""
    return singular if count == 1 else plural


def _console():
    try:
        from rich.console import Console
        return Console()
    except ImportError:
        return None


def _free_space() -> str:
    usage = shutil.disk_usage("/")
    return f"{human(usage.free)} free of {human(usage.total)}"


def _free_bytes() -> int:
    return shutil.disk_usage(HOME).free


def _short_path(path: str) -> str:
    """~/x instead of /Users/you/x (also when HOME sits behind a symlink)."""
    for home in (HOME, _REAL_HOME):
        if path == home:
            return "~"
        if path.startswith(home + os.sep):
            return "~" + path[len(home):]
    return path


def _display_path(it) -> str:
    if it.kind == "command":
        return " ".join(it.command) if it.command else tools.DOCKER_PRUNE.display
    return _short_path(it.path)


def _whole_tail(parts: list[str], room: int) -> list[str]:
    """As many whole names from the end of `parts` as fit in `room` columns."""
    tail: list[str] = []
    for part in reversed(parts):
        if sum(map(len, tail)) + len(tail) + len(part) > room:
            break
        tail.insert(0, part)
    return tail


def _fit(text: str, budget: int) -> str:
    """Shorten to `budget` columns by dropping the middle, never cutting a
    folder name in half. The deepest folders say the most (which project,
    which cache), so they win over the start of the path:
    …/old-react-app/node_modules, or ~/Library/…/Service Worker when the start
    still fits."""
    if len(text) <= budget:
        return text
    parts = text.split(os.sep)
    if len(parts) < 3:
        return "…" + text[-(budget - 1):]
    head = os.sep.join(parts[:2])
    with_head = _whole_tail(parts[2:], budget - len(head) - 3)   # head + "/…/" + tail
    without = _whole_tail(parts[1:], budget - 2)                 # "…/" + tail
    if with_head and len(with_head) >= len(without):
        return f"{head}{os.sep}…{os.sep}{os.sep.join(with_head)}"
    if without:
        return f"…{os.sep}{os.sep.join(without)}"
    return "…" + text[-(budget - 1):]


def _columns() -> int:
    return shutil.get_terminal_size((100, 24)).columns


def _wrap_points(text: str, width: int, hang: int, measure=len) -> list[tuple[int, int]]:
    """Where to break `text` so each line fits `width` columns, later lines
    starting `hang` columns in. Breaks only at spaces, so a path or a command
    is never split (one too long for the line gets a line of its own and runs
    past the edge, still whole for copying). Returns (start, end) slices."""
    # A `quoted command` counts as one word, so it's never split either.
    words = [(m.start(), m.end()) for m in re.finditer(r"`[^`]*`\S*|\S+", text)]
    if not words:
        return [(0, len(text))]
    spans, start, end, room = [], 0, words[0][1], width
    for w_start, w_end in words[1:]:
        if measure(text[start:w_end]) > room:
            spans.append((start, end))
            start, room = w_start, max(10, width - hang)
        end = w_end
    spans.append((start, end))
    return spans


def _hang_of(text: str) -> int:
    """Continuation lines line up under the text, not under the margin: past
    the leading spaces, and past a size column or a list marker if there is
    one ("  1.5 GB  nothing lost  …", "  1. Install …", "  ✓  The Trash …")."""
    m = re.match(r"( *(?:(?:[≈~]?[\d.,]+ ?[KMGT]?B|\d+\.|[✓!i?☁⚠️]+|→) +)?)", text)
    return len(m.group(1)) if m else 0


def _wrapping() -> bool:
    """Only wrap for a person reading a terminal; piped output keeps each line
    whole for grep and scripts."""
    return sys.stdout.isatty() and not os.environ.get("EPURA_NO_WRAP")


def _echo(*parts, hang: int | None = None, **kw) -> None:
    """print() for plain text, wrapped to the terminal with a hanging indent."""
    text = " ".join(str(p) for p in parts)
    print(text if kw.get("file") else _wrapped(text, hang), **kw)


def _wrapped(text: str, hang: int | None = None) -> str:
    if not _wrapping() or "\x1b" in text:
        return text
    out = []
    for line in text.split("\n"):
        h = _hang_of(line) if hang is None else hang
        spans = _wrap_points(line, _columns() - 1, h)
        out.extend(line[a:b] if i == 0 else " " * h + line[a:b] for i, (a, b) in enumerate(spans))
    return "\n".join(out)


def _say(con, rich_msg: str, plain_msg: str, hang: int | None = None) -> None:
    """Print rich markup (or the plain text without rich), wrapped to the
    terminal with a hanging indent and never inside a path or command."""
    if not con:
        _echo(plain_msg, hang=hang)
        return
    if not _wrapping():
        con.print(rich_msg, soft_wrap=True)
        return
    from rich.cells import cell_len
    from rich.text import Text
    for text in Text.from_markup(rich_msg).split("\n", allow_blank=True):
        h = _hang_of(text.plain) if hang is None else hang
        spans = _wrap_points(text.plain, con.width - 1, h, measure=cell_len)
        for i, (a, b) in enumerate(spans):
            piece = text[a:b]
            if i:
                piece = Text(" " * h) + piece
            con.print(piece, soft_wrap=True)


def _line(con, markup: str = "", hang: int | None = None) -> None:
    """One line of output, written once with its colors. Put names and paths
    through term.esc() first: a folder called [slug] is not a color."""
    _say(con, markup, term.plain(markup), hang=hang)


def _title(con, text: str, note: str = "") -> None:
    """What a command found, in one line, with a blank line around it."""
    _line(con, f"\n  [bold]{term.esc(text)}[/bold]"
               + (f"  [dim]{term.esc(note)}[/dim]" if note else ""), hang=2)


@contextmanager
def _status(con, text: str):
    """Show a spinner (rich) or a plain line while a slow step runs."""
    if con:
        with con.status(text) as status:
            yield status
    else:
        _echo(text)
        yield None


@contextmanager
def _live_progress(con, progress: ScanProgress, label: str):
    """A spinner with a running count of files and bytes, refreshed a few
    times a second, so a long scan never looks stuck."""
    if not con:
        _echo(f"{label}…")
        yield
        return
    with con.status(f"{label}…") as status:
        done = threading.Event()

        def refresh():
            while not done.wait(0.2):
                status.update(f"{label}… {progress.files:,} files · "
                              f"{human(progress.bytes)} counted")

        ticker = threading.Thread(target=refresh, daemon=True)
        ticker.start()
        try:
            yield
        finally:
            done.set()
            ticker.join()


@contextmanager
def _bytes_progress(con, total: int, label: str):
    """A progress bar for reading big files (hashing models). Yields a
    callback that takes the number of bytes just read."""
    if not con or total <= 0 or not con.is_terminal:
        yield lambda n: None
        return
    from rich.progress import (
        BarColumn,
        DownloadColumn,
        Progress,
        TextColumn,
        TimeRemainingColumn,
        TransferSpeedColumn,
    )
    columns = (TextColumn("{task.description}"), BarColumn(), DownloadColumn(),
               TransferSpeedColumn(), TimeRemainingColumn())
    with Progress(*columns, console=con, transient=True) as bar:
        task = bar.add_task(label, total=total)
        yield lambda n: bar.advance(task, n)


def _ago_short(ts: float) -> str:
    seconds = max(0, int(time.time() - ts))
    if seconds < 60:
        return "just now"
    minutes = seconds // 60
    return f"{minutes} minute{'s' if minutes != 1 else ''} ago"


def _seconds(s: float) -> str:
    return f"{s:.1f} s" if s < 10 else f"{s:.0f} s"


# ---- AI setup ----

def _custom_local(questionary) -> dict:
    base = questionary.text(
        "Base URL of the OpenAI-compatible server "
        "(e.g. http://localhost:11434/v1):").ask()
    if not base or not base.strip():
        return {}
    base = base.strip()
    if not base.startswith(("http://", "https://")):
        base = "http://" + base
    found = llm.list_models(base)
    if found:
        model = found[0] if len(found) == 1 else (
            questionary.select("Which model?", choices=found).ask() or found[0])
    else:
        _echo("(couldn't list models from that URL — type the model name to use)")
        model = questionary.text("Model name:").ask()
        if not model or not model.strip():
            return {}
        model = model.strip()
    return {"EPURA_PROVIDER": "local",
            "EPURA_LOCAL_BASE_URL": base, "EPURA_LOCAL_MODEL": model}


def _setup_local(questionary) -> dict:
    _echo("Scanning for local LLM servers…")
    servers = llm.detect_local_servers()
    if servers:
        labels = [f"{s['name']}  —  {s['base_url']}  ({_n(len(s['models']), 'model')})"
                  for s in servers]
        labels.append("Enter a custom URL…")
        pick = questionary.select("Found these local servers:", choices=labels).ask()
        if pick is None:
            return {}
        if pick.startswith("Enter a custom"):
            return _custom_local(questionary)
        s = servers[labels.index(pick)]
        model = s["models"][0]
        if len(s["models"]) > 1:
            model = questionary.select("Which model?", choices=s["models"]).ask() or model
        _echo(f"→ Using {s['name']} at {s['base_url']} with {model}")
        return {"EPURA_PROVIDER": "local",
                "EPURA_LOCAL_BASE_URL": s["base_url"], "EPURA_LOCAL_MODEL": model}

    _echo("No local server found on the usual ports.")
    _echo("Start one first (e.g. `ollama serve`, LM Studio, or `llama-server`).")
    if questionary.confirm("Enter a custom server URL instead?", default=False).ask():
        return _custom_local(questionary)
    return {}


def cmd_doctor(args=None) -> int:
    """Show the active provider and which local servers are reachable."""
    _echo(f"Active AI provider: {llm.describe()}")
    reminder = watch.status()
    if reminder.installed:
        _echo(f"Reminder: once a {reminder.every or 'month'}"
              + (f", but it can't run: {reminder.broken}. `epura watch` fixes it."
                 if reminder.broken else ", working."))
    _echo("Scanning local ports (Ollama, LM Studio, llama.cpp, Jan, …)…")
    servers = llm.detect_local_servers()
    if not servers:
        _echo("  no local OpenAI-compatible servers found on the usual ports.")
        return 0
    for s in servers:
        shown = ", ".join(s["models"][:3]) + (" …" if len(s["models"]) > 3 else "")
        _echo(f"  ✓ {s['name']}: {s['base_url']}  →  {shown}")
    return 0


def cmd_setup(args=None, first_run: bool = False) -> int:
    """Interactive first-run / re-run setup: pick an AI provider (or none) and,
    if needed, paste a key. Saved to the user config, never printed back."""
    if not sys.stdin.isatty():
        _echo("Run `epura setup` in an interactive terminal.")
        return 1
    try:
        import questionary
    except ImportError:
        _echo("Setup needs the `questionary` package (pip install questionary).")
        return 1

    _echo("Set up how epura identifies unknown files.\n"
          "It only ever sends file paths + sizes to the provider — never contents.\n"
          "(You can re-run this anytime with `epura setup`.)\n")

    choice = questionary.select(
        "Choose an AI provider:",
        choices=[
            "Groq — free cloud API (paste a key)",
            "Google Gemini — free cloud API (paste a key)",
            "Local — auto-detect (Ollama, LM Studio, llama.cpp, …)",
            "No AI — use the built-in knowledge base only",
        ],
    ).ask()
    if choice is None:
        _echo("Setup cancelled. Nothing saved.")
        return 1

    values: dict[str, str] = {}
    if choice.startswith("Groq"):
        key = questionary.password(
            "Paste your Groq API key (free at console.groq.com):").ask()
        if key and key.strip():
            values = {"EPURA_PROVIDER": "groq", "GROQ_API_KEY": key.strip(),
                      "EPURA_GROQ_MODEL": "openai/gpt-oss-20b"}
    elif choice.startswith("Google"):
        key = questionary.password(
            "Paste your Gemini API key (free at aistudio.google.com):").ask()
        if key and key.strip():
            values = {"EPURA_PROVIDER": "gemini", "GEMINI_API_KEY": key.strip(),
                      "EPURA_GEMINI_MODEL": "gemini-flash-latest"}
    elif choice.startswith("Local"):
        values = _setup_local(questionary)

    if not values:
        # "No AI", or a prompt left blank — record the choice so we don't ask again.
        values = {"EPURA_AI": "off"}

    path = config.save(values)
    _invalidate_scan()  # labels may change
    _echo(f"\nSaved to {path}")
    _echo(f"AI provider: {llm.describe()}")
    if not first_run:
        _echo("\nNext:  epura   (scan, then choose what to clean)")
    return 0


# ---- project folders: git-tracked or stale ----

# Project folders that rebuild from the project's own files (npm install, a
# fresh venv, the next build). Only these get pre-ticked, and only in projects
# nobody has touched for STALE_DAYS; they still go to the Trash, not deleted.
REBUILDABLE = {"node_modules", ".venv", "venv", "target", "build", "dist",
               ".next", ".nuxt", ".gradle", ".svelte-kit", ".angular", ".parcel-cache",
               ".dart_tool", ".tox", ".nox", ".build", "Pods"}
STALE_DAYS = 30


def _ago(ts: float) -> str:
    days = int((time.time() - ts) // 86400)
    if days < 1:
        return "today"
    if days < 60:
        return f"{days} day{'s' if days != 1 else ''} ago"
    if days < 730:
        return f"{days // 30} months ago"
    return f"{days // 365} years ago"


def _is_stale(it) -> bool:
    touched = getattr(it, "touched", 0.0)
    return bool(touched) and time.time() - touched > STALE_DAYS * 86400


def _flag_project_folders(items) -> None:
    """Annotate project folders (node_modules, build/, .venv, …):

    - A folder named like build output can still hold source code that git
      tracks. Flag those so they're never pre-ticked and the user sees why.
    - Otherwise note when the project was last worked on, so only stale
      projects get their rebuildable folders pre-ticked.

    The git checks are one `git ls-files` process per folder. They wait on
    git, not on Python, so they run side by side."""
    folders = [it for it in items
               if it.kind == "dir" and (os.path.basename(it.path) in CRUFT_DIR_NAMES
                                       or kinds.describe(it.path))]
    if len(folders) > 1:
        with ThreadPoolExecutor(max_workers=8) as pool:
            counts = list(pool.map(lambda it: tracked_file_count(it.path), folders))
    else:
        counts = [tracked_file_count(it.path) for it in folders]
    for it, count in zip(folders, counts, strict=True):
        name = os.path.basename(it.path)
        it.tracked = count
        if count == CANT_TELL:
            it.tier = "review"
            it.why = ("⚠ git couldn't say whether it tracks files here, so check it's "
                      "build output first")
            continue
        if it.tracked:
            it.tier = "review"
            it.why = (f"⚠ {_n(it.tracked, 'file')} here {_v(it.tracked, 'is', 'are')} tracked by git: "
                      f"this is source, not build output")
            continue
        if name in REBUILDABLE and not is_project_output(it.path):
            # Only the name matches: no package.json, Cargo.toml, pyvenv.cfg, …
            it.label = f"Folder named {name}"
            it.why = "no project files beside it, so it may not be build output"
            it.source = "name-only"   # never pre-ticked (see _default_checked)
            continue
        if kinds.irreplaceable(it.path):
            it.why = kinds.NO_LIST
        it.touched = project_last_touched(it.path)
        if it.touched and it.source == "knowledge":
            it.why = f"{it.why}; project last touched {_ago(it.touched)}"


def _flag_pinned(items, pinned: dict[str, str] | None = None) -> None:
    """Say which project asks for an old Node, Python or Rust version. Without
    `pinned`, repeat what an earlier scan found."""
    for it in items:
        if pinned is not None:
            it.pinned = pinned.get(it.path, "")
        if it.pinned:
            it.why = f"{_short_path(it.pinned)} asks for this version; removing it breaks that project"


def _default_checked(it) -> bool:
    # Pre-tick only the low-risk items: knowledge-base safe caches. Duplicates
    # start unchecked: two identical files in different projects may each be
    # used by code, so the user decides. Review and AI-tagged items start
    # unchecked so the user opts in, and so does anything git tracks.
    if getattr(it, "tracked", 0) or getattr(it, "in_use", ""):
        return False
    if it.tier == "safe":
        return it.source != "ai"
    # Rebuildable project folders, in projects nobody has touched for a month.
    return (it.tier == "review" and it.source == "knowledge" and it.kind == "dir"
            and os.path.basename(it.path) in REBUILDABLE and _is_stale(it)
            and not kinds.irreplaceable(it.path))


def _deletes_directly(it) -> bool:
    """Caches that rebuild themselves (SAFE in the built-in list) are deleted
    outright: in the Trash they'd free nothing until it's emptied. Anything
    that could be yours (REVIEW, duplicates, AI-labelled items) goes to the
    Trash instead."""
    return it.tier == "safe" and it.source == "knowledge" and not getattr(it, "tracked", 0)


def _rebuildable_project_folder(it) -> bool:
    """A node_modules, venv, build, … folder that the built-in list recognised
    and that belongs to a real project (not one that only shares the name), with
    nothing in it that git tracks."""
    return (it.kind == "dir" and it.tier == "review" and it.source == "knowledge"
            and os.path.basename(it.path) in REBUILDABLE and not getattr(it, "tracked", 0)
            and not kinds.irreplaceable(it.path))


def _deletes_in_synced_folder(it) -> bool:
    """Rebuildable project folders inside iCloud Drive (or Dropbox, …) are
    deleted directly instead of going to the Trash. Moving tens of thousands of
    files out of a synced folder waits on the sync service, sometimes for good,
    and the Trash wouldn't give back anything the project can't rebuild."""
    return _rebuildable_project_folder(it) and in_synced_folder(it.path)


# How long one item may take before `clean` says what it's waiting for.
SLOW_ITEM_SECONDS = 30


def _run_watched(fn, path: str, con, label: str, warn_after: float | None = None):
    """Run fn(path) in a background thread so a call stuck inside macOS can't
    freeze the whole clean: after `warn_after` seconds, say what it's waiting
    for, and Ctrl+C still works (the stuck call is abandoned, not half-done: a
    move to the Trash happens completely or not at all)."""
    warn_after = SLOW_ITEM_SECONDS if warn_after is None else warn_after
    box: dict = {}

    def work():
        try:
            box["result"] = fn(path)
        except BaseException as exc:   # handed back to the caller below
            box["error"] = exc

    worker = threading.Thread(target=work, daemon=True)
    started = time.monotonic()
    warned = False
    with _status(con, label):
        worker.start()
        while worker.is_alive():
            worker.join(0.25)
            if not warned and worker.is_alive() and time.monotonic() - started > warn_after:
                warned = True
                where = ("it's in iCloud Drive, and macOS is waiting on iCloud"
                         if in_synced_folder(path) else "macOS hasn't finished moving it")
                _line(con, f"  [{term.CHECK}]Still working on {term.esc(_short_path(path))}: "
                           f"{where}. Press Ctrl+C to stop; nothing is half-moved.[/{term.CHECK}]",
                      hang=2)
    if "error" in box:
        raise box["error"]
    return box.get("result")


# ---- scanning ----

@dataclass
class ScanResult:
    items: list
    files_seen: int = 0
    seconds: float = 0.0
    created: float = field(default_factory=time.time)
    cloud_only_files: int = 0
    cloud_only_bytes: int = 0
    unknown_count: int = 0        # folders neither the built-in list nor the AI identified
    unknown_bytes: int = 0
    suggest_setup: bool = False   # no AI configured, and it could have helped
    docker: tools.DockerReport | None = None
    dupes: models.DuplicateEstimate | None = None
    options: dict = field(default_factory=dict)


def _scan_options(args) -> dict:
    """What a reused scan must have been run with."""
    return {
        "min_size": args.min_size, "big_size": args.big_size, "dup_size": args.dup_size,
        "no_files": bool(args.no_files), "no_ai": bool(args.no_ai),
        "root": os.path.realpath(args.root) if args.root else None,
        "provider": os.environ.get("EPURA_PROVIDER", ""),
    }


def _estimate_model_duplicates() -> models.DuplicateEstimate | None:
    """Fast (no file is read), and optional: a failure here must never cost the
    user their scan."""
    try:
        return models.estimate_duplicates(models.all_model_files())
    except Exception:
        return None


def _print_provider_banner(con) -> None:
    cfg = llm.resolve()
    if cfg:
        msg = (f"AI: {cfg['name']} ({cfg['model']}) labels folders the built-in list "
               f"doesn't know. It sees only paths and sizes, never file contents.")
        _say(con, f"[dim]{msg}[/dim]", msg)


def _scan_local(args, progress):
    """Shared offline walk for the terminal and desktop. Call _flag_pinned
    once the folders are labelled: it says which project needs a version."""
    roots = [args.root] if args.root else project_roots()
    file_min = None if args.no_files else args.dup_size * MB
    with icloud.no_downloads():
        walk = walk_projects(roots, file_min=file_min, progress=progress)
        if not args.root:
            # Projects kept anywhere else: their build files, but none of the
            # files around them (Downloads has a command of its own).
            more = walk_projects(projects.elsewhere())
            walk.cruft = list(dict.fromkeys([*walk.cruft, *more.cruft]))
            walk.pins = list(dict.fromkeys([*walk.pins, *more.pins]))
        dirs = scan_dirs(min_size=args.min_size * MB, root=args.root,
                         cruft=walk.cruft, progress=progress,
                         only=getattr(args, "only", None),
                         measure=getattr(args, "measure", None),
                         shared=getattr(args, "shared", None))
        # A virtualenv stops working without the very Python it was made with.
        envs = [p for p in walk.cruft if kinds.is_env(p)]
        pinned = {**used_versions([*envs, *projects.tool_envs()]), **pinned_versions(walk.pins)}
    for it in dirs:
        it.pinned = pinned.get(it.path, "")
    return walk, dirs


def _scan(args, con) -> ScanResult:
    """Scan, classify and remember the result for `clean`."""
    _print_provider_banner(con)
    progress = ScanProgress()
    with ThreadPoolExecutor(max_workers=2) as side:
        # Docker and the model stores are asked in parallel with the file scan.
        # (A --root scan is about one folder, so skip them there.)
        docker_job = None if args.root else side.submit(tools.docker_report)
        dupes_job = None if args.root else side.submit(_estimate_model_duplicates)
        with _live_progress(con, progress, "Scanning"):
            walk, dir_items = _scan_local(args, progress)
        docker = docker_job.result() if docker_job else None
        dupes = dupes_job.result() if dupes_job else None

    unknown = annotate_known(dir_items)
    _flag_project_folders(dir_items)
    _flag_pinned(dir_items)
    provider = None if args.no_ai else llm.resolve()
    if unknown and provider:
        with _status(con, f"Identifying {_n(len(unknown), 'unrecognized folder')} "
                          f"with {provider['name']}…"):
            outcome = annotate_with_ai(unknown)
        if outcome.ok:
            _say(con, f"[green]✓ Identified {outcome.labeled}/{outcome.total} unknown "
                      f"{_v(outcome.total, 'folder', 'folders')} with {provider['name']}.[/green]",
                 f"Identified {outcome.labeled}/{outcome.total} unknown folders "
                 f"with {provider['name']}.")
        else:
            _say(con, f"[yellow]⚠ AI unavailable: {outcome.message}. "
                      f"{_n(outcome.total, 'folder')} {_v(outcome.total, 'stays', 'stay')} for you to check.[/yellow]",
                 f"AI unavailable: {outcome.message}. {_n(outcome.total, 'folder')} "
                 f"{_v(outcome.total, 'stays', 'stay')} for you to check.")

    file_items = (build_file_items(walk.files, big_min=args.big_size * MB)
                  if not args.no_files else [])
    items = dir_items + file_items
    still_unknown = [i for i in items if i.source == "unknown"]
    result = ScanResult(
        items=items, files_seen=progress.files, seconds=progress.seconds,
        cloud_only_files=walk.cloud_only_files, cloud_only_bytes=walk.cloud_only_bytes,
        unknown_count=len(still_unknown), unknown_bytes=sum(i.size for i in still_unknown),
        suggest_setup=(bool(still_unknown) and not args.no_ai and provider is None
                       and not llm.ai_off()),  # after "No AI", don't ask again
        docker=docker, dupes=dupes, options=_scan_options(args))
    _line(con, f"  [dim]Scanned {progress.files:,} files in {_seconds(progress.seconds)}.[/dim]")
    _save_scan(result)
    return result


# ---- remembering the last scan ----

def _scan_cache_path() -> str:
    return os.path.join(models.STATE_DIR, "last-scan.json")


def _save_scan(result: ScanResult) -> None:
    data = {
        "version": __version__,
        "created": result.created,
        "options": result.options,
        "files_seen": result.files_seen,
        "seconds": result.seconds,
        "cloud_only_files": result.cloud_only_files,
        "cloud_only_bytes": result.cloud_only_bytes,
        "unknown_count": result.unknown_count,
        "unknown_bytes": result.unknown_bytes,
        "suggest_setup": result.suggest_setup,
        "docker": ({"rows": [list(r) for r in result.docker.rows],
                    "reclaimable": result.docker.reclaimable} if result.docker else None),
        "dupes": asdict(result.dupes) if result.dupes else None,
        "items": [asdict(i) for i in result.items],
    }
    path = _scan_cache_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        # It lists paths on your disk: readable by you only.
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except OSError:
        pass  # remembering is a convenience; never fail a scan over it


def _invalidate_scan() -> None:
    with contextlib.suppress(OSError):
        os.remove(_scan_cache_path())


_ITEM_FIELDS = {f.name for f in fields(Item)}


def _rederive(items: list) -> None:
    """Tiers come from the rules, never from the saved file: only paths and
    sizes are reused. An old or edited file can't make anything SAFE."""
    for it in items:
        if it.kind == "dir" and it.source == "knowledge":
            hit = knowledge.look_up(it.path)
            if hit:
                it.tier, it.label, it.why = hit.tier, hit.label, hit.why
            else:
                it.tier, it.label, it.why, it.source = (
                    "review", "unrecognized", "not in knowledge base", "unknown")
        elif it.kind == "duplicate":
            it.tier = "duplicate"
        elif it.tier != "keep":
            it.tier = "review"
        it.tracked, it.touched = 0, 0.0
    _flag_project_folders(items)
    _flag_pinned(items)


def _load_scan(args) -> ScanResult | None:
    """The last scan, if it's recent, was made with the same options, and by
    this version. Items whose files are gone are dropped."""
    try:
        with open(_scan_cache_path()) as f:
            data = json.load(f)
        if data.get("version") != __version__ or data.get("options") != _scan_options(args):
            return None
        created = float(data.get("created", 0))
        if not 0 <= time.time() - created <= SCAN_REUSE_SECONDS:
            return None
        items = []
        for raw in data.get("items", []):
            if not isinstance(raw, dict):
                continue
            it = Item(**{k: v for k, v in raw.items() if k in _ITEM_FIELDS})
            # Only plain absolute paths that still exist; scans never produce "..".
            if (isinstance(it.path, str) and os.path.isabs(it.path)
                    and os.path.normpath(it.path) == it.path and os.path.lexists(it.path)
                    and isinstance(it.size, int)):
                items.append(it)
        _rederive(items)
        docker = data.get("docker")
        dupes = data.get("dupes")
        return ScanResult(
            items=items, files_seen=int(data.get("files_seen", 0)),
            seconds=float(data.get("seconds", 0)), created=created,
            cloud_only_files=int(data.get("cloud_only_files", 0)),
            cloud_only_bytes=int(data.get("cloud_only_bytes", 0)),
            unknown_count=int(data.get("unknown_count", 0)),
            unknown_bytes=int(data.get("unknown_bytes", 0)),
            suggest_setup=bool(data.get("suggest_setup")),
            docker=(tools.DockerReport(tuple(tuple(r) for r in docker["rows"]),
                                       int(docker["reclaimable"])) if docker else None),
            dupes=models.DuplicateEstimate(**dupes) if dupes else None,
            options=data["options"])
    except (OSError, ValueError, TypeError, KeyError):
        return None


# ---- the summary: what can be freed, grouped by what it costs you ----

@dataclass
class Bucket:
    key: str
    size: int
    effect: str
    what: str
    approx: bool = False   # an estimate (duplicate models matched by size, not yet hashed)
    items: int = 0

    @property
    def count(self) -> str:
        return f"{_n(self.items, 'item')}, " if self.items else ""


# The groups, as the app names them: what each is, and what cleaning it means.
# The first three can go without you missing anything.
PARTS = {
    "now": (term.SAFE, "Caches", "apps make these again"),
    "dedupe": (term.SAFE, "Extra copies of AI models", "nothing is deleted: epura dedupe"),
    "stale": (term.SAFE, "Old project build files", "your next build makes them"),
    "models": (term.CHECK, "AI models", "you'd download them again"),
    "docker": (term.CHECK, "Docker and Xcode", "cleaned by their own commands"),
    "leftover": (term.CHECK, "Left by removed apps", "may hold settings or saves"),
    "judge": (term.CHECK, "Everything else", "look before you tick it"),
}
SAFE_PARTS = ("now", "dedupe", "stale")


def _model_stores() -> set[str]:
    return {os.path.realpath(p) for p in models.model_dirs().values()}


def _bucket_of(it, stores: set[str]) -> str:
    if it.kind == "command":
        return "docker"
    if it.source == "leftover":
        return "leftover"
    if _deletes_directly(it):
        return "now"
    if _default_checked(it):
        return "stale"
    if it.kind == "dir":
        real = os.path.realpath(it.path)
        if any(real == s or real.startswith(s + os.sep) for s in stores):
            return "models"
    return "judge"


def _actionable(result: ScanResult) -> list:
    return [i for i in result.items if i.tier in ("safe", "duplicate", "review")]


def _buckets(result: ScanResult) -> tuple[list[Bucket], list]:
    """The summary lines, plus the items left alone (KEEP).

    Duplicate models live inside the model folders, so "nothing deleted"
    (dedupe) and "re-download" (deleting models) split those folders' bytes
    instead of counting them twice."""
    stores = _model_stores()
    groups: dict[str, list] = {"now": [], "stale": [], "models": [], "leftover": [],
                               "judge": []}
    kept = []
    for it in result.items:
        if it.tier == "keep":
            kept.append(it)
        elif it.tier in ("safe", "duplicate", "review"):
            groups[_bucket_of(it, stores)].append(it)

    def total(key):
        return sum(i.size for i in groups[key])

    buckets = []
    if groups["now"]:
        n = len(groups["now"])
        buckets.append(Bucket("now", total("now"), "nothing lost",
                              f"{n} cache{'s' if n != 1 else ''} that rebuild themselves"))
    dedupe = result.dupes.reclaimable if result.dupes else 0
    if dedupe:
        n = result.dupes.groups
        buckets.append(Bucket("dedupe", dedupe, "nothing deleted",
                              f"{n} model{'s' if n != 1 else ''} stored by more than one app"
                              f" · epura dedupe", approx=not result.dupes.exact))
    if groups["stale"]:
        n = len(groups["stale"])
        projects = len({os.path.dirname(i.path) for i in groups["stale"]})
        buckets.append(Bucket("stale", total("stale"), "rebuild if needed",
                              f"{n} folder{'s' if n != 1 else ''} in {projects} "
                              f"project{'s' if projects != 1 else ''} untouched for "
                              f"{STALE_DAYS}+ days"))
    models_rest = max(0, total("models") - dedupe) if groups["models"] else 0
    if models_rest:
        buckets.append(Bucket("models", models_rest, "re-download if needed",
                              "the local models themselves · epura models"))
    docker = result.docker.reclaimable if result.docker else 0
    if docker:
        buckets.append(Bucket("docker", docker, "Docker's own cleanup",
                              "unused images, containers and build cache"))
    if groups["leftover"]:
        n = len(groups["leftover"])
        names = ", ".join(os.path.basename(i.path) for i in
                          sorted(groups["leftover"], key=lambda i: -i.size)[:3])
        buckets.append(Bucket("leftover", total("leftover"), "app is gone",
                              f"{n} folder{'s' if n != 1 else ''} no installed app uses: "
                              f"{names}{'…' if n > 3 else ''}"))
    if groups["judge"]:
        judge = sorted(groups["judge"], key=lambda i: -i.size)
        labels = list(dict.fromkeys(i.label for i in judge if i.label))
        examples = ", ".join(labels[:2]) + ("…" if len(labels) > 2 else "")
        n = len(judge)
        buckets.append(Bucket("judge", total("judge"), "yours to judge",
                              f"{n} other item{'s' if n != 1 else ''}"
                              + (f": {examples}" if examples else "")))
    for b in buckets:
        b.items = len(groups.get(b.key, ())) or (result.dupes.groups if b.key == "dedupe" else 0)
    return buckets, kept


def _item_notes(it) -> list[str]:
    """A short note for the biggest-items list, longest wording first."""
    if it.kind == "duplicate" and it.original:
        return [f"same as {_short_path(it.original)}", "duplicate"]
    if getattr(it, "pinned", ""):
        name = os.path.basename(it.pinned)
        return [f"{name} asks for this version", f"needed by {name}"]
    if getattr(it, "tracked", 0):
        return ["git couldn't check it" if it.tracked == CANT_TELL else "tracked by git"]
    if it.touched and (os.path.basename(it.path) in REBUILDABLE or kinds.describe(it.path)):
        return [f"last touched {_ago(it.touched)}", _ago(it.touched)]
    return []


def _path_and_note(it, room: int) -> tuple[str, str]:
    """Fit a path and its note into `room` columns. The path matters more (it
    says which project or cache), so the note gets shorter, then disappears,
    before the path is shortened."""
    path = _display_path(it)
    for note in _item_notes(it):
        if len(path) + len(note) + 3 <= room:
            return path, note
    return _fit(path, room), ""


def _print_summary(result: ScanResult, con, top: int = 8) -> None:
    buckets, kept = _buckets(result)
    # The headline counts only what epura can vouch for. What's worth a look
    # (app data, your own big files, AI guesses) is listed apart, not promised.
    sure = [b for b in buckets if b.key in SAFE_PARTS]
    apart = [b for b in buckets if b.key not in SAFE_PARTS]
    free, total = _free_bytes(), shutil.disk_usage(HOME).total
    can_go = sum(b.size for b in sure)
    approx = "≈" if any(b.approx for b in sure) else ""
    root = result.options.get("root")
    if sure:
        headline = f"{approx}{human(can_go)} can go safely"
    elif buckets:
        headline = "Nothing here that rebuilds itself"
    else:
        headline = "Nothing worth cleaning"
    _title(con, headline + (f" in {_short_path(root)}" if root else ""),
           f"{human(free)} free of {human(total)}")
    if con and con.is_terminal and not root:
        _line(con, "\n  " + term.disk_bar(total, free, can_go, _columns()))
        _line(con, "  [blue]━[/blue] [dim]in use[/dim]   "
                   + (f"[{term.SAFE}]━[/{term.SAFE}] [dim]can go[/dim]   " if can_go else "")
                   + "[dim]─ free[/dim]")
    if not buckets:
        _line(con, "\n  Only smaller things are left. `--min-size 5` shows those too.")
    for heading, group in (("Safe to remove", sure), ("Check first", apart)):
        if not group:
            continue
        tone = term.SAFE if group is sure else term.CHECK
        _line(con, f"\n  [bold {tone}]{heading}[/bold {tone}]")
        for b in group:
            _, name, means = PARTS[b.key]
            size = ("≈" if b.approx else "") + human(b.size)
            _line(con, f"  {name:<26} {size:>9}   [dim]{term.esc(b.count + means)}[/dim]", hang=40)
    if kept:
        _line(con, f"\n  [dim]{'Left alone':<26} {human(sum(i.size for i in kept)):>9}   "
                   f"your own data[/dim]", hang=40)

    biggest = sorted(_actionable(result), key=lambda i: -i.size)[:top]
    if biggest:
        width = max(40, _columns())
        _line(con, "\n  [bold]Biggest items[/bold]")
        for it in biggest:
            path, note = _path_and_note(it, max(12, width - 42))
            _line(con, f"  {term.esc(term.pad(it.label, 26))} {human(it.size):>9}   "
                       f"[dim]{term.esc(path + (f' · {note}' if note else ''))}[/dim]", hang=40)

    notes = []
    if result.suggest_setup and result.unknown_count:
        n = result.unknown_count
        notes.append(f"{n} folder{'s' if n != 1 else ''} ({human(result.unknown_bytes)}) aren't "
                     f"in the built-in list. `epura setup` lets an AI identify them "
                     f"(it sees only paths and sizes).")
    if result.cloud_only_files:
        notes.append(f"Skipped {_n(result.cloud_only_files, 'file')} "
                     f"({human(result.cloud_only_bytes)}) that are only in iCloud or another "
                     f"cloud drive: deleting them wouldn't free space here.")
    if not result.options.get("root"):
        count, size = downloads.quick_count()
        if count >= 20:
            notes.append(f"~/Downloads has {count} loose files ({human(size)}). "
                         f"`epura downloads` finds the copies, the installers you've "
                         f"used, and what you haven't touched in months.")
    # (Not for a --root scan: that's about one folder, and these aren't.)
    tips = ([] if result.options.get("root")
            else [c.display for c in tools.available() if c.tool != "docker"])
    if tips:   # one per line, so a command is never broken across two
        notes.append("Your tools' own cleanups (they keep what you still use):\n"
                     + "\n".join(f"  {t}" for t in tips))
    if notes:
        _echo()
        for note in notes:
            _line(con, "\n".join(f"  [dim]{term.esc(part)}[/dim]" for part in note.split("\n")))


def _print_report(items, con) -> None:
    """Every item (`scan --details`): what it is, then why and where."""
    items = sorted(items, key=lambda i: (TIER_ORDER.get(i.tier, 3), -i.size))
    if not con:
        for it in items:
            _, tag = TIER_STYLE[it.tier]
            _echo(f"{tag} {human(it.size):>9}  {it.label:22}  {_short_path(it.path)}")
        return
    _line(con)
    for it in items:
        style, tag = TIER_STYLE[it.tier]
        ai = "  [dim]named by AI[/dim]" if it.source == "ai" else ""
        _line(con, f"  [{style}]{tag}[/{style}] {human(it.size):>9}  {term.esc(it.label)}{ai}")
        _line(con, f"                   [dim]{term.esc(_short_path(it.path))}[/dim]", hang=19)
        if it.why:
            _line(con, f"                   [dim]{term.esc(it.why)}[/dim]", hang=19)
    _line(con, f"\n  [dim]{TIER_LEGEND}[/dim]", hang=2)


def _print_docker_rows(report: tools.DockerReport) -> None:
    _echo(f"  {'':12}{'size':>12}{'reclaimable':>20}")
    for kind, size, reclaimable in report.rows:
        _echo(f"  {kind:<12}{size:>12}{reclaimable:>20}")


# ---- commands ----

def cmd_scan(args) -> int:
    con = _console()
    result = _scan(args, con)
    if args.details:
        _print_report(result.items, con)
        if result.docker:
            _echo("\nDocker (inside its own disk image):")
            _print_docker_rows(result.docker)
    _print_summary(result, con, top=0 if args.details else 8)
    _line(con, "\n  Nothing was changed. `epura clean` lets you choose what to remove"
               + ("." if args.details else ", and `--details` lists every item."), hang=2)
    return 0


def cmd_home(args) -> int:
    """`epura` in a terminal: scan, summarize, then clean using the same scan."""
    con = _console()
    result = _scan(args, con)
    _print_summary(result, con)
    if not _actionable(result) and not (result.docker and result.docker.reclaimable):
        return 0
    safe = [i for i in _actionable(result) if _default_checked(i)]
    _line(con, "\n  [bold]Enter[/bold]  choose what to clean")
    if safe:
        _line(con, f"  [bold]s[/bold]      clean just the safe ones: {_n(len(safe), 'item')}, "
                   f"{human(sum(i.size for i in safe))}")
    _line(con, "  [bold]q[/bold]      stop here")
    answer = _ask("\n  Nothing is removed until you type 'yes'. ", stop="q")
    if answer in ("s", "safe") and safe:
        return _confirm_and_clean(safe, args, con, result)
    if answer in ("q", "n", "no", "quit", "stop", "exit"):
        _echo("  Nothing changed. `epura clean` picks up from this scan for the next "
              f"{SCAN_REUSE_SECONDS // 60} minutes.")
        return 0
    return _clean(result, args, con)


def cmd_clean(args) -> int:
    con = _console()
    result = None if args.rescan else _load_scan(args)
    if result:
        _line(con, f"  [dim]Using the scan from {_ago_short(result.created)}. "
                   "Add --rescan to scan again.[/dim]")
    else:
        result = _scan(args, con)
    return _clean(result, args, con)


def _docker_item(result: ScanResult):
    report = result.docker
    if not report or report.reclaimable <= 0:
        return None
    return Item(path=DOCKER_ITEM, size=report.reclaimable, kind="command", tier="review",
                label="Docker cleanup", why=tools.DOCKER_PRUNE.removes, source="docker")


def _clean(result: ScanResult, args, con) -> int:
    actionable = _actionable(result)
    docker = _docker_item(result)
    if docker:
        actionable.append(docker)
    if not actionable:
        _echo("Nothing to clean.")
        return 0

    queue = _select_tui(actionable) if _tui_available() else _select_prompts(actionable)
    if not queue:
        _echo("\n  Nothing chosen. Nothing was changed.")
        return 0
    return _confirm_and_clean(queue, args, con, result)


def _did(con, ok: bool | None, what: str, name: str, note: str = "") -> None:
    """One finished step: ✓ done, ✗ failed, · left alone."""
    mark = {True: f"[{term.SAFE}]✓[/{term.SAFE}]", False: "[red]✗[/red]", None: "[dim]·[/dim]"}[ok]
    _line(con, f"  {mark}  {what}: {term.esc(name)}"
               + (f"  [dim]{term.esc(note)}[/dim]" if note else ""), hang=5)


# How many of the ticked items the last look lists before it sums up the rest.
REVIEW_ROWS = 12


def _confirm_and_clean(queue: list, args, con, result: ScanResult | None = None,
                            command: str = "clean") -> int:
    """Show what's about to happen to the ticked items, ask for 'yes', then
    delete caches, trash the rest, and report the measured change."""
    # ---- final review + one explicit confirmation before anything moves ----
    deletes = [i for i in queue if _deletes_directly(i)]
    synced = [i for i in queue if i not in deletes and _deletes_in_synced_folder(i)]
    commands = [i for i in queue if i.kind == "command"]
    trashes = [i for i in queue if i not in deletes and i not in synced and i not in commands]
    _title(con, f"About to clean {_n(len(queue), 'item')}, {human(sum(i.size for i in queue))}")
    risky = 0
    for heading, note, group in (
            ("Deleted now", "apps make these again", deletes),
            ("Deleted now", "in iCloud Drive, where the Trash can stall; your next build "
                            "makes them", synced),
            ("To the Trash", "`epura undo` puts them back", trashes),
            ("Run", "each tool cleans up after itself", commands)):
        if not group:
            continue
        _line(con, f"\n  [bold]{heading}[/bold]  [dim]{note}[/dim]", hang=2)
        warned: list[tuple[Item, list[str]]] = []
        for it in group:
            risk = git_risk(it.path) if it.kind == "dir" else None
            if getattr(it, "tracked", 0) == CANT_TELL:
                risk = risk or "git couldn't say whether it tracks files here"
            elif getattr(it, "tracked", 0):
                tracked = f"{_n(it.tracked, 'file')} tracked by git: source, not build output"
                risk = f"{risk}; {tracked}" if risk else tracked
            risky += bool(risk)
            cloud = (group is trashes and in_synced_folder(it.path))
            warned.append((it, [w for w in (
                risk, "in iCloud Drive: removed from all your devices, and moving it may "
                      "take minutes" if cloud else "") if w]))
        # A long list is mostly what you just ticked: the big ones are enough,
        # but nothing with a warning is ever left out.
        big = {id(it) for it in sorted(group, key=lambda i: -i.size)[:REVIEW_ROWS]}
        shown = [(it, w) for it, w in warned if w or id(it) in big or len(group) <= REVIEW_ROWS + 2]
        for it, warnings in shown:
            _line(con, f"    {human(it.size):>9}  {term.esc(term.pad(it.label, 26))}  "
                       f"[dim]{term.esc(_display_path(it))}[/dim]", hang=43)
            for w in warnings:
                _line(con, f"               [{term.CHECK}]{term.esc(w)}[/{term.CHECK}]", hang=15)
        if len(shown) < len(group):
            rest = sum(i.size for i in group) - sum(i.size for i, _ in shown)
            _line(con, f"    {human(rest):>9}  [dim]in {_n(len(group) - len(shown), 'smaller item')}[/dim]")
    if risky:
        _line(con, f"\n  [{term.CHECK}]Look at the {_n(risky, 'item')} with a git warning "
                   f"before you go on.[/{term.CHECK}]", hang=2)
    if synced or any(in_synced_folder(i.path) for i in trashes):
        _line(con, "\n  [dim]iCloud may take a while to sync the change and give the space "
                   "back.[/dim]", hang=2)

    if getattr(args, "dry_run", False):
        _echo("\n  Dry run: nothing was deleted or moved.")
        return 0

    if _ask(f"\n  Type 'yes' to clean {_v(len(queue), 'it', 'them')}: ") != "yes":
        _echo("  Nothing was changed.")
        return 0

    free_before = _free_bytes()
    trashed = done = 0
    run = history.Run(command)
    try:
        for n, it in enumerate(queue, 1):
            step = f"{n}/{len(queue)} · {_display_path(it)} ({human(it.size)})"
            if it.kind == "command":
                cmd = (tools.NativeCleanup(it.command[0], tuple(it.command), it.why)
                       if it.command else tools.DOCKER_PRUNE)
                with _status(con, f"Running {cmd.display}…"):
                    ok, last = tools.run(cmd)
                _did(con, ok, "ran" if ok else "FAILED", cmd.display, last)
                if ok:
                    run.record("ran", cmd.display, it.size, it.label)
                done += 1
                continue
            if not os.path.lexists(it.path):
                _did(con, None, "already gone", _short_path(it.path), "removed since the scan")
                continue
            ok, reason = is_safe_to_trash(it.path)   # safety floor, re-checked at execution
            if not ok:
                _did(con, None, "skipped (protected)", _short_path(it.path), reason)
                continue
            try:
                if it in deletes or it in synced:
                    _run_watched(remove_regenerable, it.path, con, f"Deleting {step}…")
                    run.record("deleted", it.path, it.size, it.label)
                    _did(con, True, "deleted", _short_path(it.path), human(it.size))
                else:
                    landed = _run_watched(trash, it.path, con, f"Moving to the Trash {step}…")
                    run.record("trashed", it.path, it.size, it.label, trash_path=landed or "")
                    trashed += it.size
                    _did(con, True, "trashed", _short_path(it.path), human(it.size))
                done += 1
            except Exception as e:
                _did(con, False, "FAILED", _short_path(it.path), str(e))
    except KeyboardInterrupt:
        _echo(f"\nStopped after {done} of {_n(len(queue), 'item')}. Nothing else was changed.")
        _invalidate_scan()
        _report_freed(free_before, trashed, offer_empty=False)
        return 130

    _invalidate_scan()  # the disk changed; the next clean should scan again
    _report_freed(free_before, trashed)
    # (Not after removing models: the estimate counted the ones that just went.)
    stores = _model_stores()
    if (result and result.dupes and result.dupes.reclaimable
            and not any(_bucket_of(i, stores) == "models" for i in queue)):
        _echo(f"  Next: `epura dedupe` frees {human(result.dupes.reclaimable)} more by storing "
              "the same AI model once. Nothing is deleted.")
    return 0


def _ask(prompt: str, stop: str = "n") -> str:
    """What was typed, in lower case. Ctrl-C and Ctrl-D answer `stop`."""
    trailing = prompt[len(prompt.rstrip(" ")):]
    try:
        return input(_wrapped(prompt.rstrip(" ")) + trailing).strip().lower()
    except (EOFError, KeyboardInterrupt):
        _echo()
        return stop


def _is_interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _tui_available() -> bool:
    return _is_interactive() and term.can_draw()


def _item_choice(it) -> term.Choice:
    """A checklist line for one thing a scan found."""
    if it.kind == "command":
        after = "Runs the tool's own command"
    elif _deletes_directly(it) or _deletes_in_synced_folder(it):
        after = "Deleted now"
    else:
        after = "Goes to the Trash"
    why = f"named by AI: {it.why}" if it.source == "ai" and it.why else it.why
    return term.Choice(value=it, name=it.label or "Unknown folder", size=it.size,
                       note=_display_path(it), path="" if it.kind == "command" else it.path,
                       why=". ".join(p for p in (why.rstrip("."), after) if p) + ".",
                       ticked=_default_checked(it))


def _select_tui(actionable) -> list:
    """The checklist, in the summary's groups and order."""
    stores = _model_stores()
    sections: dict[str, list] = {key: [] for key in PARTS}
    for it in actionable:
        sections[_bucket_of(it, stores)].append(it)
    groups = [term.Group(PARTS[key][1], PARTS[key][2],
                         [_item_choice(it) for it in sorted(found, key=lambda i: -i.size)],
                         tone=PARTS[key][0])
              for key, found in sections.items() if found]
    return term.ask(term.Checklist("Choose what to clean", groups, shorten=_fit)) or []


def _select_prompts(actionable):
    """Fallback selection: bulk prompts + per-item y/N (used when no TTY)."""
    queue = []
    safe_bulk = [i for i in actionable if _default_checked(i) and _deletes_directly(i)]
    dups = [i for i in actionable if i.tier == "duplicate"]
    rest = [i for i in actionable if i not in safe_bulk and i not in dups]

    if safe_bulk:
        total = sum(i.size for i in safe_bulk)
        if _ask(f"\nDelete all {len(safe_bulk)} known caches that rebuild themselves "
                f"({human(total)})? [y/N] ") == "y":
            queue.extend(safe_bulk)
    if dups:
        total = sum(i.size for i in dups)
        if _ask(f"\nMove {len(dups)} DUPLICATE extra copies ({human(total)}) to Trash? "
                f"One original of each is always kept. [y/N] ") == "y":
            queue.extend(dups)
    for it in rest:
        tag = TIER_STYLE[it.tier][1].strip() + (" 🤖" if it.source == "ai" else "")
        verb = ("Run this?" if it.kind == "command"
                else "Delete this? (in iCloud Drive; it rebuilds)" if _deletes_in_synced_folder(it)
                else "Trash this?")
        if _ask(f"{tag}  {human(it.size):>9}  {it.label}\n  {_display_path(it)}\n"
                f"  {verb} [y/N] ") == "y":
            queue.append(it)
    return queue


def _report_freed(free_before: int, trashed: int, offer_empty: bool = True) -> None:
    """The only number worth trusting: how much free space actually changed."""
    con = _console()
    gained = max(0, _free_bytes() - free_before)
    if gained or not trashed:
        _line(con, f"\n  [bold {term.SAFE}]Free space went up by {human(gained)}[/bold {term.SAFE}]"
                   f"  [dim]measured. {_free_space()}[/dim]", hang=2)
    else:
        _line(con, "\n  Free space hasn't changed yet: what you cleaned is in the Trash.", hang=2)
    if trashed:
        _line(con, f"  {human(trashed)} is in the Trash, and frees its space when the Trash is "
                   "emptied. `epura undo` puts it back.", hang=2)
        if offer_empty and sys.platform == "darwin" and _ask(
                "  Empty the Trash now? That removes everything in it for good. [y/N] ") == "y":
            ok, err = empty_trash()
            if ok:
                gained = max(0, _free_bytes() - free_before)
                _echo(f"  Trash emptied. Free space is up by {human(gained)} in total.")
            else:
                _echo(f"  The Trash wasn't emptied: {_trash_error(err)} "
                      "You can empty it yourself: right-click the Trash in the Dock.")
    elif not gained:
        _echo("  Less than you expected? `epura why` shows what can hold on to space.")


def _trash_error(err: str) -> str:
    """What Finder's AppleScript error means, in words."""
    if "-1743" in err or "Not authorized" in err:
        return ("macOS didn't let epura control Finder. Allow your terminal in System "
                "Settings > Privacy & Security > Automation > Finder.")
    if "-128" in err:
        return "it was cancelled (a Finder dialog was closed, or the permission prompt declined)."
    if "-8003" in err or "in use" in err.lower():
        return "something in it is still in use by an app."
    return f"Finder said: {err or 'no reason given'}."


# ---- local models: inventory and clone-based dedupe ----

def _duplicate_plan(min_size: int, con=None):
    """Every model file, plus (keeper, copies, copies-to-clone, reclaimable
    bytes) per duplicate group. Copies epura already turned into clones of
    the same keeper don't count again."""
    files = models.all_model_files(min_size)
    records = models.load_clones()
    to_read = sum(f.size for f in models.files_to_hash(files))
    with _bytes_progress(con, to_read, "Checking model files") as advance:
        groups = models.find_model_duplicates(files, on_bytes=advance)
    plan = []
    for group in groups:
        keep = models.pick_keeper(group)
        copies = [f for f in group if f is not keep]
        todo = [f for f in copies if not models.already_shared(records, keep, f)]
        plan.append((keep, copies, todo, sum(f.on_disk for f in todo)))
    plan.sort(key=lambda p: -p[3])
    return files, plan, records


def _apps(files) -> str:
    return ", ".join(sorted({models.STORE_NAMES[f.store] for f in files}))


def cmd_models(args) -> int:
    con = None if args.json else _console()
    files, plan, _ = _duplicate_plan(args.min_size * MB, con)
    others = models.keepers(args.min_size * MB, projects.find_projects())
    if args.json:
        print(json.dumps({
            "models": [{"app": f.store, "path": f.path, "bytes": f.size,
                        "bytes_on_disk": f.on_disk, "sha256": f.sha256, "names": list(f.names),
                        "file_name": f.file_name}
                       for f in files],
            "duplicates": [{"sha256": keep.sha256, "bytes": keep.size, "keep": keep.path,
                            "copies": [c.path for c in copies], "reclaimable_bytes": reclaim}
                           for keep, copies, _, reclaim in plan],
            "elsewhere": [{"name": k.name, "path": k.path, "bytes_on_disk": k.size,
                           "files": k.files, "app": k.is_app} for k in others],
        }, indent=2))
        return 0

    if not files and not others:
        _echo("No local models found (looked in Ollama, LM Studio and the Hugging Face cache).")
        return 0
    total = sum(f.on_disk for f in files) + sum(k.size for k in others)
    _title(con, f"{human(total)} of AI models", f"{_n(len(files) + len(others), 'file')}")
    by_app: dict[str, list] = {}
    for f in files:
        by_app.setdefault(models.STORE_NAMES[f.store], []).append(f)
    for app, found in by_app.items():
        _line(con, f"\n  [bold]{term.esc(app)}[/bold]")
        for f in sorted(found, key=lambda f: -f.on_disk):
            _line(con, f"    {human(f.on_disk):>9}  {term.esc(f.title)}", hang=15)
            if args.paths:
                _line(con, f"               [dim]{term.esc(_short_path(f.path))}[/dim]", hang=15)
    if others:
        _line(con, "\n  [bold]Kept by other apps, and in your own folders[/bold]")
        for k in others:
            _line(con, f"    {human(k.size):>9}  {term.esc(k.name)}  [dim]{_n(k.files, 'file')} in "
                       f"{term.esc(_short_path(k.path))}[/dim]", hang=15)

    reclaimable = sum(p[3] for p in plan)
    if plan:
        _line(con, "\n  [bold]Stored more than once[/bold]")
        for keep, copies, todo, _ in plan:
            group = [keep, *copies]
            state = "" if todo else "  [dim]already shared[/dim]"
            _line(con, f"    {human(keep.size):>9}  {term.esc(keep.title)}  [dim]in "
                       f"{term.esc(_apps(group))}[/dim]{state}", hang=15)
    if reclaimable:
        _line(con, f"\n  [bold {term.SAFE}]{human(reclaimable)} can go safely.[/bold {term.SAFE}] "
                   "`epura dedupe` stores each file once. Every app keeps its own, and nothing "
                   "is deleted.", hang=2)
    _line(con, "\n  [dim]To remove a model for good[/dim]")
    for store, how in models.REMOVE_HINTS.items():
        _line(con, f"    [dim]{models.STORE_NAMES[store]:<13} {term.esc(how)}[/dim]", hang=18)
    if files and not args.paths:
        _line(con, "\n  [dim]--paths shows where each file is.[/dim]")
    return 0


def cmd_dedupe_packages(args) -> int:
    """`dedupe --packages`: identical files across virtualenvs and node_modules
    become APFS clones. Nothing is deleted; every project keeps its files."""
    from . import packages
    from .safety import in_synced_folder
    con = _console()
    with _status(con, "Finding virtualenvs and node_modules…"), icloud.no_downloads():
        envs = packages.environments([args.root] if args.root else None)
    synced = [e for e in envs if in_synced_folder(e)]
    with _status(con, f"Looking at the files in {_n(len(envs), 'environment')}…"):
        files = packages.package_files(envs)
    with _status(con, "Comparing files with the same size…"):
        groups = packages.plan(files)
    if synced:
        _echo(f"Skipped {_n(len(synced), 'environment')} in iCloud Drive or another synced "
              f"folder: changing files there makes them upload again.")
    todo = [(g.keep, c) for g in groups for c in g.copies]
    if not todo:
        _echo("No package files stored more than once" + (" outside synced folders." if synced
                                                         else "."))
        return 0
    total = sum(c.private for _, c in todo)
    _title(con, f"{human(total)} can go safely", f"{_n(len(todo), 'package file')} stored more than "
           f"once, in {_n(len({c.env for _, c in todo}), 'project')}")
    _echo("  Every project keeps a working file in the same place. The disk stores it once.\n")
    for name, n, size in packages.by_package(groups)[:15]:
        _line(con, f"    {human(size):>9}  {term.esc(name)}  [dim]{_n(n, 'file')}[/dim]", hang=15)
    if args.paths:
        _echo("")
        for g in groups[:30]:
            _echo(f"  {human(g.reclaimable):>9}  {_short_path(g.keep.path)}")
            for c in g.copies:
                _echo(f"             = {_short_path(c.path)}")

    if getattr(args, "dry_run", False):
        _echo("\n  Dry run: nothing was changed.")
        return 0
    if sys.platform != "darwin":
        _echo("\n  Storing copies once needs macOS (APFS clones). Nothing was changed.")
        return 1
    if _ask(f"\n  Type 'yes' to store {_v(len(todo), 'it', 'them')} once: ") != "yes":
        _echo("  Nothing was changed.")
        return 0

    free_before = _free_bytes()
    done = skipped = failed = 0
    run = history.Run("dedupe --packages")
    digests: dict[str, str] = {}
    to_read = sum(c.size for _, c in todo) + sum({k.path: k.size for k, _ in todo}.values())
    with _bytes_progress(con, to_read, "Verifying and cloning") as advance:
        for keep, c in todo:
            ok, reason = is_safe_to_trash(c.path)   # same safety floor as `clean`
            if not ok:
                skipped += 1
                advance(c.size)
                continue
            try:
                if keep.path not in digests:
                    digests[keep.path] = models.sha256_file(keep.path, on_bytes=advance)
                if models.replace_with_clone(keep.path, c.path, on_bytes=advance,
                                             keep_digest=digests[keep.path]):
                    run.record("cloned", c.path, c.private, "package file")
                    done += 1
                else:
                    skipped += 1
            except Exception as e:
                failed += 1
                _echo(f"  FAILED: {_short_path(c.path)} — {e}")
    _echo(f"\n  Stored {_n(done, 'file')} once" + (f", skipped {skipped} (changed since, or protected)"
                                                  if skipped else "")
          + (f", {failed} failed" if failed else "") + ".")
    _report_freed(free_before, 0)
    return 0


def cmd_dedupe(args) -> int:
    if getattr(args, "packages", False):
        return cmd_dedupe_packages(args)
    con = _console()
    _, plan, records = _duplicate_plan(args.min_size * MB, con)
    todo = [(keep, f) for keep, _, copies, _ in plan for f in copies]
    if not todo:
        _echo("No duplicate models to reclaim.")
        return 0
    total = sum(f.on_disk for _, f in todo)
    _title(con, f"{human(total)} can go safely", f"{_n(len(todo), 'extra copy', 'extra copies')} of "
           "AI models")
    _echo("  Every app keeps a working file in the same place. The disk stores it once.\n")
    for keep, f in todo:
        _line(con, f"    {human(f.on_disk):>9}  {term.esc(f.title)}  [dim]in "
                   f"{models.STORE_NAMES[f.store]}, same as the {models.STORE_NAMES[keep.store]} "
                   "copy[/dim]", hang=15)
        if args.paths:
            _line(con, f"               [dim]{term.esc(_short_path(f.path))}[/dim]", hang=15)
            _line(con, f"               [dim]→ {term.esc(_short_path(keep.path))}[/dim]", hang=17)

    if getattr(args, "dry_run", False):
        _echo("\n  Dry run: nothing was changed.")
        return 0
    if sys.platform != "darwin":
        _echo("\n  Storing copies once needs macOS (APFS clones). Nothing was changed.")
        return 1
    if _ask(f"\n  Type 'yes' to store {_v(len(todo), 'it', 'them')} once: ") != "yes":
        _echo("  Nothing was changed.")
        return 0

    free_before = _free_bytes()
    lines: list[tuple] = []
    run = history.Run("dedupe")
    # Every copy is read in full to prove it's identical first. A keeper shared
    # by several copies is read once, not once per copy.
    keepers = {keep.path: keep.size for keep, _ in todo}
    to_read = sum(f.size for _, f in todo) + sum(keepers.values())
    digests: dict[str, str] = {}
    with _bytes_progress(con, to_read, "Verifying and cloning") as advance:
        for keep, f in todo:
            ok, reason = is_safe_to_trash(f.path)   # same safety floor as `clean`
            if not ok:
                lines.append((None, "skipped (protected)", _short_path(f.path), reason))
                advance(f.size)
                continue
            try:
                if keep.path not in digests:
                    digests[keep.path] = models.sha256_file(keep.path, on_bytes=advance)
                if models.replace_with_clone(keep.path, f.path, on_bytes=advance,
                                             keep_digest=digests[keep.path]):
                    models.record_clone(records, keep.path, f.path)
                    run.record("cloned", f.path, f.on_disk, f.title)
                    lines.append((True, "stored once", f.title, models.STORE_NAMES[f.store]))
                else:
                    lines.append((None, "skipped", f.title, "not identical, or on another disk"))
            except Exception as e:
                lines.append((False, "FAILED", _short_path(f.path), str(e)))
    _echo()
    for line in lines:
        _did(con, *line)
    models.save_clones(records)
    _invalidate_scan()
    _report_freed(free_before, 0)
    return 0


# ---- ~/Downloads ----

# The groups, as the app names them, and why each is one.
DOWNLOAD_GROUPS = {
    downloads.COPY: (term.SAFE, "Duplicates", "the same file is kept elsewhere in Downloads"),
    downloads.INSTALLED: (term.SAFE, "Used installers", "the app is already installed"),
    downloads.PARTIAL: (term.SAFE, "Unfinished", "stopped more than a day ago"),
    downloads.OTHER: (term.CHECK, "Everything else", "what you used least recently comes first"),
}


def _download_note(f: downloads.DownloadFile) -> str:
    if f.group == downloads.COPY:
        return f"same as {os.path.basename(f.original)}"
    if f.group == downloads.INSTALLED:
        return f"{f.app} is installed"
    if f.group == downloads.PARTIAL:
        return f"started {_ago(f.added)}"
    # No record of opening isn't proof of never opening (a PDF read in the
    # browser leaves none), so only say what macOS actually recorded.
    seen = f"opened {_ago(f.opened)}" if f.opened else f"downloaded {_ago(f.added)}"
    return f"{seen} · {f.origin}" if f.origin else seen


def _middle(text: str, room: int) -> str:
    """Cut from the middle, so both ends stay: "same as FALLSEM2026…erial-I.pdf"."""
    if term.width_of(text) <= room or room < 8:
        return term.cut(text, room)
    tail = (room - 1) // 2
    return term.cut(text, room - tail) + text[len(text) - tail:]


def _pick_downloads(files: list) -> list:
    if _tui_available():
        groups = []
        for key, (tone, name, hint) in DOWNLOAD_GROUPS.items():
            members = [f for f in files if f.group == key]
            if members:
                groups.append(term.Group(name, hint, [
                    term.Choice(value=f, name=f.name, size=f.on_disk, path=f.path, ticked=f.ticked,
                                note=_download_note(f), why=f"{f.kind}. Goes to the Trash.")
                    for f in members], tone=tone))
        return term.ask(term.Checklist("Choose what goes to the Trash", groups,
                                       shorten=_middle, names_first=True)) or []
    # No terminal to draw a checklist in: offer the groups that start ticked, in bulk.
    picked = []
    for group in (downloads.COPY, downloads.INSTALLED, downloads.PARTIAL):
        members = [f for f in files if f.group == group]
        _, name, hint = DOWNLOAD_GROUPS[group]
        if members and _ask(f"\nMove {_n(len(members), 'file')} to the Trash: "
                            f"{name.lower()}, {hint} "
                            f"({human(sum(f.on_disk for f in members))})? [y/N] ") == "y":
            picked.extend(members)
    rest = sum(1 for f in files if f.group == downloads.OTHER)
    if rest:
        other = "The other " if rest < len(files) else ""
        _echo(f"{other}{_n(rest, 'file')} can be picked one by one when you run "
              "`epura downloads` in a terminal.")
    return picked


def _sort_downloads(files: list, root: str, args) -> int:
    """File the loose files into a folder per kind. Moves only; `--undo-sort`
    puts them back."""
    moves = downloads.plan_sort(files, root)
    if not moves:
        _echo(f"Nothing to sort in {_short_path(root)}.")
        return 0
    by_folder: dict[str, int] = {}
    for _, dst in moves:
        name = os.path.basename(os.path.dirname(dst))
        by_folder[name] = by_folder.get(name, 0) + 1
    con = _console()
    _title(con, f"{_n(len(moves), 'file')} to sort", _short_path(root))
    _line(con)
    for name, count in sorted(by_folder.items(), key=lambda kv: -kv[1]):
        _line(con, f"  {count:>5}  [dim]→[/dim] {term.esc(name)}/")
    left = sum(1 for f in files if os.path.dirname(f.path) == root) - len(moves)
    if left:
        _echo(f"  {_n(left, 'file')} {_v(left, 'stays', 'stay')}: unfinished, just downloaded, "
              "or of no common kind.")
    renamed = [dst for src, dst in moves if os.path.basename(src) != os.path.basename(dst)]
    if renamed:
        _echo(f"  {len(renamed)} get a number added, because the folder already has that name.")
    _echo("\n  Nothing is deleted, and `epura downloads --undo-sort` puts them back.")
    if args.dry_run:
        _echo("\n  Dry run: nothing was moved.")
        return 0
    if _ask(f"\n  Type 'yes' to sort {_v(len(moves), 'it', 'them')}: ") != "yes":
        _echo("  Nothing was moved.")
        return 0
    done = downloads.apply_sort(moves, root)
    _did(con, True, "Sorted", _n(len(done), "file"))
    if len(done) < len(moves):
        _echo(f"  {len(moves) - len(done)} changed while sorting and stayed where they were.")
    return 0


def _undo_sort(root: str | None = None) -> int:
    back, stuck = downloads.put_back(root=root, remember=automatic.load().sort)
    if not back and not stuck:
        _echo("Nothing to undo: `epura downloads --sort` hasn't moved anything.")
        return 0
    _echo(f"Put {_n(back, 'file')} back where they were.")
    if stuck:
        _echo(f"{len(stuck)} stayed, because macOS wouldn't move them: "
              + ", ".join(stuck[:5]) + (" …" if len(stuck) > 5 else ""))
    return 0


def cmd_downloads(args) -> int:
    """The loose files in ~/Downloads: copies, installers already installed,
    unfinished downloads, and everything else by when you last used it."""
    con = None if args.json else _console()
    root = os.path.realpath(args.root) if args.root else downloads.DOWNLOADS
    if args.undo_sort:
        return _undo_sort(root if args.root else None)
    files, folders = downloads.collect(root)
    files = downloads.classify(files)
    if args.sort:
        return _sort_downloads(files, root, args)

    if args.json:
        print(json.dumps({
            "folder": root, "folders_left_out": folders,
            "files": [{"path": f.path, "group": f.group, "kind": f.kind,
                       "bytes_on_disk": f.on_disk, "added": f.added, "last_opened": f.opened,
                       "from": f.origin, "pre_ticked": f.ticked,
                       **({"same_as": f.original} if f.original else {}),
                       **({"installed_app": f.app} if f.app else {})}
                      for f in files]}, indent=2))
        return 0

    if not files:
        _echo(f"No loose files in {_short_path(root)}.")
        return 0
    total = sum(f.on_disk for f in files)
    _title(con, f"{_n(len(files), 'loose file')} in {_short_path(root)}", human(total))
    _line(con)
    for key, (tone, name, _) in DOWNLOAD_GROUPS.items():
        members = [f for f in files if f.group == key]
        if members:
            _line(con, f"  [{tone}]{name:<26}[/{tone}] "
                       f"{human(sum(f.on_disk for f in members)):>9}   "
                       f"[dim]{_n(len(members), 'file')}[/dim]")
    stale = sum(1 for f in files if f.group == downloads.OTHER
                and time.time() - f.last_seen > 90 * 86400)
    if stale:
        others = any(f.group != downloads.OTHER for f in files)
        _line(con, f"\n  [dim]{stale:,}{' of the rest' if others else ''} "
                   f"{_v(stale, 'was', 'were')} last opened or downloaded 3+ months ago.[/dim]", hang=2)
    if folders:
        _line(con, f"  [dim]{_n(folders, 'folder')} left alone: they may be projects or apps you "
                   "unzipped.[/dim]", hang=2)

    picked = _pick_downloads(files)
    lonely = downloads.last_copies(picked, files)
    if lonely:
        names = ", ".join(f.name for f in lonely[:3]) + (" …" if len(lonely) > 3 else "")
        _echo(f"\n  You ticked every copy of {_n(len(lonely), 'file')} ({names}), so no "
              "copy would be left.")
        if _ask(f"  Keep one copy of {_v(len(lonely), 'it', 'each')}? [Y/n] ") not in ("n", "no"):
            picked = [f for f in picked if f not in lonely]
            _echo(f"  Keeping {names}.")
    if not picked:
        _echo("\n  Nothing chosen. Nothing was changed.")
        return 0

    _title(con, f"About to move {_n(len(picked), 'file')} to the Trash, "
                f"{human(sum(f.on_disk for f in picked))}")
    _line(con)
    for f in picked:
        _line(con, f"    {human(f.on_disk):>9}  {term.esc(f.name)}  "
                   f"[dim]{term.esc(_download_note(f))}[/dim]", hang=15)
    if any(in_synced_folder(f.path) for f in picked):
        _line(con, f"\n  [{term.CHECK}]These are in iCloud Drive: they'll be removed from all your "
                   f"devices.[/{term.CHECK}]", hang=2)
    if args.dry_run:
        _echo("\n  Dry run: nothing was moved.")
        return 0
    if _ask(f"\n  Type 'yes' to move {_v(len(picked), 'it', 'them')}: ") != "yes":
        _echo("  Nothing was moved.")
        return 0

    free_before = _free_bytes()
    trashed = moved = 0
    run = history.Run("downloads")
    try:
        for n, f in enumerate(picked, 1):
            if not os.path.lexists(f.path):
                _did(con, None, "already gone", f.name)
                continue
            ok, reason = is_safe_to_trash(f.path)
            if not ok:
                _did(con, None, "skipped (protected)", f.name, reason)
                continue
            try:
                landed = _run_watched(trash, f.path, con,
                                      f"Moving to the Trash {n}/{len(picked)} · {f.name}…")
                run.record("trashed", f.path, f.on_disk, f.kind, trash_path=landed or "")
                trashed += f.on_disk
                moved += 1
            except Exception as e:
                _did(con, False, "FAILED", f.name, str(e))
    except KeyboardInterrupt:
        _echo(f"\nStopped after {moved} of {_n(len(picked), 'file')}. Nothing else was moved.")
        _report_freed(free_before, trashed, offer_empty=False)
        return 130
    if moved:
        _did(con, True, "Moved to the Trash", _n(moved, "file"))
    _report_freed(free_before, trashed)
    return 0


# ---- where space went ----

_PLACE_NAMES = {
    "~/Library/Application Support": "apps' data",
    "~/Library/Caches": "apps' caches",
    "~/Library/Developer": "Xcode, simulators and dev tools",
    "~/Library/Mobile Documents": "iCloud Drive files kept on this Mac",
    "~/Library/CloudStorage": "Dropbox, OneDrive, Google Drive files",
    "~/Library/Python": "Python packages installed with --user",
    "~/Library/Logs": "logs",
    "~/.cache": "tools' caches",
    "~/.lmstudio": "LM Studio models",
    "~/.ollama": "Ollama models",
    "~/.npm": "npm's cache",
    "~/.cargo": "Rust tools and crates",
    "~/.rustup": "Rust toolchains",
    "~/.gradle": "Gradle caches",
    "~/.m2": "Maven packages",
    "~/.docker": "Docker settings and build cache",
    "~/.pyenv": "Python versions (pyenv)",
    "~/.nvm": "Node versions (nvm)",
    "~/.vscode": "VS Code extensions",
    "~/.cursor": "Cursor extensions",
    "~/.conda": "conda environments",
    "~/miniconda3": "conda",
    "~/anaconda3": "conda",
    "/Applications": "apps",
    "/Library": "apps' shared data, fonts and drivers",
    "/opt/homebrew": "Homebrew",
    "/usr/local": "Homebrew (Intel) and other installs",
}
_WHY_ROWS = 10


def _why_lines(r: "space.Report", now: float | None = None) -> list[str]:
    """The `why` report: where the used space is, then what keeps space after
    deleting, then what to do."""
    now = time.time() if now is None else now
    cap = r.capacity
    used = cap.total - cap.free
    lines = [f"Your disk: {human(cap.total)}  ·  {human(used)} used  ·  {human(cap.free)} free"]
    if cap.purgeable >= 100 * 10**6:
        lines.append(f"  macOS can free {human(cap.purgeable)} more by itself when an app needs "
                     "room, so you really have "
                     f"{human(cap.free + cap.purgeable)} to use.")
    todo: list[str] = []
    vol = r.volumes
    prepared_update = bool(r.snapshots and any("MSUPrepareUpdate" in n
                                               for n in r.snapshots.system_update))

    lines += ["", f"Where the {human(used)} is"]
    if vol:
        lines.append(f"  {human(vol.get('system', 0)):>9}  macOS itself (locked; it can't be "
                     "changed or cleaned)")
        lines.append(f"  {human(vol.get('preboot', 0)):>9}  macOS startup files"
                     + (" and a downloaded macOS update" if prepared_update else ""))
        extra = vol.get("vm", 0) + vol.get("update", 0)
        if extra:
            lines.append(f"  {human(extra):>9}  memory swap and update workspace "
                         "(macOS manages these)")
        lines.append(f"  {human(vol['data']):>9}  your apps and files:")
    # Rows for places that matter (100 MB and up); the rest is one line.
    shown = [p for p in r.places[:_WHY_ROWS] if p.size >= 100 * 10**6]
    for place in shown:
        where = _short_path(place.path)
        name = _PLACE_NAMES.get(where, "")
        line = f"  {human(place.size):>9}    {where}" + (f"  · {name}" if name else "")
        lines.append(line)
        big = [(n, b) for n, b in place.parts if b >= 500 * 10**6]
        if big:
            lines.append(" " * 15 + "biggest: " + ", ".join(f"{n} {human(b)}" for n, b in big))
    rest = r.places[len(shown):]
    if rest:
        lines.append(f"  {human(sum(p.size for p in rest)):>9}    {len(rest)} other "
                     f"place{'s' if len(rest) != 1 else ''}")
    if vol and r.unmeasured >= 10**9:
        lines.append(f"  {human(r.unmeasured):>9}    not measured: Mail, Messages, sandboxed "
                     "apps' data (~/Library/Containers), Docker, and system files "
                     "macOS keeps private")

    lines += ["", "Why deleting files might not free space"]
    t = r.trash
    if t.items is None:
        lines.append("  ?  The Trash: macOS didn't let epura look.")
    elif t.items == 0:
        lines.append("  ✓  The Trash is empty.")
    else:
        size = f" ({human(t.size)})" if t.size else ""
        lines.append(f"  !  {_n(t.items, 'item')} in the Trash{size} still {_v(t.items, 'uses', 'use')} space.")
        todo.append("Empty the Trash (Finder > Empty Trash).")
    snaps = r.snapshots
    if snaps is not None:
        if snaps.time_machine:
            tm = len(snaps.time_machine)
            lines.append(f"  !  {_n(tm, 'Time Machine snapshot')} {_v(tm, 'keeps', 'keep')} files you "
                         "deleted since they were taken. macOS removes them within a day.")
            todo.append("Or remove the Time Machine snapshots now (they're also restore "
                        "points): tmutil thinlocalsnapshots / 999999999999 4")
        else:
            lines.append("  ✓  No Time Machine snapshots are keeping deleted files.")
        if prepared_update:
            lines.append("  !  macOS has downloaded an update and is waiting to install it. "
                         "Its files and snapshot hold space until then.")
            todo.append("Install the waiting update: System Settings > General > "
                        "Software Update, then restart.")
    if r.synced_desktop:
        lines.append("  i  Desktop and Documents sync with iCloud. Space from files you "
                     "delete there comes back once iCloud has synced the change.")
    if r.docker and r.docker.reclaimable >= 10**9:
        lines.append(f"  !  Docker could free {human(r.docker.reclaimable)} (its own count). "
                     "Its disk image doesn't shrink by itself.")
        todo.append("Clear Docker's unused images and build cache: run `epura clean` "
                    "and tick Docker.")
    if r.runtimes:
        old = space.old_runtimes(r.runtimes, now)
        if old:
            size = human(sum(x.size for x in old))
            lines.append(f"  !  {_n(len(old), 'Xcode simulator')} you haven't used in "
                         f"{space.OLD_RUNTIME_DAYS // 30} months {_v(len(old), 'takes', 'take')} {size}.")
            todo.append(f"Remove old simulators: xcrun simctl runtime delete "
                        f"--notUsedSinceDays {space.OLD_RUNTIME_DAYS}")

    todo.append("Run `epura` to clear caches and old project folders in the places above.")
    lines += ["", "What you can do"]
    lines += [f"  {n}. {step}" for n, step in enumerate(todo, 1)]
    return lines


def cmd_why(args) -> int:
    """Where space goes that no folder shows: purgeable space, snapshots, the
    Trash, iCloud, Docker and Xcode. Only reads."""
    con = None if args.json else _console()
    measuring = (con.status("Measuring your folders…", spinner="dots") if con
                 else contextlib.nullcontext())
    with measuring as status, icloud.no_downloads():
        def on_place(path):
            if status is not None:
                status.update(f"Measuring {_short_path(path)}…")
        r = space.report(on_place)
    if args.json:
        cap = r.capacity
        print(json.dumps({
            "total_bytes": cap.total, "free_bytes": cap.free, "purgeable_bytes": cap.purgeable,
            "snapshots": asdict(r.snapshots) if r.snapshots else None,
            "trash": asdict(r.trash),
            "docker_reclaimable_bytes": r.docker.reclaimable if r.docker else None,
            "simulator_runtimes": [asdict(x) for x in r.runtimes] if r.runtimes else None,
            "icloud_desktop_and_documents": r.synced_desktop,
            "volumes_used_bytes": r.volumes,
            "places": [{"path": p.path, "bytes": p.size,
                        **({"biggest": dict(p.parts)} if p.parts else {})} for p in r.places],
            "unmeasured_bytes": r.unmeasured,
        }, indent=2))
        return 0
    _print_why(con, _why_lines(r))
    return 0


def _why_style(line: str) -> str:
    """Bold headings, green checks, yellow warnings, dim notes."""
    mark = line.strip()[:1]
    if line and not line.startswith(" "):
        return "bold"
    return {"✓": "green", "!": "yellow", "i": "dim", "?": "dim"}.get(mark, "") \
        if line.startswith("  ") and line.strip()[1:3] == "  " else ""


# Where a line's text starts, after its indent and any mark, number or size.
_WHY_LEAD = re.compile(r"^(\s*(?:[✓!i?]\s+|\d+\.\s+|[\d.,]+ [KMGT]?B\s+)?)")


def _why_wrap(line: str, width: int) -> list[str]:
    """Wrap a long line so it continues under its own text, not at the edge."""
    if len(line) <= width:
        return [line]
    lead = len(_WHY_LEAD.match(line).group(1))
    if lead > width // 2:
        lead = len(line) - len(line.lstrip())
    return textwrap.wrap(line, width, subsequent_indent=" " * lead,
                         break_on_hyphens=False) or [line]


def _print_why(con, lines: list[str]) -> None:
    width = max(60, _columns()) - 2
    parts = [(part, _why_style(line)) for line in lines for part in _why_wrap(line, width)]
    if con is None:
        _echo("\n".join("  " + part if part else "" for part, _ in parts))
        return
    from rich.text import Text
    con.print()
    for part, style in parts:
        con.print(Text("  " + part if part else "", style=style), soft_wrap=True, highlight=False)


def cmd_watch(args) -> int:
    """A reminder: what changed since last time, as a notification or text.
    Never deletes anything."""
    if args.install:
        ok, msg = watch.install(args.every)
        if not ok:
            _echo(f"Couldn't set up the reminder: {msg}")
            return 1
        _echo(f"Done. Once a {args.every}, macOS will show how your disk changed "
              f"(nothing is ever deleted).\nSaved as {_short_path(msg)}. "
              "To stop: epura watch --uninstall")
        return 0
    if args.uninstall:
        _echo("Reminder removed." if watch.uninstall() else "There was no reminder set up.")
        return 0
    reminder = watch.status()
    if reminder.broken and not args.notify:
        # Typically a `brew upgrade` that deleted the version it ran from.
        # Point it at the epura running now, on the same schedule.
        ok, msg = watch.install(reminder.every or "month")
        _echo(f"The reminder couldn't run ({reminder.broken}). "
              + ("Fixed it: it now starts this epura." if ok
                 else f"Couldn't fix it: {msg}. Run epura watch --install."))
    now, last = watch.measure(), watch.load_last()
    text = watch.message(now, last)
    watch.save(now)
    text += _watch_growth()
    if args.notify:
        watch.notify(text)
    else:
        _echo(text)
        if not reminder.installed:
            _echo("Get this as a monthly notification: epura watch --install")
        else:
            _echo(f"The reminder is on: once a {reminder.every or 'month'}. "
                  "To stop it: epura watch --uninstall")
    return 0


def cmd_auto(args) -> int:
    """What Epura may do on its own. All of it is off until you turn it on."""
    if args.run:
        for notice in automatic.run():
            watch.notify(notice.body, notice.title)
        return 0
    try:
        values = _auto_values(args)
        if values:
            automatic.change(**values)
    except ValueError as exc:
        _echo(f"Nothing changed: {exc}")
        return 1
    view = automatic.view()
    now = automatic.Settings(**view.settings)
    waits = {0: "right away", 3600: "after an hour", 86400: "after a day", 604800: "after a week"}
    _echo("Sort new downloads:             "
          + (waits.get(now.wait, f"after {now.wait // 3600} hours") if now.sort else "off"))
    _echo("Keep free by clearing caches:   " + (human(now.keep_free) if now.keep_free else "off"))
    _echo("Empty what epura trashed:       "
          + (f"after {now.trash_days} days" if now.trash_days else "off"))
    _echo("Notice removed apps:            " + ("on" if now.leftovers else "off"))
    for problem in view.problems.values():
        _echo(f"Problem: {problem}")
    if view.done:
        _echo("\nWhat it did last")
        for d in sorted(view.done, key=lambda d: -d["when"])[:5]:
            at = time.strftime("%d %b %H:%M", time.localtime(d["when"]))
            _echo(f"  {at}  {d['title']}: {d['body']}")
    if not now.on:
        _echo("\nTurn something on: epura auto --sort hour, --keep-free 20GB, --empty-after 30, "
              "--leftovers on")
    return 0


def _auto_values(args) -> dict:
    values = {}
    if args.sort:
        waits = {"now": 0, "hour": 3600, "day": 86400, "week": 7 * 86400}
        values["sort"] = args.sort != "off"
        if args.sort != "off":
            values["wait"] = waits[args.sort]
    if args.keep_free:
        size = 0 if args.keep_free == "off" else need.parse_size(args.keep_free)
        if size and size < automatic.GB:
            raise ValueError("--keep-free needs at least 1GB, or off")
        values["keep_free"] = size
    if args.empty_after:
        if args.empty_after != "off" and not args.empty_after.isdigit():
            raise ValueError("--empty-after needs a number of days, or off")
        days = 0 if args.empty_after == "off" else int(args.empty_after)
        if args.empty_after != "off" and not 1 <= days <= 3650:
            raise ValueError("--empty-after needs 1 to 3650 days, or off")
        values["trash_days"] = days
    if args.leftovers:
        values["leftovers"] = args.leftovers == "on"
    return values


def _watch_growth() -> str:
    """For the reminder: save a size snapshot (for `epura grew`) and name
    what grew most since the last one. Never fails the reminder."""
    try:
        from . import grew
        snaps = grew.load_all()
        snap = grew.take()
        grew.save(snap)
        base = grew.baseline(snaps, snap.when, None)
        if not base:
            return ""
        grown = [c for c in grew.compare(base, snap).changes if c.delta > 0]
        if not grown:
            return ""
        top = grown[0]
        return (f"\nGrew most: {_short_path(top.path)} (+{human(top.delta)}). "
                "epura grew lists the rest.")
    except Exception:
        return ""


HELP_GUIDE = [
    ("Epura gets your Mac's space back. It only reads until you type 'yes'.", []),
    ("Start here", [
        ("epura", "see what's filling the disk, then choose what goes"),
        ("epura need 30GB", "get to 30 GB free, giving up as little as possible"),
    ]),
    ("Make room", [
        ("clean", "tick what to remove, from a checklist"),
        ("downloads", "duplicates, used installers and old files; --sort files the rest away"),
        ("projects", "old projects: remove what rebuilds itself, keep the code"),
        ("models", "your local AI models; `dedupe` stores the same one once"),
        ("compress", "store apps and tools smaller. They open as before"),
        ("docker", "images, containers, volumes and build cache, one by one"),
        ("xcode", "old builds, simulators and device support, one by one"),
    ]),
    ("Find out", [
        ("scan", "what could go, without changing anything; --details lists it all"),
        ("why", "where the space is, and why deleting didn't free it"),
        ("grew", "what got bigger since last time"),
    ]),
    ("Take it back", [
        ("undo", "put back what the last clean-up moved to the Trash"),
        ("history", "everything epura changed, and what can still come back"),
        ("projects --restore", "bring back an archived project, by name"),
        ("downloads --undo-sort", "put sorted files back where they were"),
    ]),
    ("Leave it running", [
        ("auto", "sort new downloads, keep space free. Off until you turn it on"),
        ("watch --install", "a monthly note on how your disk changed"),
    ]),
    ("Set it up", [
        ("ignore PATH", "never show or clean this"),
        ("roots --add DIR", "look for projects here too"),
        ("setup", "let an AI name the folders epura doesn't know; `doctor` checks it"),
        ("completion", "Tab completion for zsh, bash or fish"),
        ("app", "open the Mac app"),
    ]),
    ("What the colors mean", [
        ("Safe to remove", "comes back by itself, or is an extra copy. Caches are deleted, "
                           "because in the Trash they'd still take the space"),
        ("Check first", "could matter to you. It goes to the Trash, so you can Put Back"),
        ("Never touched", "keychains, mail, photos, iCloud, app data, and anything outside your "
                          "home folder"),
    ]),
]


def cmd_ignore(args) -> int:
    """`epura ignore [path]`: never show or clean a path; no path lists them."""
    if args.remove:
        if ignore.remove(args.remove):
            _echo(f"epura shows {args.remove} again.")
            return 0
        _echo(f"{args.remove} wasn't ignored. `epura ignore` lists what is.")
        return 1
    if args.path:
        if ignore.add(args.path):
            if not any(c in args.path for c in "*?[") and not os.path.lexists(
                    os.path.expanduser(args.path)):
                _echo(f"Note: there's nothing at {args.path} right now. Check the spelling.")
            _echo(f"Ignored {args.path}: epura won't list or clean it, or look inside it. "
                  f"`epura ignore --remove {args.path}` undoes this.")
        else:
            _echo(f"{args.path} is already ignored.")
        return 0
    listed = ignore.listed()
    if not listed:
        _echo("Nothing is ignored. `epura ignore <path>` hides a folder or file for good.")
        return 0
    _echo(f"Ignored ({_short_path(ignore.IGNORE_PATH)}):")
    for line in listed:
        _echo(f"  {line}")
    return 0


def cmd_help(p, topic: str | None = None) -> int:
    """`epura help`: the guide; `epura help clean`: clean's options."""
    con = _console()
    if topic:
        sub = next(a for a in p._actions if isinstance(a, argparse._SubParsersAction))
        if topic not in sub.choices:
            _echo(f"No command called {topic!r}. Commands: {', '.join(sub.choices)}")
            return 2
        sub.choices[topic].print_help()
        return 0
    for heading, rows in HELP_GUIDE:
        if not rows:
            _line(con, f"\n  {heading}", hang=2)
            continue
        _line(con, f"\n  [bold]{heading}[/bold]")
        width = 24
        for name, text in rows:
            tone = {"Safe to remove": term.SAFE, "Check first": term.CHECK,
                    "Never touched": "dim"}.get(name, "cyan")
            _line(con, f"    [{tone}]{term.esc(name):<{width}}[/{tone}]{term.esc(text)}",
                  hang=width + 4)
    _line(con, "\n  [dim]`epura help clean` shows the options of clean, and so on.[/dim]")
    return 0


def _scan_json(args) -> int:
    """`scan --json`: the same scan, as data for scripts and agents."""
    with contextlib.redirect_stdout(io.StringIO()):   # keep progress text out of the JSON
        result = _scan(args, None)
    buckets, _ = _buckets(result)
    print(json.dumps({
        "version": __version__,
        "free_bytes": _free_bytes(),
        "files_seen": result.files_seen,
        "seconds": round(result.seconds, 2),
        "summary": [{"group": b.key, "bytes": b.size, "effect": b.effect, "what": b.what,
                     "estimate": b.approx}
                    for b in buckets],
        "items": [{"path": i.path, "tier": i.tier, "label": i.label, "why": i.why,
                   "source": i.source, "kind": i.kind, "bytes_on_disk": i.size,
                   "pre_ticked": _default_checked(i),
                   # null: there's a repo here, but git couldn't read it
                   "git_tracked_files": None if i.tracked == CANT_TELL else i.tracked,
                   "app_open": i.in_use,
                   **({"pinned_by": i.pinned} if i.pinned else {}),
                   **({"original": i.original} if i.original else {})}
                  for i in sorted(result.items, key=lambda i: -i.size)],
    }, indent=2))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="epura",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Get your Mac's space back, without losing anything you care about.",
        add_help=False)
    p.add_argument("-h", "--help", action="store_true", help="show the guide")
    p.add_argument("--version", action="version", version=f"epura {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="{scan,clean,need,why,app,grew,projects,docker,xcode,compress,downloads,models,dedupe,auto,watch,history,undo,ignore,roots,completion,setup,doctor,help}")

    for name in ("scan", "clean"):
        sp = sub.add_parser(name, help=(
            "read-only report: what you can free, grouped by what it costs you" if name == "scan"
            else "pick what to clean from a checklist; nothing changes until you type yes"))
        sp.add_argument("--min-size", type=int, default=20,
                        help="MB threshold for folders (default 20)")
        sp.add_argument("--big-size", type=int, default=200,
                        help="MB threshold for loose files (default 200)")
        sp.add_argument("--dup-size", type=int, default=50,
                        help="MB threshold for duplicate detection (default 50)")
        sp.add_argument("--no-files", action="store_true",
                        help="skip big-file and duplicate scanning")
        sp.add_argument("--provider", default=None, help="local|groq|gemini")
        sp.add_argument("--no-ai", action="store_true",
                        help="use the built-in list only, never call an AI")
        sp.add_argument("--root", default=None,
                        help="scan only this folder (project folders and big files)")
        if name == "clean":
            sp.add_argument("--dry-run", action="store_true",
                            help="show what would be deleted or trashed, change nothing")
            sp.add_argument("--rescan", action="store_true",
                            help="scan again instead of reusing a scan from the last "
                                 f"{SCAN_REUSE_SECONDS // 60} minutes")
        else:
            sp.add_argument("--details", action="store_true",
                            help="list every item, not just the biggest")
            sp.add_argument("--json", action="store_true",
                            help="print the result as JSON (for scripts and agents)")


    wp = sub.add_parser("why", help="where your disk's space is, and what keeps it after you "
                                    "delete files (only reads)")
    wp.add_argument("--json", action="store_true", help="print the report as JSON")

    dl = sub.add_parser("downloads", help="the loose files in ~/Downloads: copies, installers "
                                          "you've used, and what you haven't opened in months")
    dl.add_argument("--dry-run", action="store_true", help="show the plan, move nothing")
    dl.add_argument("--json", action="store_true", help="print the list as JSON")
    dl.add_argument("--root", default=None, help="look at this folder instead of ~/Downloads")
    dl.add_argument("--sort", action="store_true",
                    help="file loose files into PDFs/, Slides/, Installers/, … (nothing deleted)")
    dl.add_argument("--undo-sort", action="store_true",
                    help="put the files `--sort` moved back where they were")

    mp = sub.add_parser("models", help="list local models (Ollama, LM Studio, Hugging Face) "
                                       "and find the ones stored more than once")
    mp.add_argument("--min-size", type=int, default=50, help="MB threshold (default 50)")
    mp.add_argument("--json", action="store_true", help="print the result as JSON")
    mp.add_argument("--paths", action="store_true", help="show where each file is")

    dp = sub.add_parser("dedupe", help="store duplicate models (or, with --packages, package "
                                       "files) once, as APFS clones")
    dp.add_argument("--min-size", type=int, default=50, help="MB threshold (default 50)")
    dp.add_argument("--dry-run", action="store_true", help="show the plan, change nothing")
    dp.add_argument("--paths", action="store_true", help="show the paths of both copies")
    dp.add_argument("--packages", action="store_true",
                    help="instead of models: package files repeated across your virtualenvs "
                         "and node_modules")
    dp.add_argument("--root", default=None, help="with --packages: only this folder's projects")

    au = sub.add_parser("auto", help="what epura may do on its own: sort new downloads, keep "
                                     "space free, empty old trash. All off until you turn it on")
    au.add_argument("--sort", choices=["now", "hour", "day", "week", "off"],
                    help="sort each new download into folders after it has waited this long")
    au.add_argument("--keep-free", metavar="SIZE",
                    help="delete caches when less than this is free, e.g. 20GB, or off")
    au.add_argument("--empty-after", metavar="DAYS",
                    help="delete what epura moved to the Trash after this many days, or off")
    au.add_argument("--leftovers", choices=["on", "off"],
                    help="say what an app left behind when you remove it")
    au.add_argument("--run", action="store_true", help=argparse.SUPPRESS)
    wa = sub.add_parser("watch", help="how your disk changed since last time; --install "
                                      "for a monthly notification (never deletes)")
    wa.add_argument("--install", action="store_true", help="remind me with a notification")
    wa.add_argument("--every", choices=sorted(watch.SCHEDULES), default="month",
                    help="how often, with --install (default month)")
    wa.add_argument("--uninstall", action="store_true", help="stop the reminder")
    wa.add_argument("--notify", action="store_true", help=argparse.SUPPRESS)

    ig = sub.add_parser("ignore", help="never show or clean a path; with no path, list "
                                       "what's ignored")
    ig.add_argument("path", nargs="?", help="a folder or file (~ and globs work)")
    ig.add_argument("--remove", metavar="PATH", help="show this path again")

    from . import commands
    commands.register(sub)

    sub.add_parser("app", help="open Epura.app or build a local copy (macOS)")
    sub.add_parser("setup", help="choose an AI provider and save your key")
    sub.add_parser("doctor", help="show the active provider and detected local servers")
    hp = sub.add_parser("help", help="a short guide: what the words mean, what's safe, how "
                                     "to undo; `help <command>` for its options")
    hp.add_argument("topic", nargs="?", help="a command, to see its options")

    words = sys.argv[1:] if argv is None else list(argv)
    if words and not words[0].startswith("-") and words[0] not in sub.choices:
        close = difflib.get_close_matches(words[0], sub.choices, 1)
        print(f"epura: no command called {words[0]!r}."
              + (f" Did you mean `epura {close[0]}`?" if close else "")
              + " `epura help` lists them all.", file=sys.stderr)
        return 2
    args = p.parse_args(argv)
    if args.help:
        return cmd_help(p)
    if getattr(args, "root", None):
        # Absolute, because a remembered scan only trusts absolute paths, and
        # with ~ expanded, because `--root=~/code` reaches us as typed.
        typed, args.root = args.root, os.path.abspath(os.path.expanduser(args.root))
        if not os.path.isdir(args.root):
            print(f"epura: --root {typed}: "
                  + ("not a folder." if os.path.exists(args.root) else "no such folder."),
                  file=sys.stderr)
            return 2
    if args.cmd == "completion":
        from . import completion
        print(completion.script(p, args.shell), end="")
        return 0
    migrate.folders()
    config.load()
    try:
        return _run(p, args)
    except KeyboardInterrupt:
        _echo("\nStopped. Nothing else was changed.")
        return 130


def _run(p, args) -> int:
    if args.cmd == "app":
        from .desktop import launch
        return launch()
    if args.cmd == "help":
        return cmd_help(p, args.topic)
    if args.cmd == "setup":
        return cmd_setup(args)
    if args.cmd == "doctor":
        return cmd_doctor(args)
    if args.cmd == "models":
        return cmd_models(args)
    if args.cmd == "downloads":
        return cmd_downloads(args)
    if args.cmd == "dedupe":
        return cmd_dedupe(args)
    if args.cmd == "why":
        return cmd_why(args)
    if args.cmd == "auto":
        return cmd_auto(args)
    if args.cmd == "watch":
        return cmd_watch(args)
    if args.cmd == "ignore":
        return cmd_ignore(args)
    from . import commands
    code = commands.run(args)
    if code is not None:
        return code

    if getattr(args, "provider", None):
        os.environ["EPURA_PROVIDER"] = args.provider
        os.environ.pop("EPURA_AI", None)  # asking for a provider turns the AI on for this run

    # No subcommand: in a terminal, the whole flow (scan → summary → clean);
    # when piped, the read-only report.
    bare = args.cmd is None
    if bare:
        args = p.parse_args(["scan"])
        if _is_interactive():
            return cmd_home(args)

    # No setup questions before the first result: the built-in list works on its
    # own, and the summary says when an AI could identify more.
    if args.cmd == "clean":
        return cmd_clean(args)
    if getattr(args, "json", False):
        return _scan_json(args)
    return cmd_scan(args)


if __name__ == "__main__":
    sys.exit(main())
