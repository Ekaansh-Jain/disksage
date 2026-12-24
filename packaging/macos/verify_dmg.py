"""Verify a drag-installed copy after ejecting the disk image."""

import json
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs)


def check_window(app, home):
    """Exercise a Finder-style launch on a logged-in Mac."""
    run("xcrun", "swift", Path(__file__).with_name("check_window.swift"), app, home, timeout=90)
    print("Verified the installed SwiftUI window.")


def verify(image, window=False):
    if not __debug__:
        raise RuntimeError("Installer verification requires Python assertions")
    run("hdiutil", "verify", image)
    run("codesign", "--verify", "--strict", image)
    with tempfile.TemporaryDirectory(prefix="epura-test-") as folder:
        tmp = Path(folder).resolve()
        mount = tmp / "volume"
        app = tmp / "Test Applications/Epura.app"
        app.parent.mkdir()
        run(
            "hdiutil",
            "attach",
            "-readonly",
            "-nobrowse",
            "-noautoopen",
            "-mountpoint",
            mount,
            image,
        )
        try:
            assert os.readlink(mount / "Applications") == "/Applications"
            assert (mount / ".DS_Store").is_file()
            run("ditto", mount / "Epura.app", app)
        finally:
            run("hdiutil", "detach", mount)
        run("codesign", "--verify", "--strict", "--deep", app)
        contents = app / "Contents"
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        assert not {"Python", "PackageRoot"}.intersection(info)
        assert not list(contents.rglob(".env"))
        gui = contents / "MacOS/Epura"
        helper = contents / "Helpers/EpuraEngine.app/Contents/MacOS/epura"
        libs = [
            p for p in contents.rglob("*") if p.suffix in (".so", ".dylib") or p.name == "Python"
        ]
        for line in run("otool", "-L", gui, helper, *libs).splitlines():
            if line.startswith("\t"):
                assert line.strip().startswith(("@", "/usr/lib/", "/System/Library/")), line
        home = tmp / "Clean Home"
        root = home / "Projects"
        cache = root / "example/node_modules"
        cache.mkdir(parents=True)
        (cache.parent / "package.json").write_text("{}")
        (cache / "test.bin").write_bytes(os.urandom(1500000))
        env = {
            "HOME": str(home),
            "XDG_STATE_HOME": str(home / "state"),
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "PYTHONPATH": "/nonexistent",
            "PYTHONHOME": "/nonexistent",
        }
        check = {"cwd": home, "env": env, "timeout": 60}
        assert info["CFBundleShortVersionString"] in run(helper, "--version", **check)
        scan = run(helper, "scan", "--no-ai", "--root", root, "--min-size", "1", "--json", **check)
        assert "node_modules" in scan and json.loads(scan)
        report = json.loads(run(gui, "--check-scan", root, **check))
        assert report["home"] == str(home)
        assert any(row["path"] == str(cache) for row in report["rows"]), str(report)[:400]

        def request(**data):
            return json.loads(run(helper, "--desktop", input=json.dumps(data), **check))

        paper = home / "Downloads/paper.pdf"
        paper.parent.mkdir()
        paper.write_bytes(b"fixture")
        os.utime(paper, (1, 1))
        for mode in ("sort", "unsort"):
            plan = request(mode=mode)
            assert plan["home"] == str(home) and len(plan["rows"]) == 1, str(plan)[:300]
            selection = [plan["rows"][0]["id"]]
            assert "error" in request(mode=mode, ids=selection)
            result = request(mode=mode, ids=selection, confirm="yes")
            assert "Completed 1 of 1" in result["result"], result
            assert paper.exists() == (mode == "unsort")
        assert paper.read_bytes() == b"fixture"
        if window:
            check_window(app, home)
        print(
            "Verified image, copied app, dependencies, CLI, native scan, confirmation, sort and undo."
        )


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(), window="--window" in sys.argv[2:])
