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
    "keep":      ("red",       "KEEP "),
}
TIER_LEGEND = ("CACHE rebuilds itself (deleted) · COPY an extra copy (to the Trash) · "
               "CHECK look before you tick it (to the Trash) · KEEP never touched")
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
                _say(con, f"  [yellow]Still working on {_short_path(path)}: {where}. "
                          f"Press Ctrl+C to stop; nothing is half-moved.[/yellow]",
                     f"  Still working on {_short_path(path)}: {where}. "
                     f"Press Ctrl+C to stop; nothing is half-moved.")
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
    _say(con, f"[dim]Scanned {progress.files:,} files in {_seconds(progress.seconds)}.[/dim]",
         f"Scanned {progress.files:,} files in {_seconds(progress.seconds)}.")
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


# Plain ANSI colors, so a light or dark terminal theme picks readable shades.
# Never "white": it vanishes on a light background ("default" is the theme's text).
BUCKET_STYLE = {"now": "green", "dedupe": "green", "stale": "yellow",
                "models": "yellow", "docker": "cyan", "leftover": "magenta", "judge": "bold"}

# Checklist sections, in the order the summary lists them.
SECTION_HEADINGS = {
    "now": "NOTHING LOST · caches that rebuild themselves (deleted)",
    "stale": "REBUILD IF NEEDED · projects untouched for a while (to the Trash)",
    "models": "RE-DOWNLOAD IF NEEDED · local models (to the Trash; `epura models` is gentler)",
    "docker": "TOOLS' OWN CLEANUP · run with Docker's or Xcode's own command",
    "leftover": "APP IS GONE · folders no installed app uses (to the Trash)",
    "judge": "YOURS TO JUDGE · to the Trash",
}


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
    # The headline counts only what epura can vouch for. "Yours to judge"
    # (app data, your own big files, AI guesses) is listed apart, not promised.
    sure = [b for b in buckets if b.key not in ("leftover", "judge")]
    total = sum(b.size for b in sure)
    free = human(_free_bytes())
    if not buckets:
        _say(con, f"\n[bold]Nothing worth cleaning above the size threshold[/bold] "
                  f"({free} free). Try --min-size 5.",
             f"\nNothing worth cleaning above the size threshold ({free} free). "
             f"Try --min-size 5.")
    else:
        approx = "≈" if any(b.approx for b in sure) else ""
        if sure:
            root = result.options.get("root")
            where = f"in {_short_path(root)}" if root else "on this Mac"
            _say(con, f"\n[bold]Free up to {approx}{human(total)} {where}[/bold] · "
                      f"{free} free now\n",
                 f"\nFree up to {approx}{human(total)} {where} · {free} free now\n")
        else:
            _say(con, f"\n[bold]Nothing here that rebuilds itself[/bold] · {free} free now\n",
                 f"\nNothing here that rebuilds itself · {free} free now\n")
        # A blank line between what's promised and what's listed apart.
        first_apart = next((b for b in buckets if b.key in ("leftover", "judge")), None)
        for b in buckets:
            if b is first_apart and sure:
                _echo("")
            style = BUCKET_STYLE.get(b.key, "default")
            size = ("≈" if b.approx else "") + human(b.size)
            _say(con, f"  {size:>10}  [{style}]{b.effect:<22}[/{style}] {b.what}",
                 f"  {size:>10}  {b.effect:<22} {b.what}", hang=37)
        if any(b.approx for b in buckets):
            _say(con, "  [dim]≈ matched by size; `epura dedupe` checks every file "
                      "before changing it[/dim]",
                 "  ≈ matched by size; `epura dedupe` checks every file before changing it")
    if kept:
        n = len(kept)
        _say(con, f"\n  [dim]Left alone: {n} item{'s' if n != 1 else ''} of your data "
                  f"({human(sum(i.size for i in kept))})[/dim]",
             f"\n  Left alone: {_n(n, 'item')} of your data ({human(sum(i.size for i in kept))})")

    biggest = sorted(_actionable(result), key=lambda i: -i.size)[:top]
    if biggest:
        width = max(40, _columns())
        _say(con, "\n[bold]Biggest items[/bold]", "\nBiggest items")
        for it in biggest:
            label = it.label if len(it.label) <= 24 else it.label[:23] + "…"
            path, note = _path_and_note(it, max(12, width - 41))
            _say(con, f"  {human(it.size):>10}  {label:<24}  {path}"
                      + (f" [dim]· {note}[/dim]" if note else ""),
                 f"  {human(it.size):>10}  {label:<24}  {path}" + (f" · {note}" if note else ""))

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
            _say(con, f"[dim]{note}[/dim]", note)


