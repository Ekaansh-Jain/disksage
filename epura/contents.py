"""Look inside a folder before judging it by its name.

Two questions, both answered from the folder's own files:

- Does it hold something you made, that no download brings back? Game worlds
  and saves, a database server's data, a git repository, keys and
  certificates, project files, a Windows (Wine) drive. A folder that does is
  never offered as a leftover, whatever its name says.
- Is it really a Chromium cache? A folder called "Cache" can be anything; one
  laid out the way Chromium (Chrome, Electron apps: VS Code, Slack, Discord, …)
  writes its disk cache, with an index and data files, is one, and the app
  rebuilds it.

The walk is bounded (entries and depth), so a huge folder costs a fraction of
a second, and it never opens a file: names and layout are enough.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

MAX_ENTRIES = 40_000
MAX_DEPTH = 8

# Folder names never worth walking into: they're caches or packages' insides.
# Nor are folders of files an app ships (extensions, resources, packages):
# a certificate bundle or an icon there is the app's, not yours.
_SKIP_DIRS = {"Cache", "Cache_Data", "Code Cache", "GPUCache", "DawnCache",
              "DawnWebGPUCache", "DawnGraphiteCache", "GrShaderCache", "ShaderCache",
              "CachedData", "node_modules", "__pycache__", "Crashpad", "logs", "Logs",
              "Extensions", "extensions", "Resources", "resources", "site-packages",
              "lib", "libraries", "assets", "runtime", "versions", "Engines", "Frameworks",
              "Contents"}                     # a bundle's insides, even one not named .app
# Settings files that share a project format's extension.
_SETTINGS_FILES = {"userpref.blend", "startup.blend"}

_DOC_EXT = {".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt", ".odt", ".ods", ".pages",
            ".numbers", ".psd", ".ai", ".sketch", ".fig", ".blend", ".kra", ".xcf", ".aep",
            ".prproj", ".als", ".flp", ".ptx", ".cpr", ".rpp", ".mscz", ".ora", ".procreate"}
# Key stores, and private keys by name. A bare .pem is usually a public
# certificate bundle an app ships, so it counts only when its name says key.
_SECRET_EXT = {".p12", ".pfx", ".kdbx", ".keystore", ".jks", ".ovpn", ".lic", ".license"}
_SECRET_NAMES = {"id_rsa", "id_ed25519", "id_ecdsa", "wallet.dat", "credentials.json",
                 "keystore", "license.dat"}
_SAVE_EXT = {".sav", ".save", ".savegame", ".sl2", ".ess", ".gam"}
_SAVE_DIRS = {"saves", "savegames", "savedata", "saved games", "save", "savefiles"}
_VM_EXT = {".vmdk", ".vdi", ".qcow2", ".vhd", ".vhdx", ".hdd"}


@dataclass
class Contents:
    found: dict[str, int] = field(default_factory=dict)   # what -> how many
    complete: bool = True            # False when the walk hit its limits
    examples: dict[str, str] = field(default_factory=dict)  # what -> one path, for messages

    @property
    def precious(self) -> bool:
        return bool(self.found)

    def describe(self) -> str:
        """'3 Minecraft worlds and a MySQL database'"""
        parts = []
        for what, n in self.found.items():
            singular, plural = _NAMES[what]
            parts.append(plural.format(n=n) if n > 1 else singular)
        if len(parts) > 1:
            return ", ".join(parts[:-1]) + " and " + parts[-1]
        return parts[0] if parts else ""


_NAMES = {
    "world": ("a Minecraft world", "{n} Minecraft worlds"),
    "saves": ("game saves", "game saves"),
    "database": ("a database server's data", "{n} database servers' data"),
    "git": ("a git repository", "{n} git repositories"),
    "secret": ("a key or certificate", "{n} keys or certificates"),
    "document": ("a project file", "{n} project files"),
    "wine": ("a Windows (Wine) drive", "{n} Windows (Wine) drives"),
    "vm": ("a virtual machine disk", "{n} virtual machine disks"),
}


def inspect(path: str) -> Contents:
    """What a folder holds that nothing could bring back."""
    out = Contents()

    def add(what: str, where: str, count: bool = True) -> None:
        out.found[what] = out.found.get(what, 0) + 1 if count else 1
        out.examples.setdefault(what, os.path.relpath(where, path))

    base = path.rstrip(os.sep).count(os.sep)
    seen = 0
    for dirpath, dirnames, filenames in os.walk(path):
        seen += len(dirnames) + len(filenames)
        if seen > MAX_ENTRIES:
            out.complete = False
            break
        names = set(filenames)
        lower_dir = os.path.basename(dirpath).lower()
        if "level.dat" in names:
            add("world", dirpath)
            dirnames[:] = []                 # a world's insides are the world
            continue
        if "ibdata1" in names or "PG_VERSION" in names or "WiredTiger" in names:
            add("database", dirpath)
            dirnames[:] = []
            continue
        if ".git" in dirnames and os.path.isfile(os.path.join(dirpath, ".git", "HEAD")):
            add("git", dirpath)
            dirnames[:] = []
            continue
        if "drive_c" in dirnames and os.path.isdir(os.path.join(dirpath, "drive_c", "windows")):
            add("wine", dirpath)
            dirnames[:] = []
            continue
        if lower_dir in _SAVE_DIRS and filenames:
            add("saves", dirpath, count=False)
        for f in filenames:
            stem, ext = os.path.splitext(f.lower())
            where = os.path.join(dirpath, f)
            if ext in _SAVE_EXT:
                add("saves", where, count=False)
            elif ext in _DOC_EXT and f.lower() not in _SETTINGS_FILES:
                add("document", where)
            elif (ext in _SECRET_EXT or f.lower() in _SECRET_NAMES or stem in _SECRET_NAMES
                  or (ext in (".pem", ".key") and "private" in stem)):
                add("secret", where)
            elif ext in _VM_EXT:
                add("vm", where)
        if dirpath.count(os.sep) - base >= MAX_DEPTH:
            dirnames[:] = []
        else:
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS
                           and not d.endswith((".app", ".AppBundle", ".bundle", ".framework"))]
    return out


_ENTRY = re.compile(r"^[0-9a-f]{16}_[0-9s]$")          # simple-cache entry: 0092ad4b49824fe3_0
_HASH_DIR = re.compile(r"^[0-9a-f]{40}$")              # VS Code CachedData: one per build
# What may sit beside a cache's data inside a Chromium cache folder.
_CACHE_PARTS = {"Cache_Data", "No_Vary_Search", "js", "wasm", "webui_js", "electron-preload",
                "index-dir"}


def _cache_files(p: str) -> bool:
    """One Chromium cache store: the block-file backend (index + data_N), or
    the simple backend (index-dir/the-real-index and hex-named entries)."""
    try:
        names = os.listdir(p)
    except OSError:
        return False
    if "index" in names and "data_0" in names:
        return True
    files = [n for n in names if n not in ("index", "index-dir", ".DS_Store")]
    entries = sum(1 for n in files if _ENTRY.match(n))
    simple = "index-dir" in names or entries
    # Preload caches (electron-preload) hold <hash>-<hash>.cache files.
    preload = files and all(n.endswith(".cache") for n in files)
    return bool(simple and (not files or entries >= len(files) * 0.9)) or bool(preload)


def is_chromium_cache(path: str) -> bool:
    """True only for a folder laid out the way Chromium and Electron write
    their caches, judged from the names on disk:

    - the HTTP and GPU caches (Cache, Cache_Data, GPUCache, …): one store;
    - Cache/ holding Cache_Data/ (and No_Vary_Search/);
    - Code Cache/ holding js/, wasm/ and electron-preload/ stores;
    - VS Code's CachedData/: one folder per build, named by its commit hash,
      each holding Chromium's code cache ("chrome")."""
    if _cache_files(path):
        return True
    try:
        kids = [n for n in os.listdir(path) if n != ".DS_Store"]
    except OSError:
        return False
    if not kids:
        return False
    if all(_HASH_DIR.match(k) for k in kids):
        return all(os.path.isdir(os.path.join(path, k, "chrome")) for k in kids)
    if not all(k in _CACHE_PARTS for k in kids):
        return False
    stores = [k for k in kids if k not in ("No_Vary_Search", "index-dir")]
    return bool(stores) and all(_cache_files(os.path.join(path, k)) for k in stores)
