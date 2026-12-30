"""Keep what agents delete. These run the real script on throwaway files, the
way Claude Code and Codex do: the hook, then the command, then the hook."""

import json
import os
import stat
import subprocess
import sys
import time

import pytest

from epura import keep, workspace

HOME = os.path.expanduser("~")
mac = pytest.mark.skipif(sys.platform != "darwin", reason="needs APFS clones")
pytestmark = mac


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path_factory):
    path = os.path.join(HOME, "keep-" + os.path.basename(tmp_path_factory.mktemp("k", numbered=True)))
    os.makedirs(path + "/work")
    monkeypatch.setattr(keep, "SHELF", path + "/kept")
    monkeypatch.setattr(keep, "SCRIPT", path + "/keep.sh")
    monkeypatch.setattr(keep, "STATE_DIR", path)
    monkeypatch.setattr(keep, "_tools", lambda: {
        "claude": (path, path + "/settings.json", ("PostToolUse", "PostToolUseFailure")),
        "codex": (path, path + "/hooks.json", ("PostToolUse",))})
    yield path
    for folder, dirs, _ in os.walk(path):
        for d in dirs:
            if not os.path.islink(os.path.join(folder, d)):
                os.chmod(os.path.join(folder, d), 0o700)


def make(path, text="some text\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


def agent(command, folder, run=True, call="c1", **more):
    """One command, as an agent runs it."""
    event = dict(session_id="s", cwd=folder, tool_name="Bash", tool_use_id=call,
                 tool_input=dict(command=command, **more))
    keep.before(event, "claude")
    if run:
        subprocess.run(["/bin/bash", "-c", command], cwd=folder, capture_output=True)
        keep.after(event)
    return keep.tidy()


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", folder, *args],
                   check=True, capture_output=True)


@pytest.fixture
def repo(home):
    path = os.path.realpath(home) + "/work/shop"
    make(path + "/a.txt", "one\n")
    make(path + "/b.txt", "one\n")
    git(path, "init", "-q")
    git(path, "add", ".")
    git(path, "commit", "-qm", "first")
    return path


@pytest.mark.parametrize("command", [
    "rm notes.txt", "rm -f ./notes.txt", "/bin/rm -rf notes.txt", "\\rm notes.txt", "rm -- notes.txt",
    "cd / && cd {w} && rm notes.txt", "X=notes; rm \"$X.txt\"", "rm {w}/notes.txt 2>/dev/null; true",
    "rm no*.txt", "bash -c 'rm notes.txt'", "echo hi; (rm notes.txt)", "unlink notes.txt",
    "find . -name 'notes*' -delete", "find . -name 'notes*' -exec rm {{}} \\;", "true &&\\\n rm notes.txt",
    "if true; then rm notes.txt; fi", "rm 'notes.txt'\necho done", "command rm notes.txt",
    "cd ~ && rm {w}/notes.txt", "false || rm notes.txt", "rm missing.txt notes.txt"])
def test_what_was_deleted_comes_back(home, command):
    work = home + "/work"
    path = make(work + "/notes.txt", "mine")
    kept = agent(command.format(w=work), work)
    assert not os.path.exists(path), "the command itself must have worked"
    assert [(k.path, k.kind, k.tool, k.session) for k in kept] == [(path, "deleted", "claude", "s")]
    keep.put_back(kept[0])
    with open(path) as f:
        assert f.read() == "mine"
    assert keep.shelf() == [] and os.listdir(keep.SHELF) == []


def test_whole_folders(home):
    work = home + "/work"
    make(work + "/photos/deep/er/a.jpg", "x" * 5000)
    make(work + "/photos/run.sh")
    os.chmod(work + "/photos/run.sh", 0o755)
    os.symlink("run.sh", work + "/photos/link")
    os.chmod(work + "/photos/deep", 0o500)              # read-only, as Go's folders are
    kept = agent("chmod -R u+w photos; rm -rf photos", work)
    assert not os.path.exists(work + "/photos") and kept[0].count == 3 and kept[0].size >= 5000
    keep.put_back(kept[0])
    assert os.readlink(work + "/photos/link") == "run.sh"
    assert os.stat(work + "/photos/run.sh").st_mode & 0o777 == 0o755