def _print_report(items, con) -> None:
    """Every item, as a table (`scan --details`)."""
    items = sorted(items, key=lambda i: (TIER_ORDER.get(i.tier, 3), -i.size))
    if con:
        from rich.table import Table
        table = Table(show_lines=False, expand=True)
        table.add_column("", width=6)
        table.add_column("Size", justify="right", width=9)
        table.add_column("What", width=22)
        table.add_column("Why / path", overflow="fold")
        for it in items:
            style, tag = TIER_STYLE[it.tier]
            src = "🤖" if it.source == "ai" else ""
            table.add_row(f"[{style}]{tag}[/{style}]", human(it.size),
                          f"{it.label} {src}".strip(),
                          f"{it.why}\n[dim]{_short_path(it.path)}[/dim]")
        con.print(table)
        _say(con, f"[dim]🤖 = labelled by AI · {TIER_LEGEND}[/dim]",
             f"🤖 = labelled by AI · {TIER_LEGEND}", hang=0)
    else:
        for it in items:
            _, tag = TIER_STYLE[it.tier]
            _echo(f"{tag} {human(it.size):>9}  {it.label:22}  {_short_path(it.path)}")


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
    more = "" if args.details else " · `--details` lists every item"
    _say(con, f"\n[bold]Nothing was changed.[/bold] Next: `epura clean` to choose what "
              f"to remove{more}",
         f"\nNothing was changed. Next: `epura clean` to choose what to remove{more}")
    return 0


def cmd_home(args) -> int:
    """`epura` in a terminal: scan, summarize, then clean using the same scan."""
    con = _console()
    result = _scan(args, con)
    _print_summary(result, con)
    if not _actionable(result) and not (result.docker and result.docker.reclaimable):
        return 0
    if _ask("\nPick what to clean? You choose each item, and nothing is removed until "
            "you type 'yes'. [Y/n] ") in ("n", "no"):
        _echo("Nothing changed. `epura clean` picks up from this scan for the next "
              f"{SCAN_REUSE_SECONDS // 60} minutes.")
        return 0
    return _clean(result, args, con)


def cmd_clean(args) -> int:
    con = _console()
    result = None if args.rescan else _load_scan(args)
    if result:
        _say(con, f"[dim]Using the scan from {_ago_short(result.created)} "
                  f"({_n(len(result.items), 'item')}). Add --rescan to scan again.[/dim]",
             f"Using the scan from {_ago_short(result.created)}. Add --rescan to scan again.")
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

    total = sum(i.size for i in actionable)
    _say(con, f"\n[bold]Choose what to clean[/bold] · {_n(len(actionable), 'item')}, up to "
              f"{human(total)}. Caches are deleted; everything else goes to the Trash.",
         f"\nChoose what to clean: {_n(len(actionable), 'item')}, up to {human(total)}.")
    queue = _select_tui(actionable) if _tui_available() else _select_prompts(actionable)
    if not queue:
        _echo("\nNothing selected. Nothing changed.")
        return 0
    return _confirm_and_clean(queue, args, con, result)


