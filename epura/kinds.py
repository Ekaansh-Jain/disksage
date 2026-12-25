"""What a project looks like, and which of its folders come back by themselves.

One table for every language and tool, so finding projects, `clean`, `need` and
the window all agree. To teach epura a new kind of project, add a line to KINDS:
the test for it (tests/test_kinds.py) is made from the same table.

A folder is only ever called rebuildable when the file it rebuilds from is right
beside it. `bin` next to a .csproj is build output; `bin` anywhere else is yours.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Kind:
    name: str
    signs: tuple[str, ...]        # files that mark the project; "*.sln" matches an ending
    makes: tuple[str, ...] = ()   # folders beside them that come back
    how: str = "regenerates on next build"
    loose: bool = False           # a hint only: a folder full of projects can hold one too


KINDS = (
    Kind("Node", ("package.json",),
         ("node_modules", ".next", ".nuxt", ".svelte-kit", ".angular", ".parcel-cache",
          ".turbo", ".astro", ".docusaurus", ".expo", ".vite", ".wxt")),
    Kind("Bower", ("bower.json",), ("bower_components",), "`bower install` brings it back"),
    Kind("Deno", ("deno.json", "deno.jsonc")),
    Kind("Python", ("pyproject.toml", "requirements.txt", "setup.py", "setup.cfg", "Pipfile",
                    "manage.py")),
    Kind("tox", ("tox.ini", "pyproject.toml", "setup.cfg"), (".tox",)),
    Kind("nox", ("noxfile.py",), (".nox",)),
    Kind("Rust", ("Cargo.toml",), ("target",)),
    Kind("Go", ("go.mod",)),
    Kind("Java or Scala", ("pom.xml", "build.sbt"), ("target",)),
    Kind("Clojure", ("project.clj", "deps.edn"), ("target", ".cpcache")),
    Kind("Gradle", ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"),
         (".gradle", ".cxx", ".externalNativeBuild")),
    Kind("Swift", ("Package.swift",), (".build",)),
    Kind("Xcode", ("*.xcodeproj", "*.xcworkspace"), ("DerivedData",)),
    Kind("CocoaPods", ("Podfile",), ("Pods",), "regenerates with `pod install`"),
    Kind("Carthage", ("Cartfile",), ("Carthage",), "`carthage bootstrap` brings it back"),
    Kind("Dart or Flutter", ("pubspec.yaml",), (".dart_tool",)),
    Kind(".NET", ("*.csproj", "*.fsproj", "*.vbproj"), ("bin", "obj")),
    Kind(".NET", ("*.sln", "*.slnx")),
    Kind("Unity", ("ProjectSettings",), ("Library", "Temp", "obj"),
         "Unity makes it again when you open the project, which can take a while"),
    Kind("Unreal", ("*.uproject",), ("Intermediate", "DerivedDataCache"),
         "Unreal makes it again when you open the project, which can take a while"),
    Kind("Godot", ("project.godot",), (".godot",), "Godot makes it again when you open the project"),
    Kind("PHP", ("composer.json",), ("vendor",), "`composer install` brings it back"),
    Kind("Ruby", ("Gemfile",)),
    Kind("Jekyll", ("_config.yml",), ("_site", ".jekyll-cache")),
    Kind("Elixir", ("mix.exs",), ("_build", "deps"), "`mix deps.get` and a build bring it back"),
    Kind("Erlang", ("rebar.config",), ("_build",)),
    Kind("Haskell", ("stack.yaml", "cabal.project", "*.cabal"), (".stack-work", "dist-newstyle")),
    Kind("OCaml", ("dune-project",), ("_build",)),
    Kind("Zig", ("build.zig",), ("zig-out", "zig-cache", ".zig-cache")),
    Kind("Elm", ("elm.json",), ("elm-stuff",)),
    Kind("Gleam", ("gleam.toml",)),
    Kind("Nim", ("*.nimble",), ("nimcache",)),
    Kind("R", ("*.Rproj",)),
    Kind("C or C++", ("CMakeLists.txt", "meson.build", "configure.ac"),
         ("cmake-build-debug", "cmake-build-release")),
    Kind("Bazel", ("MODULE.bazel", "WORKSPACE.bazel")),
    Kind("PlatformIO", ("platformio.ini",), (".pio",)),
    Kind("Arduino", ("*.ino",)),
    Kind("KiCad", ("*.kicad_pro",)),
    Kind("Solidity", ("foundry.toml", "hardhat.config.js", "hardhat.config.ts")),
    Kind("Terraform", (".terraform.lock.hcl", "*.tf"), (".terraform",),
         "`terraform init` downloads it again; it also remembers the selected workspace"),
    Kind("AWS CDK", ("cdk.json",), ("cdk.out",)),
    Kind("Serverless", ("serverless.yml",), (".serverless",)),
    # Kept in version control, whatever it's written in.
    Kind("Version control", (".git", ".hg", ".svn", ".jj")),
    # Hints. Each is a project only when no other project is inside it.
    Kind("Notebooks", ("*.ipynb", "*.Rmd", "*.qmd", "environment.yml", "environment.yaml"),
         loose=True),
    Kind("Scripts", ("app.py", "main.py", "Makefile", "Dockerfile", "docker-compose.yml",
                     "compose.yaml", "Project.toml"), loose=True),
    Kind("LaTeX", ("*.tex",), loose=True),
)

# Plain code with nothing to say what it is: coursework, a folder of scripts and
# the data they read. This many files of one language make it a project.
_SOURCE = frozenset((
    ".py", ".r", ".jl", ".m", ".java", ".kt", ".scala", ".c", ".cc", ".cpp", ".cs", ".go", ".rs",
    ".swift", ".rb", ".php", ".pl", ".lua", ".hs", ".ml", ".ex", ".erl", ".clj", ".js", ".ts",
    ".jsx", ".tsx", ".vue", ".dart", ".sh", ".sql", ".sol", ".pde", ".asm", ".v", ".vhd"))
_ENOUGH_SOURCE = 3

# Unity's marker is a folder, and "ProjectSettings" alone could be anybody's.
_ALSO_NEEDS = {"ProjectSettings": "Assets"}

# What says which packages a virtualenv held, so it can be made again.
PACKAGE_LISTS = frozenset((
    "pyproject.toml", "environment.yml", "environment.yaml", "Pipfile", "Pipfile.lock",
    "setup.py", "setup.cfg", "uv.lock", "poetry.lock", "pdm.lock", "pylock.toml"))


def _split(signs) -> tuple[frozenset[str], tuple[str, ...]]:
    return (frozenset(s for s in signs if s[0] != "*"),
            tuple(s[1:] for s in signs if s[0] == "*"))


_STRONG = _split([s for k in KINDS if not k.loose for s in k.signs])
_LOOSE = _split([s for k in KINDS if k.loose for s in k.signs])
MARKERS = tuple(sorted(_STRONG[0]))

# folder name -> the kinds that make it
_MAKERS: dict[str, list[Kind]] = {}
for _kind in KINDS:
    for _made in _kind.makes:
        _MAKERS.setdefault(_made, []).append(_kind)

MADE = frozenset(_MAKERS)


def _has(names, signs: tuple[frozenset[str], tuple[str, ...]]) -> bool:
    exact, endings = signs
    return (any(_ALSO_NEEDS.get(n, n) in names for n in exact.intersection(names))
            or any(n.endswith(endings) and not n.startswith(".") for n in names))


def is_project(names) -> bool:
    """`names` is what's in a folder. True when it's certainly a project."""
    return _has(names, _STRONG)


def is_hint(names) -> bool:
    if _has(names, _LOOSE):
        return True
    count: dict[str, int] = {}
    for name in names:
        ending = os.path.splitext(name)[1].lower()
        if ending in _SOURCE and not name.startswith("."):
            count[ending] = count.get(ending, 0) + 1
    return max(count.values(), default=0) >= _ENOUGH_SOURCE


def maker(folder: str, names) -> Kind | None:
    """The kind of project that makes a folder called `folder` again, when its
    files are among `names`, the things beside it."""
    for kind in _MAKERS.get(folder, ()):
        if _has(names, _split(kind.signs)):
            return kind
    return None


def made_here(names) -> set[str]:
    return {n for n in names if n in _MAKERS and maker(n, names)}


def beside(path: str) -> list[str]:
    try:
        return os.listdir(os.path.dirname(os.path.realpath(path).rstrip(os.sep)))
    except OSError:
        return []


def is_output(path: str) -> bool:
    """True when a node_modules, venv, build, target, … folder really belongs to
    a project that can rebuild it."""
    name = os.path.basename(os.path.realpath(path).rstrip(os.sep))
    if name in (".venv", "venv") or is_env(path):
        return is_env(path)
    names = beside(path)
    if name in _MAKERS:
        return maker(name, names) is not None
    return is_project(names) or "Makefile" in names


def describe(path: str) -> tuple[str, str] | None:
    """(label, how it comes back) for a rebuildable folder, or None."""
    if is_env(path):
        return "Python virtualenv", "recreate with a fresh venv + install"
    name = os.path.basename(path.rstrip(os.sep))
    kind = maker(name, beside(path)) if name in _MAKERS else None
    return (f"{kind.name} build files", kind.how) if kind else None


# ---- virtualenvs ----

def is_env(path: str) -> bool:
    """A virtualenv or a conda environment, whatever it's called. Not conda
    itself, which has the same files as the environments it makes."""
    if os.path.exists(os.path.join(path, "pyvenv.cfg")):
        return True
    return (os.path.exists(os.path.join(path, "conda-meta", "history"))
            and not os.path.exists(os.path.join(path, "condabin")))


def can_remake(env: str) -> bool:
    """True when something beside a virtualenv, or one folder up, lists what
    was installed in it. Otherwise only the virtualenv itself knows."""
    folder = os.path.dirname(env)
    for place in (folder, os.path.dirname(folder)):
        try:
            names = os.listdir(place)
        except OSError:
            continue
        if any(n in PACKAGE_LISTS or (n.startswith("requirements") and n.endswith((".txt", ".in")))
               for n in names):
            return True
    return False


NO_LIST = "nothing here lists its packages, so note them before you remove it"


def irreplaceable(path: str) -> bool:
    """A virtualenv nothing can say how to make again: never picked for you."""
    return is_env(path) and not can_remake(path)


# ---- installed tools that look like projects ----

_TOOLKITS = (
    {"conda-meta", "condabin"},              # Miniconda, Anaconda, Miniforge
    {"platform-tools", "platforms"},         # Android SDK
    {"Cellar", "Caskroom"},                  # Homebrew
    {"bin", "Library", "Cellar"},
)
_TOOLKIT_FILES = ("bin/flutter", "bin/brew", "bin/gcloud", "tools/idf.py",
                  "emsdk.py", "bin/sdkmanager")


def is_toolkit(path: str, names) -> bool:
    """An SDK or package manager in your home folder. Several are git clones
    (Flutter, Homebrew), but they're installed tools, not your work."""
    names = set(names)
    return (any(kit <= names for kit in _TOOLKITS)
            or any(f.split("/")[0] in names and os.path.exists(os.path.join(path, f))
                   for f in _TOOLKIT_FILES))
