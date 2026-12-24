# Keep the interpreter and extension modules in a signed, relocatable helper bundle.
import os
from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata

root = Path(SPECPATH).parents[1]
analysis = Analysis(
    [str(Path(SPECPATH) / "engine.py")],
    pathex=[str(root)],
    datas=copy_metadata("epura"),
    excludes=["pytest", "tkinter", "dmgbuild", "setuptools"],
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz, analysis.scripts, [], exclude_binaries=True, name="epura", console=True,
    codesign_identity=os.environ.get("EPURA_SIGN_IDENTITY") or None,
)
folder = COLLECT(exe, analysis.binaries, analysis.datas, name="engine")
app = BUNDLE(
    folder, name="EpuraEngine.app", icon=str(root / "epura/Epura.icns"),
    bundle_identifier="com.ekaanshjain.epura.engine",
    info_plist={"LSMinimumSystemVersion": "13.0", "LSUIElement": True},
)