def _confirm_and_clean(queue: list, args, con, result: ScanResult | None = None,
                       command: str = "clean") -> int:
    """Show what's about to happen to the ticked items, ask for 'yes', then
    delete caches, trash the rest, and report the measured change."""
    # ---- final review + one explicit confirmation before anything moves ----
    deletes = [i for i in queue if _deletes_directly(i)]
    synced = [i for i in queue if i not in deletes and _deletes_in_synced_folder(i)]
    commands = [i for i in queue if i.kind == "command"]
    trashes = [i for i in queue if i not in deletes and i not in synced and i not in commands]
    _echo(f"\n{'─' * 60}")
    _echo(f"About to clean {_n(len(queue), 'item')}, {human(sum(i.size for i in queue))}:")
    risky = 0
    for heading, group in (
            ("Delete (caches that rebuild themselves):", deletes),
            ("Delete (project folders in iCloud Drive that rebuild with npm install, "
             "a fresh venv or the next build; the Trash can stall on these):", synced),
            ("Move to the Trash (you can get these back):", trashes),
            ("Run these commands:", commands)):
        if not group:
            continue
        _echo(f"\n  {heading}")
        for it in group:
            label = it.label if len(it.label) <= 22 else it.label[:21] + "…"
            line = f"    {human(it.size):>9}  {label:<22}  {_display_path(it)}"
            risk = git_risk(it.path) if it.kind == "dir" else None
            if getattr(it, "tracked", 0) == CANT_TELL:
                risk = risk or "git couldn't say whether it tracks files here"
            elif getattr(it, "tracked", 0):
                tracked = f"{_n(it.tracked, 'file')} tracked by git: source, not build output"
                risk = f"{risk}; {tracked}" if risk else tracked
            if risk:
                line += f"\n        ⚠️  {risk}"
                risky += 1
            if group is trashes and it.kind != "command" and in_synced_folder(it.path):
                line += ("\n        ☁  in iCloud Drive: removed from all your devices, "
                         "and moving it may take minutes")
            _echo(line)
    if risky:
        _echo(f"\n  ⚠️  {_n(risky, 'item')} above {_v(risky, 'carries', 'carry')} a git warning — review {_v(risky, 'it', 'them')}.")
    if synced or any(in_synced_folder(i.path) for i in trashes if i.kind != "command"):
        _echo("\n  ☁  Some items are in iCloud Drive. iCloud may take a while to sync the "
              "change, and to give the space back.")

    if getattr(args, "dry_run", False):
        _echo("\nDry run: nothing was deleted or moved.")
        return 0

    if _ask(f"\nType 'yes' to clean these {_n(len(queue), 'item')}: ") != "yes":
        _echo("Aborted. Nothing was deleted.")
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
                _echo(f"  {'ran' if ok else 'FAILED'}: {cmd.display}"
                      + (f" ({last})" if last else ""))
                if ok:
                    run.record("ran", cmd.display, it.size, it.label)
                done += 1
                continue
            if not os.path.lexists(it.path):
                _echo(f"  already gone: {_short_path(it.path)} (removed since the scan)")
                continue
            ok, reason = is_safe_to_trash(it.path)   # safety floor, re-checked at execution
            if not ok:
                _echo(f"  skipped (protected): {_short_path(it.path)} — {reason}")
                continue
            try:
                if it in deletes or it in synced:
                    _run_watched(remove_regenerable, it.path, con, f"Deleting {step}…")
                    run.record("deleted", it.path, it.size, it.label)
                    _echo(f"  deleted: {_short_path(it.path)}")
                else:
                    landed = _run_watched(trash, it.path, con, f"Moving to the Trash {step}…")
                    run.record("trashed", it.path, it.size, it.label, trash_path=landed or "")
                    trashed += it.size
                    _echo(f"  trashed: {_short_path(it.path)}")
                done += 1
            except Exception as e:
                _echo(f"  FAILED: {_short_path(it.path)} — {e}")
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
        _echo(f"Also: {human(result.dupes.reclaimable)} of duplicate models can be reclaimed "
              f"with `epura dedupe` (nothing gets deleted).")
    return 0


def _ask(prompt: str) -> str:
    trailing = prompt[len(prompt.rstrip(" ")):]
    try:
        return input(_wrapped(prompt.rstrip(" "), hang=0) + trailing).strip().lower()
    except (EOFError, KeyboardInterrupt):
        _echo()
        return "n"


def _is_interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _tui_available() -> bool:
    if not _is_interactive():
        return False
    try:
        import questionary  # noqa: F401
        return True
    except ImportError:
        return False


