"""Finding projects that have no package file, sit in Downloads, or are deep."""

import os

import pytest

from epura import commands, kinds, projects

HOME = os.path.expanduser("~")
P = ""


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "P", str(tmp_path.resolve() / "Projects"))
    monkeypatch.setattr(projects, "HOME", str(tmp_path.resolve()))


def make(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def found():
    return {os.path.relpath(p, P) for p in projects.find_projects([P])}


def test_downloads_is_searched_but_is_not_a_project_itself(monkeypatch):
    monkeypatch.setattr(projects, "HOME", HOME)
    make(os.path.join(HOME, "Downloads/loose.ipynb"))
    make(os.path.join(HOME, "Downloads/app-source/package.json"), b"{}")
    all_found = projects.find_projects()
    assert os.path.join(HOME, "Downloads/app-source") in all_found
    assert os.path.join(HOME, "Downloads") not in all_found


def test_notebooks_and_virtualenvs_make_a_project():
    make(os.path.join(P, "study/analysis.ipynb"))
    make(os.path.join(P, "ml/oddenv/pyvenv.cfg"))
    make(os.path.join(P, "ml/data.csv"))
    make(os.path.join(P, "letters/hello.txt"))
    assert found() == {"study", "ml"}


def test_a_folder_of_projects_is_not_one_project():
    make(os.path.join(P, "all/stray.ipynb"))
    make(os.path.join(P, "all/one/package.json"), b"{}")
    make(os.path.join(P, "all/two/notes.ipynb"))
    assert found() == {"all/one", "all/two"}


def test_a_virtualenv_shared_by_several_projects_is_still_listed():
    make(os.path.join(P, "group/shared-env/pyvenv.cfg"))
    make(os.path.join(P, "group/one/package.json"), b"{}")
    make(os.path.join(P, "group/two/package.json"), b"{}")
    looked = projects.survey([P])
    paths, envs = looked.projects, looked.envs
    assert {os.path.relpath(p, P) for p in paths} == {"group/one", "group/two"}
    assert [os.path.relpath(e, P) for e in envs] == ["group/shared-env"]


def test_a_repo_cloned_beside_its_virtualenv_belongs_to_the_folder():
    make(os.path.join(P, "trial/trial-env/pyvenv.cfg"))
    make(os.path.join(P, "trial/run.ipynb"))
    make(os.path.join(P, "trial/Library/pyproject.toml"))
    looked = projects.survey([P])
    paths, envs = looked.projects, looked.envs
    assert [os.path.relpath(p, P) for p in paths] == ["trial"]
    assert envs == []


def test_deep_projects_are_found():
    make(os.path.join(P, "a/b/c/d/e/package.json"), b"{}")
    assert found() == {"a/b/c/d/e"}


def test_a_virtualenv_without_a_package_list_says_so():
    for name in ("listed", "unlisted"):
        make(os.path.join(P, "x", name, "env/pyvenv.cfg"))
        make(os.path.join(P, "x", name, "env/lib/a.so"), b"x" * 9000)
    make(os.path.join(P, "x/listed/requirements.txt"))
    why = {}
    for project in projects.measure(projects.find_projects([P]), with_git=False):
        for item in commands._project_items(project):
            why[project.name] = item.why
    assert why["unlisted"] == kinds.NO_LIST
    assert why["listed"] != kinds.NO_LIST


def test_two_copies_of_an_app_both_say_where_its_data_is(monkeypatch):
    from epura import workspace
    data = os.path.join(projects.HOME, "Library/Application Support/CopyApp")
    make(os.path.join(data, "model.bin"))
    package = b'{"name": "CopyApp", "devDependencies": {"electron": "1"}}'
    for name in ("app", "app-backup"):
        make(os.path.join(P, name, "package.json"), package)
    monkeypatch.setattr(projects, "survey", lambda *a: projects.Survey(
        [os.path.join(P, "app"), os.path.join(P, "app-backup")]))
    rows = workspace.dispatch({"mode": "manage"})["rows"]
    assert {r["parent"] for r in rows if r["group"] == "App data"} == {
        os.path.join(P, "app"), os.path.join(P, "app-backup")}
