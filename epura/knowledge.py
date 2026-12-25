"""The baked-in brain.

Every entry here is a piece of knowledge that used to require a smart model to
"just know". Encoding it once makes the tool fast, offline, free, and — most
importantly — *consistent*. The LLM is only consulted for things NOT covered
here (see classify.py).

Tiers:
    safe   -> regenerates on its own; deleting it costs nothing but time
    review -> reclaimable, but you choose (a reinstall/redownload is needed)
    keep   -> never suggest deleting; real data or sandbox state

Rules are matched most-specific-first. The first match wins.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from fnmatch import fnmatch

from . import kinds

HOME = os.path.expanduser("~")


@dataclass(frozen=True)
class Hit:
    tier: str          # "safe" | "review" | "keep"
    label: str         # human name for the thing
    why: str           # one line: why it's safe / why to keep
    source: str = "knowledge"


@dataclass(frozen=True)
class Rule:
    # match if fnmatch(full_path, path_glob) OR basename matches name_glob
    tier: str
    label: str
    why: str
    path_glob: str | None = None
    name_glob: str | None = None


def _h(p: str) -> str:
    return os.path.join(HOME, p)


# Order matters: put narrow rules before broad ones.
RULES: list[Rule] = [
    # ---- KEEP: never delete these (real data / sandbox state) ----
    Rule("keep", "Keychains", "your saved passwords and certificates",
         path_glob=_h("Library/Keychains*")),
    Rule("keep", "App sandbox data", "live app data, not a cache",
         path_glob=_h("Library/Containers/*")),
    Rule("keep", "Shared app data", "shared app state, not a cache",
         path_glob=_h("Library/Group Containers/*")),
    Rule("keep", "Photos library", "your photo library",
         name_glob="*.photoslibrary"),
    Rule("keep", "Mail data", "downloaded mail and attachments",
         path_glob=_h("Library/Mail*")),
    Rule("keep", "Messages history", "your iMessage history",
         path_glob=_h("Library/Messages*")),
    Rule("keep", "iPhone/iPad backups",
         "real data; remove old ones in Finder > your device > Manage Backups",
         path_glob="*/Application Support/MobileSync*"),

    # ---- SAFE: caches that always regenerate ----
    Rule("safe", "pip download cache", "Python re-downloads on next install",
         path_glob="*/Caches/pip"),
    Rule("safe", "pip cache", "Python re-downloads on next install",
         path_glob=_h(".cache/pip")),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/Google*"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/BraveSoftware*"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/com.operasoftware*"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/Firefox"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/Mozilla"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/Arc"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/company.thebrowser.Browser"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/Comet"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/com.microsoft.edgemac*"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/Microsoft Edge*"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/com.vivaldi.Vivaldi"),
    Rule("safe", "Browser cache", "the browser rebuilds it automatically",
         path_glob="*/Caches/Chromium"),
    Rule("safe", "Spotify cache", "streamed audio cache, re-fills on play",
         path_glob="*/Caches/com.spotify*"),
    Rule("safe", "Playwright browsers", "re-downloaded by `playwright install`",
         path_glob="*/Caches/ms-playwright"),
    Rule("safe", "Electron updater leftovers", "old app-update staging",
         name_glob="*.ShipIt"),
    Rule("safe", "Homebrew downloads", "re-downloaded on next `brew` install",
         path_glob="*/Caches/Homebrew*"),
    Rule("safe", "npm cache", "npm re-downloads on next install",
         path_glob="*/.npm/_cacache"),
    Rule("safe", "npx cache", "npx re-downloads a package the next time you run it",
         path_glob="*/.npm/_npx"),
    # uv's cache is a download cache like pip's. (CACHEDIR.TAG alone stays
    # CHECK: Cargo tags its `target` folders too, and those are slow to rebuild.)
    Rule("safe", "uv cache", "uv re-downloads on next install",
         path_glob="*/.cache/uv"),
    Rule("safe", "uv cache", "uv re-downloads on next install",
         path_glob="*/Caches/uv"),
    Rule("safe", "Yarn cache", "yarn re-downloads on next install",
         path_glob="*/Caches/Yarn*"),
    Rule("safe", "Gradle cache", "re-downloaded on next build",
         path_glob="*/.gradle/caches"),
    Rule("safe", "Xcode DerivedData", "Xcode rebuilds it on next build",
         path_glob="*/Developer/Xcode/DerivedData*"),
    Rule("safe", "Simulator caches", "regenerated by the simulator",
         path_glob="*/Developer/CoreSimulator/Caches*"),
    Rule("review", "Xcode device support", "debug files for devices you plugged in; "
         "Xcode copies them again next time",
         path_glob="*/Developer/Xcode/*OS DeviceSupport"),
    Rule("review", "Xcode archives", "builds you archived; keep the ones you shipped, "
         "to read their crash reports",
         path_glob="*/Developer/Xcode/Archives"),
    # Only conda's own folders: a folder called pkgs in a monorepo is source.
    Rule("safe", "conda package cache", "conda re-downloads packages",
         path_glob="*/*conda3/pkgs"),
    Rule("safe", "conda package cache", "conda re-downloads packages",
         path_glob="*/miniforge3/pkgs"),
    Rule("safe", "conda package cache", "conda re-downloads packages",
         path_glob="*/mambaforge/pkgs"),
    Rule("safe", "Python bytecode", "regenerated automatically",
         name_glob="__pycache__"),
    Rule("safe", "pytest cache", "regenerated on next test run",
         name_glob=".pytest_cache"),
    Rule("safe", "mypy cache", "regenerated on next type-check",
         name_glob=".mypy_cache"),
    Rule("safe", "ruff cache", "regenerated on next lint",
         name_glob=".ruff_cache"),
    Rule("safe", "Turbo cache", "regenerated build cache",
         name_glob=".turbo"),
    Rule("safe", "Cargo registry cache", "Cargo re-downloads crates on next build",
         path_glob="*/.cargo/registry"),
    Rule("safe", "Cargo git checkouts", "Cargo re-fetches git dependencies on next build",
         path_glob="*/.cargo/git"),
    Rule("safe", "Go build cache", "Go rebuilds it on next build",
         path_glob="*/Caches/go-build"),
    Rule("safe", "pre-commit environments", "pre-commit sets them up again on the next commit",
         path_glob="*/.cache/pre-commit"),
    Rule("safe", "pnpm metadata cache", "pnpm re-downloads it on next install",
         path_glob="*/Caches/pnpm"),
    Rule("safe", "Yarn cache", "yarn re-downloads on next install",
         path_glob="*/.yarn/berry/cache"),
    Rule("safe", "Corepack downloads", "Corepack re-downloads yarn and pnpm when you run them",
         path_glob="*/.cache/node/corepack"),
    Rule("safe", "Go build cache", "Go rebuilds it on next build",
         path_glob="*/.cache/go-build"),
    Rule("safe", "golangci-lint cache", "regenerated on next lint",
         path_glob="*/Caches/golangci-lint"),
    Rule("safe", "Composer cache", "Composer re-downloads on next install",
         path_glob="*/.composer/cache"),
    Rule("safe", "Ivy cache", "sbt re-downloads on next build",
         path_glob="*/.ivy2/cache"),
    Rule("safe", "Terraform provider cache", "`terraform init` downloads providers again",
         path_glob="*/.terraform.d/plugin-cache"),
    Rule("safe", "minikube downloads", "re-downloaded on next `minikube start`",
         path_glob="*/.minikube/cache"),
    Rule("safe", "CocoaPods cache", "re-downloaded on next `pod install`",
         path_glob="*/Caches/CocoaPods"),
    Rule("safe", "Bun cache", "Bun re-downloads on next install",
         path_glob="*/.bun/install/cache"),
    Rule("safe", "Deno cache", "Deno re-downloads on next run",
         path_glob="*/Caches/deno"),
    Rule("safe", "TypeScript cache", "type definitions re-fetched by your editor",
         path_glob="*/Caches/typescript"),
    Rule("safe", "node-gyp headers", "re-downloaded on next native build",
         path_glob="*/Caches/node-gyp"),
    Rule("safe", "JetBrains caches", "indexes your IDE rebuilds when you open a project",
         path_glob="*/Caches/JetBrains"),
    Rule("safe", "Gradle distributions", "the Gradle wrapper re-downloads them",
         path_glob="*/.gradle/wrapper/dists"),
    Rule("safe", "VS Code extension installers", "copies of extensions you already installed",
         name_glob="CachedExtensionVSIXs"),
    Rule("safe", "Arduino installers", "downloaded installers, re-fetched",
         path_glob=_h("Library/Arduino15/staging")),

    # ---- SAFE: caches buried inside app folders (found by drilling) ----
    Rule("safe", "GPU shader cache", "regenerated by the app",
         name_glob="GPUCache"),
    Rule("safe", "Shader cache", "regenerated by the app",
         name_glob="ShaderCache"),
    Rule("safe", "Shader cache", "regenerated by the app",
         name_glob="GrShaderCache"),
    Rule("safe", "Code cache", "regenerated by the app",
         name_glob="Code Cache"),
    Rule("safe", "Crash reports", "old crash dumps",
         name_glob="Crashpad"),
    Rule("safe", "Extension cache", "re-fetched by the browser",
         name_glob="Component Crx Cache"),
    Rule("safe", "Extension cache", "re-fetched by the browser",
         name_glob="component_crx_cache"),

    # ---- REVIEW: reclaimable but needs a reinstall/redownload ----
    Rule("review", "Node modules", "regenerates with `npm install`",
         name_glob="node_modules"),
    Rule("review", "Python virtualenv", "recreate with a fresh venv + install",
         name_glob=".venv"),
    Rule("review", "Python virtualenv", "recreate with a fresh venv + install",
         name_glob="venv"),
    Rule("review", "Build output", "regenerates on next build",
         name_glob="dist"),
    Rule("review", "Build output", "regenerates on next build",
         name_glob="build"),
    Rule("review", "Next.js build", "regenerates on next build",
         name_glob=".next"),
    Rule("review", "Rust/Java target dir", "regenerates on next build",
         name_glob="target"),

    Rule("review", "SvelteKit build", "regenerates on next build", name_glob=".svelte-kit"),
    Rule("review", "Angular cache", "regenerates on next build", name_glob=".angular"),
    Rule("review", "Parcel cache", "regenerates on next build", name_glob=".parcel-cache"),
    Rule("review", "Dart build files", "regenerates with `dart pub get`", name_glob=".dart_tool"),
    Rule("review", "tox environments", "recreated on next `tox` run", name_glob=".tox"),
    Rule("review", "nox environments", "recreated on next `nox` run", name_glob=".nox"),
    Rule("review", "Swift build output", "regenerates on next `swift build`",
         name_glob=".build"),
    Rule("review", "CocoaPods in a project", "regenerates with `pod install`",
         name_glob="Pods"),
    Rule("review", "Terraform providers", "`terraform init` downloads them again; "
         "it also remembers the selected workspace", name_glob=".terraform"),

    # ---- REVIEW: ML leftovers (can hold results you can't regenerate) ----
    Rule("review", "Weights & Biases runs", "local run files; safe once runs are synced",
         name_glob="wandb"),
    Rule("review", "MLflow runs", "experiment history; keep it if you still need it",
         name_glob="mlruns"),
    Rule("review", "Lightning logs", "logs and checkpoints; may hold trained weights",
         name_glob="lightning_logs"),
    Rule("review", "Jupyter autosaves", "autosaved copies of your notebooks",
         name_glob=".ipynb_checkpoints"),
    Rule("review", "Go module cache", "re-downloaded on next build; `go clean -modcache` removes it",
         path_glob="*/go/pkg/mod"),
    Rule("review", "Dart/Flutter packages", "re-fetched by `flutter pub get`; global tools too",
         path_glob="*/.pub-cache"),
    Rule("review", "Poetry cache and envs", "holds Poetry's virtualenvs as well as downloads",
         path_glob="*/Caches/pypoetry"),
    Rule("review", "Android emulators", "each emulator's disk: its apps and data go with it",
         path_glob="*/.android/avd"),
    Rule("review", "Android system images", "re-download them in Android Studio's SDK Manager",
         path_glob="*/Android/sdk/system-images"),
    Rule("review", "Old Node version (nvm)", "not the one you use; `nvm install` brings it back, "
         "but a project's .nvmrc may need it",
         path_glob="*/.nvm/versions/node/*"),
    Rule("review", "Old Python version (pyenv)", "not the one you use; `pyenv install` brings it "
         "back, but a project's .python-version may need it",
         path_glob="*/.pyenv/versions/*"),
    Rule("review", "Old Rust toolchain", "not your default; `rustup toolchain install` brings it "
         "back, but a project's rust-toolchain file may need it",
         path_glob="*/.rustup/toolchains/*"),
    Rule("review", "pnpm store", "shared by your projects; `pnpm store prune` removes only "
         "what none of them uses", path_glob="*/Library/pnpm/store"),
    Rule("review", "pnpm store", "shared by your projects; `pnpm store prune` removes only "
         "what none of them uses", path_glob="*/.pnpm-store"),
    Rule("review", "NuGet packages", "re-downloaded on next `dotnet restore`",
         path_glob="*/.nuget/packages"),
    Rule("review", "Vagrant boxes", "re-downloaded by `vagrant up`",
         path_glob="*/.vagrant.d/boxes"),
    Rule("review", "Puppeteer browsers", "`npx puppeteer browsers install` brings them back",
         path_glob="*/.cache/puppeteer"),
    Rule("review", "Whisper models", "re-downloaded on next use",
         path_glob="*/.cache/whisper"),
    Rule("review", "Maven repository", "re-downloaded on next build",
         path_glob="*/.m2/repository"),
    Rule("review", "Arduino board cores", "re-add via Boards Manager",
         path_glob=_h("Library/Arduino15/packages")),
    Rule("review", "Claude sandbox images",
         "quit Claude first; it downloads them again the next time it needs them",
         path_glob="*/Application Support/Claude/vm_bundles"),
    Rule("safe", "Sites' offline copies", "downloaded again the next time you visit",
         path_glob="*/Service Worker/CacheStorage"),
    Rule("safe", "Sites' offline copies", "downloaded again the next time you visit",
         path_glob="*/Service Worker/ScriptCache"),
    Rule("review", "Browser offline cache", "clears offline site data; regenerates",
         name_glob="Service Worker"),
    Rule("review", "Chrome's on-device AI model",
         "Gemini Nano: Chrome downloads it again if an AI feature needs it "
         "(turn those off in chrome://settings/ai to keep it away)",
         path_glob="*/Google/Chrome*/OptGuideOnDeviceModel"),
    Rule("review", "Chrome's on-device AI model",
         "a page classifier Chrome downloads again when it needs it",
         path_glob="*/Google/Chrome*/OptGuideOnDeviceClassifierModel"),
    Rule("review", "Chrome's text-recognition model",
         "Chrome downloads it again when it needs to read text in images",
         path_glob="*/Google/Chrome*/screen_ai"),
    Rule("safe", "Spotify update download", "an update Spotify downloaded; it fetches the next one",
         path_glob="*/Application Support/Spotify/PersistentCache/Update"),
    Rule("review", "Minecraft game files",
         "the launcher downloads them again when you play; your worlds (saves/) aren't touched",
         path_glob="*/Application Support/minecraft/assets"),
    Rule("review", "Minecraft game files",
         "the launcher downloads them again when you play; your worlds (saves/) aren't touched",
         path_glob="*/Application Support/minecraft/libraries"),
    Rule("review", "Minecraft game versions",
         "the launcher downloads them again; a modded version needs its installer run again",
         path_glob="*/Application Support/minecraft/versions"),
    Rule("review", "Minecraft's Java runtime", "the launcher downloads it again",
         path_glob="*/Application Support/minecraft/runtime"),
    Rule("review", "Minecraft game files",
         "Prism Launcher downloads them again; your instances and worlds aren't touched",
         path_glob="*/Application Support/PrismLauncher/assets"),
    Rule("review", "Minecraft game files",
         "Prism Launcher downloads them again; your instances and worlds aren't touched",
         path_glob="*/Application Support/PrismLauncher/libraries"),
    Rule("review", "Minecraft game files", "Prism Launcher downloads them again",
         path_glob="*/Application Support/PrismLauncher/meta"),
    Rule("review", "App cache", "generally safe; may re-download some data",
         name_glob="Cache"),
    Rule("review", "App cache", "generally safe; may re-download some data",
         name_glob="Cache_Data"),
    Rule("review", "App cache", "generally safe; may re-download some data",
         name_glob="CachedData"),
    Rule("review", "Dynamic wallpapers", "re-downloaded if you pick them again",
         path_glob="*/Application Support/com.apple.wallpaper*"),
    Rule("review", "Docker disk image", "large VM disk; resets Docker data",
         name_glob="Docker.raw"),
    Rule("review", "Steam game data", "re-downloadable game files",
         path_glob="*/Application Support/Steam/steamapps*"),

    # ---- REVIEW: local model stores (large, but re-downloadable) ----
    # Re-downloadable isn't the same as "regenerates on its own": deleting these
    # costs gigabytes of downloads, so they're never pre-ticked. scan.py lists
    # the Hugging Face folder's children separately (and safety.py protects the
    # login token stored next to them).
    Rule("safe", "Hugging Face download cache", "chunk cache for downloads; rebuilt as needed",
         path_glob="*/.cache/huggingface/xet"),
    Rule("review", "Hugging Face models", "re-downloaded on next use; `hf cache rm` removes one",
         path_glob="*/.cache/huggingface/hub"),
    Rule("review", "Hugging Face datasets", "re-downloaded or re-processed on next use",
         path_glob="*/.cache/huggingface/datasets"),
    Rule("review", "Hugging Face data", "models and datasets; re-downloadable",
         path_glob="*/.cache/huggingface*"),
    Rule("review", "PyTorch hub cache", "re-downloads models on demand",
         path_glob="*/.cache/torch*"),
    Rule("review", "LM Studio models", "re-downloadable from LM Studio",
         path_glob="*/.lmstudio/models*"),
    Rule("review", "LM Studio models", "re-downloadable from LM Studio",
         path_glob="*/.lmstudio*"),
    Rule("review", "Ollama models", "re-pullable with `ollama pull`",
         path_glob="*/.ollama/models*"),
    Rule("review", "Keras models", "re-downloadable model cache",
         path_glob="*/.keras*"),

    # ---- broad fallbacks (kept last) ----
    Rule("safe", "App update download", "an update the app downloaded; it fetches the next one",
         path_glob="*/Library/Caches/*-updater"),
    Rule("safe", "App update download", "an update the app downloaded; it fetches the next one",
         path_glob="*/Library/Caches/*.update"),
    # ~/Library/Caches is, by Apple's rules, for what an app can rebuild. A few
    # folders there hold account or sync state, or downloads in progress:
    # those stay CHECK.
    *(Rule("review", "Account or sync cache",
           "holds account, sync or download state; the app may have to sign in or resync",
           path_glob=f"*/Library/Caches/*{word}*")
      for word in ("cloud", "Cloud", "iCloud", "bird", "akd", "appleaccount", "passd", "familycircle",
                   "keychain", "nsurlsessiond", "storekit", "appstore", "SharePoint", "OneDrive",
                   "Sync", "sync", "softwareupdate")),
    Rule("safe", "App cache", "macOS's rule for this folder: only what the app can rebuild",
         path_glob="*/Library/Caches/*"),
    Rule("review", "Log files", "old logs; app keeps writing new ones",
         path_glob="*/Library/Logs/*"),
]


def look_up(path: str) -> Hit | None:
    """Return knowledge about a path, or None if we don't recognise it."""
    base = os.path.basename(path.rstrip("/"))
    for r in RULES:
        if r.path_glob and fnmatch(path, r.path_glob):
            return Hit(r.tier, r.label, r.why)
        if r.name_glob and fnmatch(base, r.name_glob):
            return Hit(r.tier, r.label, r.why)
    made = kinds.describe(path)
    return Hit("review", *made) if made else None


# Large loose files aren't caches — they're YOUR data. We classify them by
# extension only to give a helpful label; the tier is always "review" and the
# reason makes clear the tool can't know if you still need it.
_EXT_KINDS = {
    "ML model": {".h5", ".hdf5", ".pt", ".pth", ".ckpt", ".safetensors",
                 ".pb", ".onnx", ".tflite", ".pkl", ".joblib", ".gguf", ".ggml"},
    "dataset": {".csv", ".tsv", ".parquet", ".jsonl", ".arrow",
                ".npy", ".npz", ".mat", ".feather"},
    "media file": {".mp4", ".mov", ".avi", ".mkv", ".wav", ".flac", ".psd"},
    "archive": {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".rar",
                ".7z", ".dmg", ".iso", ".pkg"},
}


def file_kind(path: str) -> Hit:
    """Label a large loose file by extension. Always 'review' — it's user data."""
    ext = os.path.splitext(path)[1].lower()
    for label, exts in _EXT_KINDS.items():
        if ext in exts:
            return Hit("review", f"Large {label}",
                       "your file — delete only if you can recreate it", "extension")
    return Hit("review", "Large file",
               "your file — delete only if you can recreate it", "extension")