def _choice_widths(columns: int) -> tuple[int, int]:
    """(label, path) widths for a checklist row that fits on one line: a row
    that wraps breaks the checklist's redraw. Narrow terminals shorten the
    label too, not only the path."""
    room = max(30, columns - 6 - 17)    # 6: pointer and box; 17: size, AI mark, gaps, edge
    label = min(22, max(10, room // 2))
    return label, room - label


def _choice_title(it, path_budget: int, label_width: int = 22) -> str:
    # Fixed-width columns so everything lines up regardless of tier/AI marker:
    #   [   size] [AI] [label..............]  path
    size = human(it.size).rjust(9)
    ai = "🤖" if it.source == "ai" else "  "
    label = it.label if len(it.label) <= label_width else it.label[:label_width - 1] + "…"
    return f"{size}  {ai} {label:<{label_width}}  {_fit(_display_path(it), path_budget)}"


def _checklist_style():
    """One look for every checklist. ANSI color names, not hex, so the
    terminal's own theme (light or dark) picks a shade that reads on it."""
    from questionary import Style
    return Style([
        ("qmark", "fg:ansimagenta bold"),
        ("question", "bold"),
        ("pointer", "fg:ansicyan bold"),
        ("highlighted", "fg:ansicyan bold"),   # the row under the cursor
        ("selected", "fg:ansigreen"),          # ticked rows
        ("separator", "fg:ansibrightblack"),
        ("instruction", "fg:ansibrightblack"),
        ("answer", "fg:ansigreen bold"),
        ("text", ""),
    ])


def _select_tui(actionable):
    import questionary
    from questionary import Choice, Separator

    label_width, path_budget = _choice_widths(_columns())

    style = _checklist_style()

    # Same sections, in the same order, as the summary.
    stores = _model_stores()
    sections: dict[str, list] = {key: [] for key in SECTION_HEADINGS}
    for it in actionable:
        sections[_bucket_of(it, stores)].append(it)

    choices = []
    for key, heading in SECTION_HEADINGS.items():
        group = sorted(sections[key], key=lambda i: -i.size)
        if not group:
            continue
        if choices:
            choices.append(Separator(" "))
        choices.append(Separator(f"── {heading} · {human(sum(i.size for i in group))} ──"))
        for it in group:
            choices.append(Choice(title=_choice_title(it, path_budget, label_width), value=it,
                                  checked=_default_checked(it)))

    selected = questionary.checkbox(
        # Short, so it fits on one line: a prompt that wraps is redrawn as a
        # new copy on every key press in terminals that can't report the
        # cursor position (the "CPR" warning).
        "Tick what to clean:",
        choices=choices,
        pointer="❯",
        instruction="(space tick · a all · i invert · enter done)",
        style=style,
    ).ask()
    return selected or []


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
    gained = max(0, _free_bytes() - free_before)
    if gained or not trashed:
        _echo(f"\nFree space went up by {human(gained)} (measured).")
    else:
        _echo("\nFree space hasn't changed yet: what you cleaned is in the Trash.")
    if trashed:
        _echo(f"{human(trashed)} is in the Trash and frees its space once the Trash is emptied. "
              f"To undo: epura undo.")
        if offer_empty and sys.platform == "darwin" and _ask(
                "Empty the Trash now? This also removes anything else already in it. [y/N] ") == "y":
            ok, err = empty_trash()
            if ok:
                gained = max(0, _free_bytes() - free_before)
                _echo(f"Trash emptied. Free space is up by {human(gained)} in total.")
            else:
                _echo(f"The Trash wasn't emptied: {_trash_error(err)} "
                      "You can empty it yourself: right-click the Trash in the Dock.")
    _echo(f"Disk: {_free_space()}")
    _echo("Less than you expected? `epura why` shows what can hold on to space.")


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

    if others:
        _echo("Kept by other apps, and in your own folders:")
        for k in others:
            _echo(f"  {human(k.size):>9}  {k.name}  · {_n(k.files, 'file')} in {_short_path(k.path)}")
        _echo("")
    if not files:
        _echo("No local models found (looked in Ollama, LM Studio and the Hugging Face cache).")
        return 0
    total = sum(f.on_disk for f in files)
    _say(con, f"[bold]{len(files)} model {_v(len(files), 'file', 'files')}, {human(total)} on disk[/bold]",
         f"{len(files)} model {_v(len(files), 'file', 'files')}, {human(total)} on disk")
    for f in files:
        _echo(f"  {human(f.on_disk):>9}  {models.STORE_NAMES[f.store]:<12}  {f.title}")
        if args.paths:
            _say(con, f"             [dim]{_short_path(f.path)}[/dim]",
                 f"             {_short_path(f.path)}")

    reclaimable = sum(p[3] for p in plan)
    if plan:
        _say(con, "\n[bold]The same file, stored by more than one app:[/bold]",
             "\nThe same file, stored by more than one app:")
        for keep, copies, todo, reclaim in plan:
            group = [keep, *copies]
            state = f"{human(reclaim)} reclaimable" if todo else "already shared (cloned)"
            _echo(f"  {keep.title} · {human(keep.size)} × {len(group)} copies "
                  f"({_apps(group)}) · {state}")
    if reclaimable:
        _say(con, f"\n[bold]{human(reclaimable)} reclaimable.[/bold] Run `epura dedupe` to "
                  f"store each file once: every app keeps its file, nothing is deleted.",
             f"\n{human(reclaimable)} reclaimable. Run `epura dedupe` to store each file once.")
    _echo("\nTo remove a model for good: "
          + "; ".join(f"{models.STORE_NAMES[s]}: {h}" for s, h in models.REMOVE_HINTS.items()))
    if not args.paths:
        _echo("Add --paths to see where each file is.")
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
    _echo(f"\n{_n(len(todo), 'package file')} in {_n(len({c.env for _, c in todo}), 'project')} "
          f"{_v(len(todo), 'is', 'are')} stored more than once: up to {human(total)} reclaimable.")
    _echo("Every project keeps a working file at the same path; the bytes are stored once.\n")
    for name, n, size in packages.by_package(groups)[:15]:
        _echo(f"  {human(size):>9}  {name}  ({_n(n, 'file')})")
    if args.paths:
        _echo("")
        for g in groups[:30]:
            _echo(f"  {human(g.reclaimable):>9}  {_short_path(g.keep.path)}")
            for c in g.copies:
                _echo(f"             = {_short_path(c.path)}")

    if getattr(args, "dry_run", False):
        _echo("\nDry run: nothing was changed.")
        return 0
    if sys.platform != "darwin":
        _echo("\nReclaiming duplicates needs macOS (APFS clones). Nothing was changed.")
        return 1
    if _ask(f"\nType 'yes' to clone these {_n(len(todo), 'file')}: ") != "yes":
        _echo("Aborted. Nothing was changed.")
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
    _echo(f"\nCloned {_n(done, 'file')}" + (f", skipped {skipped} (changed since, or protected)"
                                           if skipped else "") + (f", {failed} failed" if failed
                                                                   else "") + ".")
    gained = max(0, _free_bytes() - free_before)
    _echo(f"Free space went up by {human(gained)} (measured).")
    _echo(f"Disk: {_free_space()}")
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
    _echo(f"Replace {len(todo)} duplicate model {_v(len(todo), 'file', 'files')} with APFS clones: "
          f"up to {human(total)} reclaimable.")
    _echo("Every app keeps a working file at the same path; the bytes are stored once.\n")
    for keep, f in todo:
        _echo(f"  {human(f.on_disk):>9}  {models.STORE_NAMES[f.store]:<12}  {f.title}")
        _say(con, f"             [dim]becomes a clone of the {models.STORE_NAMES[keep.store]} "
                  f"copy[/dim]",
             f"             becomes a clone of the {models.STORE_NAMES[keep.store]} copy")
        if args.paths:
            _say(con, f"             [dim]{_short_path(f.path)}\n             → "
                      f"{_short_path(keep.path)}[/dim]",
                 f"             {_short_path(f.path)}\n             → {_short_path(keep.path)}")

    if getattr(args, "dry_run", False):
        _echo("\nDry run: nothing was changed.")
        return 0
    if sys.platform != "darwin":
        _echo("\nReclaiming duplicates needs macOS (APFS clones). Nothing was changed.")
        return 1
    if _ask(f"\nType 'yes' to clone these {_n(len(todo), 'file')}: ") != "yes":
        _echo("Aborted. Nothing was changed.")
        return 0

    free_before = _free_bytes()
    lines = []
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
                lines.append(f"  skipped (protected): {_short_path(f.path)} — {reason}")
                advance(f.size)
                continue
            try:
                if keep.path not in digests:
                    digests[keep.path] = models.sha256_file(keep.path, on_bytes=advance)
                if models.replace_with_clone(keep.path, f.path, on_bytes=advance,
                                             keep_digest=digests[keep.path]):
                    models.record_clone(records, keep.path, f.path)
                    run.record("cloned", f.path, f.on_disk, f.title)
                    lines.append(f"  cloned: {f.title} ({models.STORE_NAMES[f.store]})")
                else:
                    lines.append(f"  skipped (not identical, or on another volume): {f.title}")
            except Exception as e:
                lines.append(f"  FAILED: {_short_path(f.path)} — {e}")
    _echo("\n".join(lines))
    models.save_clones(records)
    _invalidate_scan()
    gained = max(0, _free_bytes() - free_before)
    _echo(f"\nDone. Free space went up by {human(gained)} (measured).")
    _echo(f"Disk: {_free_space()}")
    return 0


# ---- ~/Downloads ----

DOWNLOAD_HEADINGS = {
    downloads.COPY: "EXACT COPIES · the same contents as a file that stays",
    downloads.INSTALLED: "INSTALLERS · the app is already installed",
    downloads.PARTIAL: "UNFINISHED DOWNLOADS · stopped more than a day ago",
    downloads.OTHER: "EVERYTHING ELSE · least recently used first",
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


def _shorten(text: str, room: int, middle: bool = False) -> str:
    if len(text) <= room:
        return text
    if middle:              # keep both ends: "same as FALLSEM2026…erial-I.pdf"
        head = (room - 1) // 2 + 1
        return text[:head] + "…" + text[len(text) - (room - 1 - head):]
    return text[:room - 1] + "…"


def _download_title(f: downloads.DownloadFile, width: int) -> str:
    """One checklist row. The file's name gets the room first; the note after
    it shrinks (to 16 characters at least) before the name is cut."""
    lead = f"{human(f.on_disk):>9}  {f.kind:<11}  "
    note = _download_note(f)
    room = width - len(lead) - 4            # 4: the "  · " between name and note
    note = _shorten(note, max(16, room - len(f.name)), middle=f.group == downloads.COPY)
    name = _shorten(f.name, max(16, room - len(note)))
    return f"{lead}{name}  · {note}"


def _pick_downloads(files: list) -> list:
    if _tui_available():
        import questionary
        from questionary import Choice, Separator
        width = max(40, _columns() - 8)
        choices = []
        for group, heading in DOWNLOAD_HEADINGS.items():
            members = [f for f in files if f.group == group]
            if not members:
                continue
            if choices:
                choices.append(Separator(" "))
            choices.append(Separator(f"── {heading} · {len(members)} · "
                                     f"{human(sum(f.on_disk for f in members))} ──"))
            choices.extend(Choice(title=_download_title(f, width), value=f, checked=f.ticked)
                           for f in members)
        return questionary.checkbox("Tick what to move to the Trash:", choices=choices,
                                    pointer="❯", style=_checklist_style(),
                                    instruction="(space tick · a all · i invert · enter done)"
                                    ).ask() or []
    # No terminal to draw a checklist in: offer the groups that start ticked, in bulk.
    picked = []
    for group in (downloads.COPY, downloads.INSTALLED, downloads.PARTIAL):
        members = [f for f in files if f.group == group]
        if members and _ask(f"\nMove {_n(len(members), 'file')} to the Trash: "
                            f"{DOWNLOAD_HEADINGS[group].lower()} "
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
    _echo(f"Sort {len(moves)} loose {_v(len(moves), 'file', 'files')} in {_short_path(root)} into folders:")
    for name, count in sorted(by_folder.items(), key=lambda kv: -kv[1]):
        _echo(f"  {count:>5}  → {name}/")
    left = sum(1 for f in files if os.path.dirname(f.path) == root) - len(moves)
    if left:
        _echo(f"  {_n(left, 'file')} {_v(left, 'stays', 'stay')}: unfinished, just downloaded, "
              "or of no common kind.")
    renamed = [dst for src, dst in moves if os.path.basename(src) != os.path.basename(dst)]
    if renamed:
        _echo(f"  {len(renamed)} get a number added, because the folder already has that name.")
    _echo("Nothing is deleted. `epura downloads` still finds them there, and "
          "`epura downloads --undo-sort` puts them back.")
    if args.dry_run:
        _echo("\nDry run: nothing was moved.")
        return 0
    if _ask(f"\nType 'yes' to sort these {_n(len(moves), 'file')}: ") != "yes":
        _echo("Aborted. Nothing was moved.")
        return 0
    done = downloads.apply_sort(moves, root)
    _echo(f"Sorted {_n(len(done), 'file')}.")
    if len(done) < len(moves):
        _echo(f"{len(moves) - len(done)} changed while sorting and stayed where they were.")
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
    _say(con, f"[bold]{len(files)} loose files in {_short_path(root)}, {human(total)}[/bold]",
         f"{len(files)} loose files in {_short_path(root)}, {human(total)}")
    for group, heading in DOWNLOAD_HEADINGS.items():
        members = [f for f in files if f.group == group]
        if members:
            _echo(f"  {human(sum(f.on_disk for f in members)):>9}  {len(members):>4}  "
                  f"{heading.split(' · ')[0].capitalize()}")
    stale = sum(1 for f in files if f.group == downloads.OTHER
                and time.time() - f.last_seen > 90 * 86400)
    if stale:
        others = any(f.group != downloads.OTHER for f in files)
        _echo(f"  {stale:,}{' of the rest' if others else ''} "
              f"{_v(stale, 'was', 'were')} last opened or downloaded 3+ months ago.")
    if folders:
        _echo(f"  {_n(folders, 'folder')} left alone: they may be projects or apps you unzipped.")

    picked = _pick_downloads(files)
    lonely = downloads.last_copies(picked, files)
    if lonely:
        names = ", ".join(f.name for f in lonely[:3]) + (" …" if len(lonely) > 3 else "")
        _echo(f"\n⚠️  You ticked every copy of {_n(len(lonely), 'file')} ({names}), so no "
              "copy would be left.")
        if _ask(f"Keep one copy of {_v(len(lonely), 'it', 'each')}? [Y/n] ") not in ("n", "no"):
            picked = [f for f in picked if f not in lonely]
            _echo(f"Keeping {names}.")
    if not picked:
        _echo("\nNothing selected. Nothing changed.")
        return 0

    _echo(f"\n{'─' * 60}")
    _echo(f"Move {_n(len(picked), 'file')} to the Trash, {human(sum(f.on_disk for f in picked))}:")
    for f in picked:
        _echo(f"  {human(f.on_disk):>9}  {f.name}  · {_download_note(f)}")
    if any(in_synced_folder(f.path) for f in picked):
        _echo("\n  ☁  These are in iCloud Drive: they'll be removed from all your devices.")
    if args.dry_run:
        _echo("\nDry run: nothing was moved.")
        return 0
    if _ask(f"\nType 'yes' to move these {_n(len(picked), 'file')} to the Trash: ") != "yes":
        _echo("Aborted. Nothing was moved.")
        return 0

    free_before = _free_bytes()
    trashed = moved = 0
    run = history.Run("downloads")
    try:
        for n, f in enumerate(picked, 1):
            if not os.path.lexists(f.path):
                _echo(f"  already gone: {f.name}")
                continue
            ok, reason = is_safe_to_trash(f.path)
            if not ok:
                _echo(f"  skipped (protected): {f.name} — {reason}")
                continue
            try:
                landed = _run_watched(trash, f.path, con,
                                      f"Moving to the Trash {n}/{len(picked)} · {f.name}…")
                run.record("trashed", f.path, f.on_disk, f.kind, trash_path=landed or "")
                trashed += f.on_disk
                moved += 1
            except Exception as e:
                _echo(f"  FAILED: {f.name} — {e}")
    except KeyboardInterrupt:
        _echo(f"\nStopped after {moved} of {_n(len(picked), 'file')}. Nothing else was moved.")
        _report_freed(free_before, trashed, offer_empty=False)
        return 130
    _echo(f"\nMoved {_n(moved, 'file')} to the Trash.")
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
    width = max(60, _columns())
    if con is None:
        _echo("\n".join(part for line in lines for part in _why_wrap(line, width)))
        return
    from rich.text import Text
    for line in lines:
        style = _why_style(line)
        for part in _why_wrap(line, width):
            con.print(Text(part, style=style), soft_wrap=True, highlight=False)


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
    ("epura frees space on your Mac without losing anything you care about. "
     "It only reads until you've ticked items and typed 'yes'.", []),
    ("Start here", [
        ("epura", "look at your disk, then pick what to clean"),
        ("epura why", "where your space went, and why deleting didn't free it"),
        ("epura need 30GB", "get to 30 GB free, giving up as little as possible"),
        ("epura projects", "every project: what it costs, what rebuilds, what git has"),
        ("epura downloads", "tidy ~/Downloads: copies, used installers, old files"),
    ]),
    ("Every command", [
        ("scan", "only reads: what you could free, grouped by what it costs you"),
        ("clean", "a checklist; nothing changes until you type 'yes'"),
        ("need", "a plan to reach a free-space target, cheapest first"),
        ("why", "where the used space is, and what holds on to it"),
        ("grew", "what took your space since last time"),
        ("projects", "every project's size and git state; --slim, --archive, --restore"),
        ("docker", "Docker's images, containers, volumes and cache, one by one"),
        ("xcode", "DerivedData, simulators, runtimes and device support, one by one"),
        ("downloads", "copies, installers you've used, old files; --sort files them into folders"),
        ("models", "your local AI models, and the ones stored twice"),
        ("dedupe", "store duplicate models once (each app keeps its file); --packages "
                   "does the same for virtualenvs and node_modules"),
        ("auto", "sort new downloads, keep space free: off until you turn it on"),
        ("watch", "how your disk changed; --install for a monthly reminder"),
        ("history", "what epura changed, and what can be put back"),
        ("undo", "put back the last run's items from the Trash; --run ID for an earlier one"),
        ("ignore", "never show or clean a path; no path lists what's ignored"),
        ("roots", "the folders epura looks for projects in; --add your own"),
        ("completion", "Tab completion for zsh, bash or fish"),
        ("setup", "let an AI name folders the built-in list doesn't know"),
        ("doctor", "which AI is in use, and which local AI servers are running"),
    ]),
    ("What the words mean", [
        ("CACHE", "an app makes it again by itself. Deleted straight away, because in the "
                  "Trash it would still use the space"),
        ("COPY", "an extra copy of a file that stays. Goes to the Trash"),
        ("CHECK", "could matter to you: look at it before you tick it. Goes to the Trash"),
        ("KEEP", "your data. Never offered for cleaning"),
        ("🤖", "named by the AI, from the path and size only; never ticked for you"),
    ]),
    ("What epura never does", [
        ("", "delete or move anything before you type 'yes'"),
        ("", "touch anything outside your home folder, or keychains, mail, photos, "
             "iCloud and app data"),
        ("", "read what's inside your files: the AI sees paths and sizes only"),
    ]),
    ("Undo", [
        ("Trash", "epura undo, or open the Trash, right-click an item, Put Back"),
        ("archive", "epura projects --restore NAME (from the Trash, or cloned again)"),
        ("--sort", "epura downloads --undo-sort"),
        ("dedupe", "nothing to undo: every app still has its own working file"),
        ("ignore", "epura ignore --remove <path>"),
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
            _say(con, heading, heading, hang=0)
            continue
        _say(con, f"\n[bold]{heading}[/bold]", f"\n{heading}")
        from rich.cells import cell_len
        width = max(cell_len(name) for name, _ in rows)
        for name, text in rows:
            if not name:
                _say(con, f"  ·  {text}", f"  ·  {text}", hang=5)
                continue
            style = {"CACHE": "green", "COPY": "magenta", "CHECK": "yellow",
                     "KEEP": "red"}.get(name, "cyan")
            pad = " " * (width - cell_len(name))
            _say(con, f"  [{style}]{name}[/{style}]{pad}  {text}",
                 f"  {name}{pad}  {text}", hang=width + 4)
    _say(con, "\n[dim]`epura help <command>` shows that command's options.[/dim]",
         "\n`epura help <command>` shows that command's options.")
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
        description="AI-aware disk cleaner that never deletes without asking.",
        epilog=(
            "examples:\n"
            "  epura              scan, see what can be freed, then choose what to clean\n"
            "  epura app          open the native Mac window\n"
            "  epura scan         read-only report (--details for every item)\n"
            "  epura clean        choose what to clean from a checklist\n"
            "  epura clean --dry-run   show what clean would do, change nothing\n"
            "  epura models       every local model, and the ones stored twice\n"
            "  epura dedupe       reclaim duplicate models as APFS clones\n"
            "  epura dedupe --packages   the same for virtualenvs and node_modules\n"
            "  epura compress     store toolchains, conda and apps compressed: same files\n"
            "  epura downloads    tidy ~/Downloads: copies, used installers, old files\n"
            "  epura downloads --sort   file Downloads into PDFs/, Slides/, … (--undo-sort)\n"
            "  epura need 30GB    get to 30 GB free, giving up as little as possible\n"
            "  epura why          where your space is, and why deleting didn't free it\n"
            "  epura grew         what took your space since last time\n"
            "  epura projects     every project: size, what rebuilds, git state\n"
            "  epura docker       Docker's images, volumes, cache, one by one (also: xcode)\n"
            "  epura history      what epura changed; epura undo puts it back\n"
            "  epura ignore PATH  never show or clean PATH (no PATH: list them)\n"
            "  epura roots --add DIR   also look for projects in DIR\n"
            "  epura watch --install   a monthly reminder of how your disk changed\n"
            "  epura setup        choose an AI provider / paste a key\n"
            "  epura help         what the words mean, what's safe, and how to undo\n"
        ))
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
