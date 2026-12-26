"""Where sorted downloads go: your own rules first, then one folder per kind.

Kept in ~/.config/epura/downloads.json. A rule is one sentence, "files that
came from figma.com go to Design", and the first one that fits a file wins.
A kind can also be turned off, so its files stay loose in Downloads.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field

from .config import CONFIG_DIR
from .scan import is_package

HOME = os.path.expanduser("~")
RULES = os.path.join(CONFIG_DIR, "downloads.json")
BY = ("site", "name", "kind", "size")
MB = 1_000_000


class Refused(ValueError):
    """A rule that can't be saved, with the reason in plain words."""


@dataclass
class Rule:
    by: str                 # site | name | kind | size (bigger than, in MB)
    value: str
    folder: str             # a name inside Downloads, or a full path
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def fits(self, f) -> bool:
        want = plain(self.value)
        if self.by == "site":
            return any(h == want or h.endswith("." + want) for h in f.hosts)
        if self.by == "name":
            return want in plain(f.name)
        if self.by == "kind":
            return f.kind == self.value
        return f.size > float(self.value) * MB


@dataclass
class Book:
    rules: list[Rule] = field(default_factory=list)
    off: list[str] = field(default_factory=list)        # kinds that stay loose
    no_thanks: list[str] = field(default_factory=list)  # suggested sites you turned down

    def folder_for(self, f, folders: dict[str, str]) -> str:
        """The folder a file belongs in, or '' to leave it where it is."""
        for rule in self.rules:
            if rule.fits(f):
                return rule.folder
        return "" if f.kind in self.off else folders.get(f.kind, "")


def plain(text: str) -> str:
    """For comparing: "Résumé" typed and "Résumé" on disk can differ in bytes."""
    return unicodedata.normalize("NFC", text).casefold()


def load(path: str | None = None) -> Book:
    """The saved rules. A line that makes no sense is left out, never guessed at."""
    try:
        with open(path or RULES, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return Book()
    if not isinstance(data, dict):
        return Book()

    def texts(key):
        value = data.get(key)
        return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []
    book = Book(off=texts("off"), no_thanks=texts("no_thanks"))
    for raw in data.get("rules") if isinstance(data.get("rules"), list) else []:
        try:
            book.rules.append(checked(raw["by"], raw["value"], raw["folder"], str(raw["id"])))
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
    return book


def save(book: Book, path: str | None = None) -> None:
    path = path or RULES
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                json.load(fh)
        except ValueError:                 # edited by hand and broken: keep that version
            os.replace(path, path + ".unreadable")
        except OSError:
            pass
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(asdict(book), fh, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def checked(by: str, value: str, folder: str, id: str = "") -> Rule:
    """A rule made of what was typed, or Refused with the reason."""
    from .downloads import SORT_FOLDERS
    value = str(value).strip()
    if by not in BY:
        raise Refused("Choose what the rule looks at.")
    if not value:
        raise Refused("Say what to look for.")
    if by == "site":
        value = re.sub(r"^[a-z]+://", "", value.casefold()).split("/")[0].split(":")[0]
        value = value.removeprefix("www.").strip(".")
        if not re.fullmatch(r"[^\s.]+(\.[^\s.]+)+", value):
            raise Refused("Enter a site like figma.com.")
    elif by == "kind" and value not in SORT_FOLDERS:
        raise Refused("Choose a kind of file.")
    elif by == "size":
        try:
            number = float(value)
        except ValueError:
            number = 0
        if not 0 < number < 1e9:
            raise Refused("Enter a size in MB.")
        value = f"{number:g}"
    return Rule(by, value, folder_name(folder), **({"id": id} if id else {}))


def folder_name(text: str) -> str:
    """A folder inside Downloads ("Work/Invoices"), or a full path in your
    home folder. Anything that could lead somewhere else is refused."""
    text = unicodedata.normalize("NFC", str(text)).strip()
    if text.startswith("~"):
        if not text.startswith("~/"):
            raise Refused("Choose a folder in your home folder.")
        text = HOME + text[1:]
    whole = text.startswith("/")
    parts = [p.strip() for p in text.strip("/").split("/")]
    if not text.strip("/") or not all(parts):
        raise Refused("Name a folder.")
    for part in parts:
        if part in (".", "..") or ":" in part or any(ord(c) < 32 for c in part):
            raise Refused("That isn’t a folder name macOS can use.")
        if len(part.encode()) > 200:
            raise Refused("That name is too long.")
        if not whole and part.startswith("."):
            raise Refused("A name that starts with a dot would be hidden.")
        if is_package(part):
            raise Refused("macOS would show a folder with that ending as one file.")
    if not whole:
        return "/".join(parts)
    path = os.path.normpath(text)
    from . import safety
    real = os.path.realpath(path)
    home = os.path.realpath(HOME)
    if not real.startswith(home + os.sep):
        raise Refused("Choose a folder in your home folder.")
    if real.startswith(os.path.join(home, "Library") + os.sep) or real.split(home + os.sep)[1][0] == ".":
        raise Refused("Choose a folder that’s yours, not one apps use.")
    if safety.inside_package(real):
        raise Refused("Choose an ordinary folder.")
    return path


def target(folder: str, root: str) -> str:
    """The full path of a rule's folder. An existing folder keeps its own
    spelling: "pdfs" and "PDFs" are one folder on most Macs."""
    if folder.startswith("/"):
        return folder
    path = root
    for part in folder.split("/"):
        try:
            names = os.listdir(path)
        except OSError:
            names = []
        same = [n for n in names if plain(n) == plain(part)]
        path = os.path.join(path, part if part in same or not same else same[0])
    return path