@pytest.mark.parametrize("command", [
    "ls", "echo 'rm notes.txt'", "rm $(cat list)",
    "rm \"$UNKNOWN/notes.txt\"", "rm 'unclosed", "rm", "rm -rf", "cat <<EOF\nrm notes.txt\nEOF",
    "git status", "rm /nowhere/x", "grep -r 'rm notes.txt' .", "cd $SOMEWHERE && rm notes.txt"])
def test_what_stays_is_not_kept(home, command):
    work = home + "/work"
    make(work + "/notes.txt")
    assert agent(command, work) == [] and keep.shelf() == []
    assert os.path.exists(work + "/notes.txt")


def test_things_that_come_back_by_themselves(home):
    work = home + "/work"
    for name in ("node_modules/x/i.js", "app/dist/o.js", "__pycache__/a.pyc", ".git/index.lock",
                 "x.pyc", "empty.txt"):
        make(f"{work}/{name}", "" if name == "empty.txt" else "text")
    os.makedirs(work + "/bare")
    os.symlink(work, work + "/link")
    assert agent("rm -rf node_modules app/dist __pycache__ .git/index.lock x.pyc empty.txt bare link",
                 work) == []
    # Never your whole home folder, nor anything outside it.
    for path in (HOME, "/", "/etc/hosts", os.path.dirname(HOME)):
        assert not keep.worth(path)


def test_deleting_that_was_refused_or_failed(home):
    work = home + "/work"
    path = make(work + "/notes.txt")
    assert agent("rm notes.txt", work, run=False) == []         # waiting for your OK: not shown
    assert len(keep.shelf()) == 1
    assert keep.tidy(time.time() + 700) == [] and keep.shelf() == []     # it never happened
    os.makedirs(work + "/stuck")
    os.rename(path, work + "/stuck/notes.txt")
    os.chmod(work + "/stuck", 0o500)
    assert agent("rm stuck/notes.txt", work) == [] and keep.shelf() == []


def test_in_the_background(home):
    work = home + "/work"
    make(work + "/notes.txt")
    event = dict(cwd=work, tool_use_id="b", tool_input=dict(command="sleep 1; rm notes.txt",
                                                            run_in_background=True))
    keep.before(event, "claude")
    keep.after(event)                       # reported as over right away, and still there
    assert keep.tidy() == [] and len(keep.shelf()) == 1
    os.remove(work + "/notes.txt")
    assert len(keep.tidy()) == 1


def test_deleted_and_written_anew(home):
    work = home + "/work"
    path = make(work + "/notes.txt", "old")
    kept = agent("rm notes.txt && echo new > notes.txt", work)
    assert len(kept) == 1
    with pytest.raises(ValueError, match="Something else is there now"):
        keep.put_back(kept[0])
    with open(path) as f:
        assert f.read() == "new\n"
    row = workspace.dispatch(dict(mode="agents"))["rows"][0]
    assert row["blocked"] and not row["action"]


def test_the_window_puts_it_back(home, monkeypatch):
    monkeypatch.setattr(workspace.agents, "sessions", lambda: [])
    work = home + "/work"
    path = make(work + "/notes.txt", "mine")
    agent("rm notes.txt", work)
    row = workspace.dispatch(dict(mode="agents"))["rows"][0]
    assert (row["name"], row["action"], row["parent"]) == ("notes.txt", "Put back", "s")
    done = workspace.dispatch(dict(mode="agents", ids=[row["id"]], paths=[path], confirm="yes"))
    assert done["done"] == [row["id"]] and os.path.exists(path) and not done["problems"]


# ---- work that Git would throw away ----

@pytest.mark.parametrize("command", [
    "git reset --hard", "git checkout -- .", "git checkout .", "git restore .", "git checkout -f",
    "cd / && git -C {r} reset --hard HEAD", "git restore --staged --worktree a.txt"])
