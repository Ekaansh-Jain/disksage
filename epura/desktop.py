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
from pathlib import Path

from . import classify, cli, config, ignore, migrate, safety, scan, tools

IDENTIFIER = "com.ekaanshjain.epura"
SOURCE = Path(__file__).with_name("Epura.swift")


def app_info():
    return {
        "CFBundleIdentifier": IDENTIFIER,
        "CFBundleName": "Epura",
        "CFBundleIconFile": "Epura.icns",
        "NSAppleEventsUsageDescription": "Empty Finder’s Trash only when you confirm Empty Trash.",
        "CFBundleExecutable": "Epura",
        "CFBundlePackageType": "APPL",
        "LSMinimumSystemVersion": "13.0",
    }


def compile_window(contents: Path, info: dict):
    exe = contents / "MacOS/Epura"
    icon = SOURCE.with_suffix(".icns")
    exe.parent.mkdir(parents=True)
    (contents / "Resources").mkdir()
    shutil.copyfile(icon, contents / "Resources/Epura.icns")
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(
        [
            "/usr/bin/xcrun",
            "swiftc",
            "-parse-as-library",
            "-target",
            f"{os.uname().machine}-apple-macosx13.0",
            str(SOURCE),
            "-o",
            str(exe),
        ],
        check=True,
    )


def build(bundle: Path) -> Path:
    icon = SOURCE.with_suffix(".icns")
    info = {
        **app_info(),
        "Python": sys.executable,
        "PackageRoot": str(SOURCE.resolve().parent.parent),
        "Build": hashlib.sha256(SOURCE.read_bytes() + icon.read_bytes()).hexdigest(),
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
        subprocess.run(
            ["/usr/bin/codesign", "--force", "--sign", "-", str(contents.parent)], check=True
        )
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
    if os.path.basename(item.path) in scan.CRUFT_DIR_NAMES:
        return "Projects"
    if item.tier == "safe" or item.source == "cachedir":
        return "Caches"
    return "Other"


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
    if item.tracked or item.in_use:
        return "Tracked by Git or currently in use"
    if safety.in_synced_folder(item.path):
        return "Synced across devices"
    if item.path in nested:
        return "Contains separately listed items"
    return ""


def findings(options):
    args = Namespace(
        root=options.get("root") or None,
        min_size=options.get("minimum", 20),
        dup_size=options.get("duplicate", 50),
        big_size=options.get("large", 200),
        no_files=options.get("foldersOnly", False),
    )
    progress = scan.ScanProgress()
    walk, folders = cli._scan_local(args, progress)
    unknown = classify.annotate_known(folders)
    if options.get("ai") and unknown:
        outcome = classify.annotate_with_ai(unknown)
        if not outcome.ok:
            raise ValueError(outcome.message)
    cli._flag_project_folders(folders)
    cli._flag_pinned(folders)
    items = folders + classify.build_file_items(walk.files, args.big_size * cli.MB)
    return items, progress.files


def main():
    from .workspace import dispatch

    migrate.folders()
    config.load()
    try:
        request = json.load(sys.stdin)
        result = dispatch(request)
    except Exception as exc:
        result = {"error": str(exc) or type(exc).__name__}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
