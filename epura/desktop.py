"""Native macOS launcher and single-request JSON bridge over private pipes."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from argparse import Namespace
from functools import partial
from pathlib import Path

from . import (
    __version__,
    classify,
    cli,
    config,
    ignore,
    kinds,
    migrate,
    models,
    need,
    safety,
    scan,
    tools,
)

IDENTIFIER = "com.ekaanshjain.epura"
LOCAL_SIGNER = "Epura Local Signing"
SOURCE = Path(__file__).with_name("app")
ICON = Path(__file__).with_name("Epura.icns")
HASHES = os.path.join(models.STATE_DIR, "hashes.json")


def app_info():
    return {
        "CFBundleIdentifier": IDENTIFIER,
        "CFBundleName": "Epura",
        "CFBundleIconFile": "Epura.icns",
        "NSAppleEventsUsageDescription": "Empty Finder’s Trash only when you confirm Empty Trash.",
        **{
            f"NS{name}FolderUsageDescription": f"Measure what takes space in your {name} folder."
            for name in ("Desktop", "Documents", "Downloads")
        },
        "CFBundleExecutable": "Epura",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": __version__,
        "CFBundleVersion": __version__,
        "LSApplicationCategoryType": "public.app-category.utilities",
        "NSHumanReadableCopyright": "MIT License. Made by Ekaansh Jain.",
        "LSMinimumSystemVersion": "13.0",
        "Automatic": True,  # this app understands --automatic (see automatic.program)
    }


def sources():
    return sorted(SOURCE.glob("*.swift"))


def compile_window(contents: Path, info: dict):
    exe = contents / "MacOS/Epura"
    exe.parent.mkdir(parents=True)
    (contents / "Resources").mkdir()
    shutil.copyfile(ICON, contents / "Resources/Epura.icns")
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(
        [
            "/usr/bin/xcrun",
            "swiftc",
            "-parse-as-library",
            "-O",
            "-target",
            f"{os.uname().machine}-apple-macosx13.0",
            *map(str, sources()),
            "-o",
            str(exe),
        ],
        check=True,
    )
    # macOS picks a window's look from the SDK it says it was built with. Older
    # Command Line Tools would leave the sidebar and toolbar in the old style on
    # macOS 26; everything newer than 13 is checked for at run time.
    stamped = exe.with_name("stamped")
    subprocess.run(
        [
            "/usr/bin/xcrun",
            "vtool",
            "-set-build-version",
            "macos",
            "13.0",
            "26.0",
            "-replace",
            "-output",
            str(stamped),
            str(exe),
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    os.replace(stamped, exe)


def signer() -> str:
    """Who signs an app built on this Mac. macOS ties folder permissions to the
    signature, and an ad-hoc one ("-") changes with every build, so each update
    would ask for Desktop, Documents and Downloads again. A certificate named
    LOCAL_SIGNER in the keychain keeps them."""
    if chosen := os.environ.get("EPURA_SIGN_IDENTITY"):
        return chosen
    try:
        found = subprocess.run(
            ["/usr/bin/security", "find-identity", "-p", "codesigning"],
            capture_output=True, text=True, timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "-"
    return LOCAL_SIGNER if f'"{LOCAL_SIGNER}"' in found else "-"


def sign(app: Path, identity: str):
    command = ["/usr/bin/codesign", "--force", "--sign"]
    if identity != "-":
        try:
            subprocess.run([*command, identity, str(app)], check=True, timeout=120)
            return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            print(f"Could not sign with “{identity}”, so macOS will ask for folder access again.")
    subprocess.run([*command, "-", str(app)], check=True)


def build(bundle: Path) -> Path:
    code = b"".join(p.read_bytes() for p in (*sources(), Path(__file__), ICON))
    identity = signer()
    info = {
        **app_info(),
        "Python": sys.executable,
        "PackageRoot": str(SOURCE.resolve().parent.parent),
        "Build": hashlib.sha256(code).hexdigest(),
        "Signer": identity,
    }
    bundle = bundle.absolute()
    dest = bundle / "Contents"
    binary = dest / "MacOS/Epura"
    if bundle.exists():
        old = plistlib.loads((dest / "Info.plist").read_bytes())
        if old.get("CFBundleIdentifier") != IDENTIFIER:
            raise ValueError(f"Another app already exists at {bundle}")
        if old == info and binary.is_file() and (dest / "_CodeSignature/CodeResources").is_file():
            return binary
    bundle.parent.mkdir(parents=True, exist_ok=True)
    print("Building Epura.app with Swift. The first build can take a few minutes…", flush=True)
    with tempfile.TemporaryDirectory(dir=bundle.parent) as tmp:
        contents = Path(tmp) / "Epura.app/Contents"
        compile_window(contents, info)
        sign(contents.parent, identity)
        if bundle.exists():
            (dest / "_CodeSignature").mkdir(exist_ok=True)
            (dest / "Resources").mkdir(exist_ok=True)
            for name in (
                "MacOS/Epura",
                "Resources/Epura.icns",
                "Info.plist",
                "_CodeSignature/CodeResources",
            ):
                os.replace(contents / name, dest / name)
        else:
            contents.parent.rename(bundle)
    return binary


def installed_app() -> Path | None:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parents[5]
    for base in (Path("/Applications"), Path.home() / "Applications"):
        app = base / "Epura.app"
        if (app / "Contents/Helpers/EpuraEngine.app/Contents/MacOS/epura").is_file():
            return app
    return None


def launch() -> int:
    if sys.platform != "darwin":
        print("Epura.app needs macOS 13 or later.")
        return 1
    try:
        bundle = installed_app()
        if not bundle:
            bundle = Path.home() / "Applications/Epura.app"
            build(bundle)
        subprocess.run(["/usr/bin/open", str(bundle)], check=True)
    except (OSError, ValueError, plistlib.InvalidFileException, subprocess.CalledProcessError) as e:
        print(
            f"Could not open Epura.app: {e}\nCheck Apple Command Line Tools with xcrun --find swiftc."
        )
        return 1
    return 0


def category(item, stores):
    if item.tier == "keep":
        return "Protected"
    if item.kind == "duplicate":
        return "Duplicates"
    if item.kind == "file":
        return "Large files"
    if cli._bucket_of(item, stores) == "models":
        return "Models"
    if os.path.basename(item.path) in scan.CRUFT_DIR_NAMES or kinds.describe(item.path):
        return "Projects"
    if item.tier == "safe" or item.source == "cachedir":
        return "Caches"
    return "Other"


def section(item, stores):
    """The one heading an item is listed under in the window."""
    name = category(item, stores)
    if item.source == "leftover":
        return "Leftovers from removed apps"
    if name == "Other" and item.label.startswith(need.TOOLING_LABELS):
        return "Old tool versions"
    if name == "Other":
        library = os.path.join(scan.HOME, "Library") + os.sep
        return "App data" if item.path.startswith(library) else "Other folders"
    return {
        "Protected": "Left alone",
        "Duplicates": "Duplicate files",
        "Models": "AI models",
        "Projects": "Project build files",
    }.get(name, name)


def identity(path):
    st = os.lstat(path)
    return f"{st.st_dev}:{st.st_ino}:{st.st_mtime_ns}:{st.st_size}"


def blocked(item, nested):
    if item.tier not in ("safe", "duplicate", "review"):
        return "Protected by epura"
    ok, reason = safety.is_safe_to_trash(item.path)
    if not ok:
        return reason
    if os.path.islink(item.path) or ignore.is_ignored(item.path):
        return "Linked or ignored path"
    if any(Path(item.path) in p.parents for p in (SOURCE, Path(sys.executable))):
        return "Used by this installation of epura"
    if not tools.developer_tool("git") and any(
        (p / ".git").exists() for p in (Path(item.path), *Path(item.path).parents)
    ):
        return "Git is unavailable. Cannot verify this repository."
    if item.pinned:
        return f"{os.path.basename(item.pinned)} needs this version"
    if item.tracked:
        return "Git tracks files in it"
    if item.in_use:
        # com.example.app says little to anyone.
        name = "The app" if item.in_use.count(".") > 1 else item.in_use
        return f"{name} is open. Quit it first."
    if safety.in_synced_folder(item.path):
        return "Synced across devices"
    if item.path in nested:
        return "Contains separately listed items"
    return ""


def native_sizes(paths, stop, progress, shared=None):
    """Size folders with the window's own scanner, which reads whole folders in
    one call. None when it isn't there or answers oddly: Python sizes them.

    With `shared`, a size is only what removing the folder frees, and what stays
    in use because files elsewhere share it goes in there, by path."""
    sizer = os.environ.get("EPURA_SIZER", "")
    if not os.path.isfile(sizer):
        return None
    try:
        with subprocess.Popen(
            [sizer, "--measure"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as job:
            json.dump({"paths": list(paths), "stop": sorted(stop)}, job.stdin)
            job.stdin.close()
            sizes, files, size, rest = None, 0, 0, []
            for line in job.stdout:
                data = json.loads(line)
                if "sizes" in data:
                    sizes, rest = data["sizes"], data.get("shared", [])
                    break
                progress.add(data["files"] - files, data["bytes"] - size)
                files, size = data["files"], data["bytes"]
        if job.returncode == 0 and sizes and len(sizes) == len(paths):
            rest = [int(n) for n in rest] or [0] * len(sizes)
            if shared is None:
                return [int(n) + r for n, r in zip(sizes, rest, strict=True)]
            shared.update({p: r for p, r in zip(paths, rest, strict=True) if r})
            return [int(n) for n in sizes]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def load_hashes():
    try:
        with open(HASHES, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_hashes(hashes, paths):
    """Best effort: without it the next scan reads those files again."""
    try:
        os.makedirs(os.path.dirname(HASHES), exist_ok=True)
        with open(HASHES + ".tmp", "w", encoding="utf-8") as f:
            json.dump({p: h for p, h in hashes.items() if p in paths}, f)
        os.replace(HASHES + ".tmp", HASHES)
    except OSError:
        pass


def findings(options, progress=None, only=None, trouble=None):
    """Everything a scan offers. `only` re-checks just those paths, reading
    them afresh: that's what runs right before anything is removed. What went
    wrong without spoiling the list is added to `trouble`."""
    shared = {}
    args = Namespace(
        root=options.get("root") or None,
        min_size=options.get("minimum", 20),
        dup_size=options.get("duplicate", 50),
        big_size=options.get("large", 200),
        no_files=options.get("foldersOnly", False),
        only=only,
        measure=partial(native_sizes, shared=shared),
        shared=shared,
    )
    progress = progress or scan.ScanProgress()
    walk, folders = cli._scan_local(args, progress)
    unknown = classify.annotate_known(folders)
    if options.get("ai") and unknown:
        outcome = classify.annotate_with_ai(unknown)
        if not outcome.ok and trouble is not None:
            trouble.append(outcome.message)     # the list is as good without the names
    cli._flag_project_folders(folders)
    cli._flag_pinned(folders)
    for item in folders:
        rest = shared.get(item.path, 0)
        if item.tier == "keep" or safety.in_synced_folder(item.path):
            # Never removed, so its size is what it takes. (iCloud keeps a
            # copy of its own of every file it syncs, sharing the same bytes.)
            item.size += rest
        elif rest > 50 * cli.MB:
            item.why += (f"; another {classify.human(rest)} in it is shared with "
                         "other folders and stays until they go too")
    files = walk.files
    hashes = None
    if only is None:
        hashes = load_hashes()
    else:
        # Same length is what makes two files possible copies of each other.
        lengths = {f.size for f in files if f.path in only}
        files = [f for f in files if f.size in lengths]
    items = folders + classify.build_file_items(files, args.big_size * cli.MB, hashes)
    if only is None:
        save_hashes(hashes, {f.path for f in files})
    else:
        items = [i for i in items if i.kind == "dir" or i.path in only]
    return items, progress.files


def main():
    from .workspace import dispatch

    # The pipe carries JSON lines and nothing else, whatever a command prints.
    out, sys.stdout = sys.stdout, sys.stderr

    def send(data):
        out.write(json.dumps(data) + "\n")
        out.flush()

    migrate.folders()
    config.load()
    try:
        request = json.load(sys.stdin)
        result = dispatch(request, send if request.get("stream") else None)
    except Exception as exc:
        result = {"error": str(exc) or type(exc).__name__}
    send(result)


if __name__ == "__main__":
    main()