def test_changes_git_threw_away(repo, command):
    make(repo + "/a.txt", "hours of work\n")
    kept = agent(command.format(r=repo), repo)
    with open(repo + "/a.txt") as f:
        assert f.read() == "one\n"
    assert [(k.kind, k.path, k.names) for k in kept] == [("changes", repo, ["a.txt"])]
    assert keep.put_back(kept[0]) == ""
    with open(repo + "/a.txt") as f:
        assert f.read() == "hours of work\n"
    assert keep.shelf() == []


def test_newer_changes_are_never_overwritten(repo):
    make(repo + "/a.txt", "before\n")
    make(repo + "/b.txt", "before\n")
    kept = agent("git reset --hard", repo)[0]
    make(repo + "/a.txt", "after\n")
    assert "a.txt changed again" in keep.put_back(kept)     # b could go back, a had to stay
    kept = keep.shelf()[0]
    assert kept.names == ["a.txt"] and "a.txt changed again since" in keep.put_back(kept)
    with open(repo + "/a.txt") as f, open(repo + "/b.txt") as g:
        assert (f.read(), g.read()) == ("after\n", "before\n")


@pytest.mark.parametrize("command", ["git checkout -b new", "git restore --staged a.txt", "git stash list",
                                     "git reset", "git clean -n", "git checkout --help"])
def test_git_that_throws_nothing_away(repo, command):
    make(repo + "/a.txt", "work\n")
    make(repo + "/new.txt")
    assert agent(command, repo) == [] and keep.shelf() == []


def test_git_clean(repo):
    make(repo + "/draft/one.txt")
    make(repo + "/ünï codé.txt")
    kept = agent("git clean -fdq", repo)
    assert sorted(k.path for k in kept) == [repo + "/draft", repo + "/ünï codé.txt"]


# ---- limits ----

def test_a_week_and_ten_gigabytes(home, monkeypatch):
    work = home + "/work"
    for i in range(3):
        make(f"{work}/{i}.txt", "x" * 9000)
        agent(f"rm {i}.txt", work, call=str(i))
        time.sleep(0.01)
    monkeypatch.setattr(keep, "MOST", 25_000)
    assert [os.path.basename(k.path) for k in keep.tidy()] == ["2.txt", "1.txt"]     # the oldest went
    assert keep.tidy(time.time() + keep.DAYS * 86400 + 1) == [] and os.listdir(keep.SHELF) == []


def test_too_much_to_copy(home, monkeypatch):
    work = home + "/work"
    make(work + "/big/a")
    make(work + "/big/b")
    monkeypatch.setattr(keep, "MOST_FILES", 1)
    make(work + "/big/c")
    assert keep.keep(work + "/big") is None
    monkeypatch.undo()
    monkeypatch.setattr(keep, "SHELF", home + "/kept")
    monkeypatch.setattr(keep.shutil, "disk_usage", lambda p: type("U", (), dict(free=0)))
    assert keep.keep(work + "/big") is None                     # a full disk


def test_a_shelf_somebody_broke(home):
    agent("rm x", home + "/work")
    for name, text in (("aaaaaaaa", "{"), ("bbbbbbbb", '{"id":"../../work"}'), ("cccccccc", None)):
        os.makedirs(f"{keep.SHELF}/{name}")
        if text:
            make(f"{keep.SHELF}/{name}/about.json", text)
    assert keep.tidy() == []
    keep.drop(keep.Kept("../work", "deleted", "", 0))
    assert os.path.isdir(home + "/work")


# ---- the hook itself ----

def hook(home, when, event, tool="claude"):
    command = keep._command(when, tool)
    began = time.monotonic()
    done = subprocess.run(["/bin/sh", "-c", command], capture_output=True, text=True, timeout=30,
                          input=event if isinstance(event, str) else json.dumps(event),
                          env={**os.environ, "HOME": HOME})
    return done, time.monotonic() - began


