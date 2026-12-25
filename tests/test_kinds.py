"""A made-up Mac with every kind of project epura knows, and the folders that
only look like one. The first tests are generated from the table in kinds.py, so
a new kind of project is tested as soon as it's added."""

import json
import os
import random
import time

import pytest

from epura import classify, cli, kinds, models, need, projects, safety, scan
from epura.scan import Item

MB = 1_000_000


def make(*parts, data=b"x"):
    path = os.path.join(*map(str, parts))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """An empty home folder of its own."""
    home = str(tmp_path.resolve())
    for module in (projects, models, scan):
        monkeypatch.setattr(module, "HOME", home)
    usual = [os.path.join(home, d) for d in ("Desktop", "Documents", "Developer")]
    for module in (projects, scan):
        monkeypatch.setattr(module, "PROJECT_ROOTS", usual)
    for d in ("Desktop", "Documents", "Downloads", "Library/Application Support"):
        os.makedirs(os.path.join(home, d))
    return home


def found(home):
    return {os.path.relpath(p, home) for p in projects.find_projects()}


SIGNS = [(k, s) for k in kinds.KINDS for s in k.signs]
MAKES = [(k, m) for k in kinds.KINDS for m in k.makes]


def put_sign(folder, sign):
    if sign == "ProjectSettings":
        make(folder, "Assets/a.txt")
        return make(folder, "ProjectSettings/ProjectVersion.txt")
    return make(folder, sign.replace("*", "thing"))


@pytest.mark.parametrize("kind,sign", SIGNS, ids=[f"{k.name}-{s}" for k, s in SIGNS])
def test_every_kind_is_found_anywhere(mac, kind, sign):
    put_sign(os.path.join(mac, "Stuff I made/2024/thing one"), sign)
    assert found(mac) == {"Stuff I made/2024/thing one"}


@pytest.mark.parametrize("kind,folder", MAKES, ids=[f"{k.name}-{m}" for k, m in MAKES])
def test_what_a_project_makes_is_offered_only_beside_its_own_files(mac, kind, folder):
    mine = os.path.join(mac, "Desktop/mine")
    made = os.path.join(mine, folder)
    make(made, "big.bin", data=b"x" * 9000)
    make(mine, "notes.txt")
    assert not kinds.is_output(made) and kinds.describe(made) is None
    assert made not in projects._rebuildable_in(mine) or folder in projects.REBUILDABLE
    put_sign(mine, kind.signs[0])
    assert kinds.is_output(made)
    assert made in projects._rebuildable_in(mine)
    assert made in scan.walk_projects([os.path.join(mac, "Desktop")]).cruft
    item = Item(made, 9000)
    assert classify.annotate_known([item]) == []       # so it's never sent to an AI
    assert item.tier == "review" or folder == ".turbo"  # a plain cache


@pytest.mark.parametrize("folder", ["bin", "obj", "vendor", "deps", "Library", "Temp", "_site"])
def test_common_names_that_are_yours_are_left_alone(mac, folder):
    make(mac, "Documents/Work", folder, "report.pdf")
    make(mac, "Documents/Work/readme.txt")
    assert scan.walk_projects([os.path.join(mac, "Documents")]).cruft == []


# ---- where projects are ----

@pytest.mark.parametrize("place", [
    "PycharmProjects/a", "IdeaProjects/a", "AndroidStudioProjects/a", "StudioProjects/a",
    "eclipse-workspace/a", "Unity/a", "Local Sites/a", "Downloads/a", "Pictures/art/a",
    "University/Year 3/Semester 2/CS301/Assignments/week 4/a", "a", "go/src/github.com/me/a",
    "Projets/été/a"])
def test_projects_are_found_wherever_people_keep_them(mac, place):
    make(mac, place, "package.json", data=b"{}")
    assert found(mac) == {place}


def test_a_stray_package_file_does_not_swallow_the_desktop(mac):
    for place in ("Desktop", "Documents", "Downloads", "."):
        make(mac, place, "package.json", data=b"{}")
        make(mac, place, "node_modules/x/package.json", data=b"{}")
    make(mac, "Desktop/real/Cargo.toml")
    assert found(mac) == {"Desktop/real"}


def test_a_folder_of_repositories_with_a_stray_file_is_not_one_project(mac):
    make(mac, "work/package.json", data=b"{}")
    for name in ("one", "two"):
        make(mac, "work", name, ".git/HEAD")
    assert found(mac) == {"work/one", "work/two"}


