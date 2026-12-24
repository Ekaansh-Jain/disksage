"""Build a self-contained Epura disk image using a clean Python 3.11 environment."""

import hashlib
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from importlib.metadata import distribution
from pathlib import Path

import dmgbuild
import tomllib
from verify_dmg import verify

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from epura import desktop  # noqa: E402


def run(*args):
    subprocess.run(args, check=True)


def notices(resources):
    shutil.copyfile(ROOT / "LICENSE", resources / "LICENSE")
    licenses = resources / "Licenses"
    licenses.mkdir()
    shutil.copyfile(Path(sysconfig.get_path("stdlib")) / "LICENSE.txt", licenses / "Python.txt")
    for name in (
        "send2trash",
        "rich",
        "python-dotenv",
        "questionary",
        "certifi",
        "prompt-toolkit",
        "wcwidth",
        "Pygments",
        "markdown-it-py",
        "mdurl",
        "pyinstaller",
    ):
        for file in distribution(name).files:
            if file.name.upper().startswith(("LICENSE", "COPYING")):
                shutil.copyfile(file.locate(), licenses / f"{name}-{file.name}")


def build(tmp):
    identity = os.getenv("EPURA_SIGN_IDENTITY") or "-"
    profile = os.getenv("EPURA_NOTARY_PROFILE")
    if profile and identity == "-":
        raise ValueError("Notarization requires a Developer ID Application identity")
    flags = ["--timestamp", "--options", "runtime"] if identity != "-" else []
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    app = tmp / "Epura.app"
    contents = app / "Contents"
    os.chdir(ROOT)
    os.environ["PYTHONPATH"] = str(ROOT)
    os.environ["PYINSTALLER_CONFIG_DIR"] = str(tmp / "cache")
    run(
        sys.executable,
        "-m",
        "PyInstaller",
        "--distpath",
        tmp / "out",
        "--workpath",
        tmp / "work",
        HERE / "engine.spec",
    )
    desktop.compile_window(
        contents,
        {
            **desktop.app_info(),
            "CFBundleVersion": version,
            "CFBundleShortVersionString": version,
            "LSApplicationCategoryType": "public.app-category.utilities",
        },
    )
    (contents / "Helpers").mkdir()
    (tmp / "out/EpuraEngine.app").rename(contents / "Helpers/EpuraEngine.app")
    notices(contents / "Resources")
    run("codesign", "--force", "--sign", identity, *flags, app)
    run("codesign", "--verify", "--deep", "--strict", app)
    run("xcrun", "swift", HERE / "background.swift", tmp)
    image = tmp / f"Epura-{version}-{os.uname().machine}.dmg"
    dmgbuild.build_dmg(
        str(image),
        "Epura",
        settings={
            "files": [str(app)],
            "symlinks": {"Applications": "/Applications"},
            "icon_locations": {"Epura.app": (157, 180), "Applications": (483, 180)},
            "window_rect": ((140, 120), (640, 360)),
            "icon_size": 108,
            "text_size": 14,
            "icon": str(ROOT / "epura/Epura.icns"),
            "background": str(tmp / "install.png"),
            "format": "UDZO",
        },
    )
    run("codesign", "--force", "--sign", identity, *flags, image)
    if profile:
        run("xcrun", "notarytool", "submit", image, "--keychain-profile", profile, "--wait")
        run("xcrun", "stapler", "staple", image)
        run("xcrun", "stapler", "validate", image)
    verify(image)
    output = ROOT / "dist" / image.name
    output.parent.mkdir(exist_ok=True)
    shutil.copyfile(image, output)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".dmg.sha256").write_text(f"{digest}  {image.name}\n")
    print(output)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="epura-build-") as folder:
        build(Path(folder))