def test_the_script_as_agents_start_it(home, monkeypatch):
    # The real program, with this test's shelf.
    program = keep._program()
    monkeypatch.setattr(keep, "_program", lambda: program.replace(
        "from epura.keep import main;", f"from epura import keep;keep.SHELF={keep.SHELF!r};main=keep.main;"
        .replace("'", '"')))
    keep.change(True)
    work = home + "/work"
    path = make(work + "/it's \"mine\".txt", "text")
    event = dict(cwd=work, tool_name="Bash", tool_use_id="z", permission_mode="default",
                 tool_input=dict(command='rm "it\'s \\"mine\\".txt"', description="café"))
    done, _ = hook(home, "before", event)
    # Silence means: no opinion. Anything else could approve or stop a command.
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    os.remove(path)
    hook(home, "after", event)
    assert [k.path for k in keep.shelf()] == [path] and keep.shelf()[0].settled
    for text in ("", "{", "[]", "rm ", '{"tool_input":{"command":"rm x"},"cwd":5}', '{"tool_input":"rm "}'):
        done, _ = hook(home, "before", text)
        assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    quick = min(hook(home, "before", dict(event, tool_input=dict(command="ls -la")))[1] for _ in range(5))
    assert quick < 0.1
    os.remove(keep.SCRIPT)                          # Epura was thrown away
    done, _ = hook(home, "before", event)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_a_broken_epura_never_stops_an_agent(home, monkeypatch):
    monkeypatch.setattr(keep, "_program", lambda: "/nowhere/python")
    keep.change(True)
    done, _ = hook(home, "before", dict(tool_input=dict(command="rm x")))
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


# ---- your settings ----

def test_on_and_off_leaves_your_settings_as_they_were(home):
    mine = dict(theme="dark", hooks=dict(
        PreToolUse=[dict(matcher="Bash", hooks=[dict(type="command", command="mine.sh")])],
        Stop=[dict(hooks=[dict(type="command", command="say done")])]), permissions=dict(allow=["é"]))
    path = home + "/settings.json"
    with open(path, "w") as f:
        json.dump(mine, f)
    os.chmod(path, 0o600)
    keep.change(True)
    keep.change(True)                               # twice is once
    with open(path) as f:
        on = json.load(f)
    assert on["hooks"]["PreToolUse"][0] == mine["hooks"]["PreToolUse"][0]
    assert len(on["hooks"]["PreToolUse"]) == 2 and len(on["hooks"]["PostToolUseFailure"]) == 1
    assert on["hooks"]["Stop"] == mine["hooks"]["Stop"] and list(on) == list(mine)
    assert keep.status()["on"] and stat.S_IMODE(os.stat(path).st_mode) == 0o600
    with open(home + "/hooks.json") as f:
        assert set(json.load(f)["hooks"]) == {"PreToolUse", "PostToolUse"}
    keep.change(False)
    with open(path) as f:
        assert json.load(f) == mine
    assert not keep.status()["on"]
    assert not [n for n in os.listdir(home) if n.startswith(".epura-")]


def test_settings_that_are_a_link_stay_one(home):
    real = make(home + "/dotfiles/claude.json", '{"theme": "light"}')
    os.symlink(real, home + "/settings.json")
    keep.change(True)
    assert os.path.islink(home + "/settings.json") and "keep.sh" in open(real).read()


@pytest.mark.parametrize("text", ["{ // a comment\n}", "[]", '{"hooks": []}', '{"a": 1,}'])
def test_settings_epura_cant_read_are_never_rewritten(home, text):
    make(home + "/settings.json", text)
    make(home + "/hooks.json", text)
    with pytest.raises(ValueError):
        keep.change(True)
    with open(home + "/settings.json") as f:
        assert f.read() == text
    assert all(t["problem"] for t in keep.status()["tools"])


def test_hooks_switched_off_is_said(home):
    make(home + "/settings.json", '{"disableAllHooks": true}')
    assert "turned off" in keep.status()["tools"][0]["problem"]


def test_the_switch_in_the_window(home):
    row = workspace.dispatch(dict(mode="keeping", on=True))["rows"][0]
    assert not keep.status()["on"]                  # listing it changes nothing
    workspace.dispatch(dict(mode="keeping", on=True, ids=[row["id"]], confirm="yes"))
    assert keep.status()["on"]
    row = workspace.dispatch(dict(mode="keeping", on=False))["rows"][0]
    workspace.dispatch(dict(mode="keeping", on=False, ids=[row["id"]], confirm="yes"))
    assert not keep.status()["on"]