def test_a_monorepo_stays_one_project(mac):
    make(mac, "mono/.git/HEAD")
    for name in ("one", "two", "three"):
        make(mac, "mono/packages", name, "package.json", data=b"{}")
    assert found(mac) == {"mono"}


def test_installed_tools_are_not_projects(mac):
    make(mac, "miniconda3/conda-meta/history")
    make(mac, "miniconda3/condabin/conda")
    make(mac, "miniconda3/pkgs/lib/setup.py")
    make(mac, "flutter/.git/HEAD")
    make(mac, "flutter/bin/flutter")
    make(mac, "Android/sdk/platform-tools/adb")
    make(mac, "Android/sdk/platforms/x/build.gradle")
    make(mac, "homebrew/.git/HEAD")
    make(mac, "homebrew/bin/brew")
    make(mac, "go/pkg/mod/example.com/lib/go.mod")
    make(mac, ".oh-my-zsh/.git/HEAD")
    make(mac, "Library/Application Support/App/package.json")
    make(mac, "Applications/Thing.app/Contents/package.json")
    looked = projects.survey()
    assert looked.projects == [] and looked.envs == []


def test_folders_of_photos_and_documents_are_not_projects(mac):
    for path in ("Pictures/2024/a.jpg", "Documents/Taxes/target/2024.pdf",
                 "Documents/build/plan.docx", "Movies/film.mov", "Desktop/notes.txt"):
        make(mac, path)
    assert found(mac) == set()


def test_links_and_loops_are_harmless(mac):
    make(mac, "Developer/app/package.json", data=b"{}")
    os.symlink(os.path.join(mac, "Developer"), os.path.join(mac, "code"))
    os.symlink(mac, os.path.join(mac, "Desktop/home"))
    assert found(mac) == {"Developer/app"}


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read everything")
def test_places_macos_keeps_closed_are_reported(mac):
    closed = os.path.join(mac, "Documents")
    os.chmod(closed, 0)
    try:
        assert projects.survey().closed == [closed]
    finally:
        os.chmod(closed, 0o755)


# ---- virtualenvs ----

def test_every_kind_of_virtualenv_is_found(mac):
    for env in (".virtualenvs/web", ".conda/envs/ml", "miniconda3/envs/torch", ".venv-tool",
                "Library/Caches/pypoetry/virtualenvs/api-x-py3.12",
                ".local/share/virtualenvs/site-abc", "Desktop/shared-env"):
        sign = "conda-meta/history" if "conda" in env else "pyvenv.cfg"
        make(mac, env, sign)
    make(mac, "miniconda3/conda-meta/history")
    make(mac, "miniconda3/condabin/conda")
    envs = {os.path.relpath(e, mac) for e in projects.survey().envs}
    assert envs == {".virtualenvs/web", ".conda/envs/ml", "miniconda3/envs/torch", ".venv-tool",
                    "Library/Caches/pypoetry/virtualenvs/api-x-py3.12",
                    ".local/share/virtualenvs/site-abc", "Desktop/shared-env"}


def test_a_virtualenv_nothing_can_remake_is_never_picked_for_you(mac):
    env = os.path.dirname(make(mac, "Desktop/ml/.venv/pyvenv.cfg"))
    item = Item(env, 9 * MB, tier="review", label="Python virtualenv", why="", source="knowledge")
    item.touched = time.time() - 300 * 86400
    assert not cli._default_checked(item) and not cli._rebuildable_project_folder(item)
    assert need.step_of(item, set(), cli.REBUILDABLE, cli._is_stale) is None
    make(mac, "Desktop/ml/requirements.txt")
    assert cli._default_checked(item)
    assert need.step_of(item, set(), cli.REBUILDABLE, cli._is_stale) == "stale"


def test_files_inside_an_odd_virtualenv_are_not_your_big_files(mac):
    make(mac, "Desktop/ml/oddenv/pyvenv.cfg")
    make(mac, "Desktop/ml/oddenv/lib/torch.so", data=b"x" * 9000)
    walk = scan.walk_projects([os.path.join(mac, "Desktop")], file_min=1000)
    assert walk.files == [] and walk.cruft == [os.path.join(mac, "Desktop/ml/oddenv")]


# ---- AI models ----

def test_models_are_listed_under_whoever_keeps_them(mac):
    big = b"x" * 9000
    make(mac, "Library/Application Support/Studio/replay/model/a.safetensors", data=big)
    make(mac, "Library/Application Support/Studio/replay/body/b.onnx", data=big)
    make(mac, ".talker/models/ggml-large.bin", data=big)
    make(mac, ".cache/whisper/large.pt", data=big)
    make(mac, "Desktop/bot/package.json", data=b"{}")
    make(mac, "Desktop/bot/out/model.safetensors", data=big)
    make(mac, "Desktop/data/readings.bin", data=big)                    # not a model
    make(mac, "Desktop/bot/env/pyvenv.cfg")
    make(mac, "Desktop/bot/env/lib/tiny.onnx", data=big)                # a package's own
    make(mac, ".ollama/models/blobs/x.gguf", data=big)                  # has its own list
    got = {k.name: k for k in models.keepers(1000, projects.find_projects())}
    assert set(got) == {"Studio", "talker", "whisper", "bot"}
    assert got["Studio"].files == 2 and got["Studio"].path.endswith("Studio/replay")
    assert got["Studio"].is_app and not got["bot"].is_app


def test_a_project_knows_where_its_app_keeps_data(mac):
    app = os.path.join(mac, "Downloads/app-source")
    make(app, "package.json", data=json.dumps(
        {"name": "studio-core", "devDependencies": {"electron": "1"}}).encode())
    make(app, "electron-builder.yml", data=b"appId: x\nproductName: STUDIO # the name\n")
    assert projects.app_data(app) == ""
    make(mac, "Library/Application Support/STUDIO/model.bin")
    assert projects.app_data(app).endswith("Application Support/STUDIO")
    # A website that happens to share an app's name has nothing to do with it.
    site = os.path.join(mac, "Desktop/site")
    make(site, "package.json", data=b'{"name": "STUDIO"}')
    assert projects.app_data(site) == ""


def test_the_safety_check_still_has_the_last_word():
    home = os.path.expanduser("~")
    for name in ("Library", "Documents", ".ssh"):
        path = os.path.join(home, name)
        os.makedirs(path, exist_ok=True)
        assert not safety.is_safe_to_trash(path)[0]


# ---- places that are skipped unless you ask ----

@pytest.fixture
def full_mac(mac, monkeypatch):
    drives = os.path.join(os.path.dirname(mac), os.path.basename(mac) + "-drives")
    monkeypatch.setattr(projects, "VOLUMES", drives)
    make(mac, "Desktop/mine/package.json", data=b"{}")
    make(mac, ".oh-my-zsh/.git/HEAD")
    make(mac, ".tool/lib/dep/package.json", data=b"{}")        # a tool's part, not a project
    make(mac, ".cache/pre-commit/repo1/.git/HEAD")
    make(mac, "Library/Application Support/App/work/.git/HEAD")
    make(mac, "Library/Application Support/App/work/node_modules/a.js")
    make(mac, "Library/Application Support/App/work/package.json", data=b"{}")
    make(mac, "Library/Application Support/App/venv/pyvenv.cfg")
    make(drives, "Backup disk/site/package.json", data=b"{}")
    make(drives, "Backup disk/site/node_modules/a.js")
    os.symlink("/", os.path.join(drives, "Macintosh HD"))
    return mac, drives


@pytest.mark.parametrize("places,extra", [
    ((), set()),
    (("hidden",), {".oh-my-zsh"}),
    (("apps",), {"Library/Application Support/App/work"}),
    (("drives",), {"Backup disk/site"}),
    (projects.PLACES, {".oh-my-zsh", "Library/Application Support/App/work", "Backup disk/site"}),
])
def test_each_switch_adds_only_its_own_place(full_mac, places, extra):
    mac, drives = full_mac
    got = {os.path.relpath(p, drives if p.startswith(drives) else mac)
           for p in projects.find_projects(places=places)}
    assert got == {"Desktop/mine"} | extra


def test_nothing_in_those_places_can_be_removed(full_mac, monkeypatch):
    from epura import workspace
    mac, _ = full_mac
    monkeypatch.setattr(projects, "ARCHIVE_DAYS", -1)
    monkeypatch.setattr(projects, "git_state",
                        lambda path, **k: projects.GitState(remote="r", head="h"))
    rows = workspace.dispatch({"mode": "manage", "places": list(projects.PLACES)})["rows"]
    outside = [r for r in rows if r["path"] and not r["path"].startswith(mac + "/Desktop")]
    assert len([r for r in outside if r["group"] == "Project"]) == 3
    assert any(r["path"].endswith("App/venv") for r in outside)
    assert all(not r["action"] and r["blocked"] for r in outside)
    found = projects.measure(projects.find_projects(places=projects.PLACES))
    assert [p.name for p in found if p.archivable] == ["mine"]
    assert all(not p.rebuildable for p in found if p.name != "mine")


def test_clean_up_never_looks_in_those_places(full_mac):
    mac, drives = full_mac
    assert all(p.startswith(os.path.join(mac, "Desktop")) for p in projects.elsewhere())


# ---- plain code ----

def test_a_folder_of_plain_code_is_a_project(mac):
    for name in ("load.py", "train.py", "plot.py", "data/big.csv"):
        make(mac, "Desktop/thesis work", name)
    for name in ("a.c", "b.py", "photo.jpg"):                 # too little of any one language
        make(mac, "Desktop/bits", name)
    for name in ("a.js", "b.js", "c.js"):                     # a web page saved by a browser
        make(mac, "Documents/Recipe_files", name)
    make(mac, "Documents/paper/main.tex")
    assert found(mac) == {"Desktop/thesis work", "Documents/paper"}


# ---- Macs nobody planned for ----

WORDS = ["été 2024", "Uni", "work", "Client – Müller", "日本語", "old stuff (2)", "my.app.v2", "x",
         "Semester 3", "IGNORE", "test", "New Folder", "src", "a & b", "archive", "Проекты", "lib"]
TOPS = ["", "Desktop", "Documents", "Downloads", "Developer", "Pictures", "Movies", "My Things"]
DECOYS = ["bin/tool.txt", "target/2024.pdf", "vendor/invoice.pdf", "Library/book.epub", "deps/x.txt",
          "obj/shape.txt", "notes.txt", "photo.jpg", "_build/plan.docx", "Temp/a.txt", "data.csv"]


@pytest.mark.parametrize("seed", range(60))
def test_random_macs(mac, seed):
    """Projects of random kinds in random places among things that aren't: every
    one is found, nothing else is, and only what a project makes is offered."""
    pick = random.Random(seed)
    strong = [k for k in kinds.KINDS if not k.loose]
    mine, made = set(), set()

    def place():
        parts = [pick.choice(TOPS)] + [f"{pick.choice(WORDS)}{pick.choice(['', ' 2', '-x'])}"
                                       for _ in range(pick.randint(1, 6))]
        return os.path.join(*[p for p in parts if p])

    def clashes(path, others):
        return any((a + "/").startswith(b + "/") for o in others for a, b in ((path, o), (o, path)))

    for _ in range(pick.randint(3, 12)):
        path, kind = place(), pick.choice(strong)
        if clashes(path, mine):
            continue
        mine.add(path)
        sign = pick.choice(kind.signs)
        put_sign(os.path.join(mac, path), sign)
        # The same names in a project that doesn't make them are the owner's own.
        for folder in pick.sample(["bin", "obj", "vendor", "deps", "Temp", "target", "_build"], 3):
            if not any(folder in k.makes and sign in k.signs for k in kinds.KINDS):
                make(mac, path, folder, "mine.pdf", data=b"x" * 9000)
        for folder in pick.sample(kind.makes, k=min(len(kind.makes), pick.randint(0, 2))):
            make(mac, path, folder, "out.o", data=b"x" * 9000)
            made.add(os.path.join(mac, path, folder))
    decoys = set()
    for _ in range(15):
        path = place()
        if not clashes(path, mine | decoys):
            decoys.add(path)
            make(mac, path, pick.choice(DECOYS), data=b"x" * 9000)
    make(mac, "Library/Application Support/Any/package.json", data=b"{}")
    make(mac, ".tool/repo/.git/HEAD")

    assert found(mac) == mine
    offered = {path for p in projects.measure(projects.find_projects(), with_git=False)
               for path, _ in p.rebuildable}
    # A folder made by one kind may hold what looks like another's output.
    assert made <= offered and all(any(o == m or o.startswith(m + "/") for m in made)
                                   for o in offered)
    everywhere = [mac, *(os.path.join(mac, t) for t in TOPS if t)]
    cleaned = {c for top in everywhere if os.path.isdir(top)
               for c in scan.walk_projects([top]).cruft}
    # Clean Up also lists a bare "target", but says it may not be build output.
    assert all(any(c == m or c.startswith(m + "/") for m in made)
               or os.path.basename(c) == "target" for c in cleaned)
