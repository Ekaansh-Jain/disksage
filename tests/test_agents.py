"""Who's working, what they did, which copies can go. Logs here are made up in
the shape Claude Code and Codex write them."""

import json
import os
import subprocess
import time

import pytest

from epura import agents, projects, safety, workspace

HOME = os.path.expanduser("~")
NOW = time.time()


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path_factory):
    base = tmp_path_factory.mktemp("agents", numbered=True)
    home = os.path.join(HOME, "agents-" + os.path.basename(base))
    monkeypatch.setattr(agents, "CLAUDE", os.path.join(home, ".claude"))
    monkeypatch.setattr(agents, "CODEX", os.path.join(home, ".codex"))
    monkeypatch.setattr(agents, "_open_folders", set)
    os.makedirs(home)
    return home


def running(monkeypatch, *pids, codex=False):
    table = {pid: ("Wed Dec 30 10:00:25 2026", "claude") for pid in pids}
    if codex:
        table[9999] = ("Wed Dec 30 10:00:25 2026", "codex")
    monkeypatch.setattr(agents, "_running", lambda: table)


def claude(folder, name, entries, record=None, age=0, title="Fix the exporter"):
    path = os.path.join(agents.CLAUDE, "projects", "p", name + ".jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(json.dumps(dict(type="user", cwd=folder, gitBranch="main", timestamp=iso(NOW - 900),
                                message=dict(content="Please fix the exporter"))) + "\n")
        if title:
            f.write(json.dumps(dict(type="ai-title", aiTitle=title)) + "\n")
        for e in entries:
            f.write((e if isinstance(e, str) else json.dumps(e)) + "\n")
    os.utime(path, (NOW - age, NOW - age))
    if record is not None:
        os.makedirs(os.path.join(agents.CLAUDE, "sessions"), exist_ok=True)
        with open(os.path.join(agents.CLAUDE, "sessions", f"{record['pid']}.json"), "w") as f:
            json.dump(dict(sessionId=name, cwd=folder, procStart="Wed Dec 30 10:00:25 2026",
                           statusUpdatedAt=int((NOW - 60) * 1000)) | record, f)
    return path


def use(tool, call, ident="t1", t=0, cwd=None):
    return dict(type="assistant", timestamp=iso(NOW - 600 + t), cwd=cwd,
                message=dict(content=[dict(type="tool_use", id=ident, name=tool, input=call)]))


def answer(ident="t1", error=False, **more):
    return dict(type="user", timestamp=iso(NOW - 500), **more,
                message=dict(content=[dict(type="tool_result", tool_use_id=ident, is_error=error)]))


def codex(name, entries, age=0, **meta):
    path = os.path.join(agents.CODEX, "sessions/2026/12/30", f"rollout-{name}.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    start = dict(type="session_meta", timestamp=iso(NOW - 900),
                 payload=dict(id=name, cwd=HOME + "/code/shop", thread_source="user") | meta)
    ask = dict(type="response_item", payload=dict(type="message", role="user", content=[
        dict(type="input_text", text="Add a cart")]))
    with open(path, "w") as f:
        f.write("\n".join(json.dumps(e) for e in [start, ask, *entries]) + "\n")
    os.utime(path, (NOW - age, NOW - age))


def event(kind, t=0, **more):
    return dict(type="event_msg", timestamp=iso(NOW - 300 + t), payload=dict(type=kind, **more))


def git(folder, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", folder, *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(fresh):
    path = os.path.join(os.path.realpath(fresh), "shop")
    os.makedirs(path)
    git(path, "init", "-q", "-b", "main")
    with open(os.path.join(path, "a.py"), "w") as f:
        f.write("one\ntwo\n")
    with open(os.path.join(path, ".gitignore"), "w") as f:
        f.write(".env\nnode_modules\n")
    git(path, "add", ".")
    git(path, "commit", "-qm", "first")
    return path


# ---- who is doing what ----

def test_states(monkeypatch, repo):
    running(monkeypatch, 1, 2, 3, 4, 5)
    claude(repo, "busy-000", [], dict(pid=1, status="busy"), title="A")
    claude(repo, "idle-000", [], dict(pid=2, status="idle"), title="B")
    claude(repo, "wait-000", [], dict(pid=3, status="waiting", waitingFor="permission prompt"), title="C")
    claude(repo, "asks-000", [use("AskUserQuestion", {})], dict(pid=4, status="busy"), title="D")
    claude(repo, "told-000", [use("AskUserQuestion", {}), answer()], dict(pid=5, status="busy"), title="E")
    claude(repo, "over-000", [], None, title="F")
    claude(repo, "dead-000", [], dict(pid=77, status="busy"), title="G")          # crashed
    claude(repo, "next-000", [], dict(pid=1, status="busy", procStart="Tue Dec 29 09:00:00 2026"),
           title="H")                                                            # its number was reused
    os.replace(os.path.join(agents.CLAUDE, "sessions/1.json"), os.path.join(agents.CLAUDE, "sessions/x.json"))
    claude(repo, "busy-000", [], dict(pid=1, status="busy"), title="A")
    found = {s.title: s for s in agents.sessions(NOW)}
    assert {t: s.state for t, s in found.items()} == dict(
        A="working", B="open", C="waiting", D="waiting", E="working", F="finished", G="finished",
        H="finished")
    assert found["C"].why == "Needs your OK to go on" and found["D"].why == "Asked you a question"
    assert [s.state for s in agents.sessions(NOW)][:2] == ["waiting", "waiting"]   # you come first
    assert set(found["A"].shares) == {"wait-000", "asks-000", "told-000"} and not found["B"].shares


def test_records_nobody_can_read(monkeypatch, repo):
    running(monkeypatch, 1)
    claude(repo, "fine-000", ["{broken", "[1]", "", '{"type":"assistant","message":"text"}'],
           dict(pid=1, status="something new"))
    folder = os.path.join(agents.CLAUDE, "sessions")
    for name, text in (("2.json", "{"), ("3.json", "[]"), ("4.json", '{"pid":"x","sessionId":"y"}'),
                       ("5.json", "")):
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)
    assert [s.state for s in agents.sessions(NOW)] == ["open"]


def test_no_agents_at_all(monkeypatch):
    running(monkeypatch)
    assert agents.sessions() == [] and agents.copies() == []
    monkeypatch.undo()
    assert agents._running()[os.getpid()][1]        # and the real list of processes reads


def test_titles(monkeypatch, fresh):
    running(monkeypatch, 1)
    claude("", "none-000", [], title="")
    claude(fresh, "long-000", [dict(type="custom-title", customTitle="word " * 40)])
    path = os.path.join(agents.CLAUDE, "projects/p/meta-000.jsonl")     # nothing was ever asked
    with open(path, "w") as f:
        f.write('{"type":"mode"}\n')
    open(os.path.join(agents.CLAUDE, "projects/p/void-000.jsonl"), "w").close()
    titles = [s.title for s in agents.sessions(NOW)]
    assert "Please fix the exporter" in titles and len(titles) == 2
    assert max(map(len, titles)) <= 81
    for said in ("<command-name>/x", "# AGENTS.md instructions", "Caveat: this", None, 5, [], [{}]):
        assert agents._plain(said) == ""


def test_a_huge_last_line(monkeypatch, repo):
    """A picture in a log is one line of megabytes; what came before still counts."""
    running(monkeypatch)
    claude(repo, "huge-000", [dict(type="assistant", timestamp=iso(NOW - 50), message={}),
                              dict(type="attachment", data="x" * 900_000)])
    s = agents.sessions(NOW)[0]
    assert abs(s.since - (NOW - 50)) < 2


def test_same_work_is_one_line(monkeypatch, repo):
    running(monkeypatch, 1)
    claude(repo, "newer-00", [], dict(pid=1, status="idle"))
    claude(repo, "older-00", [use("Edit", dict(file_path=repo + "/a.py")), answer()])
    claude(repo, "other-00", [], title="Something else")
    claude("/private/tmp/x/w", "temp-000", [], title="A script's run")
    found = agents.sessions(NOW)
    assert [s.id for s in found] == ["newer-00", "other-00"]
    assert [f["name"] for f in agents.details(found[0])["files"]] == ["a.py"]    # from the older log


def test_codex_states(monkeypatch, repo):
    codex("done-codex", [event("task_started"), event("task_complete", 5)])
    codex("busy-codex", [event("task_complete"), event("task_started", 5)], cwd=repo)
    codex("lost-codex", [event("task_started")], age=3600)       # cut off, and nobody wrote it down
    codex("stop-codex", [event("task_started"), event("turn_aborted", 5)])
    codex("help-codex", [event("task_started")], parent_thread_id="busy-codex")
    codex("look-codex", [event("task_started")], source={"subagent": {"other": "guardian"}})
    with open(os.path.join(agents.CODEX, "session_index.jsonl"), "w") as f:
        for name in ("done", "busy", "lost", "stop"):
            f.write(json.dumps(dict(id=name + "-codex", thread_name=name)) + "\n")
    running(monkeypatch, codex=True)
    assert {s.title: s.state for s in agents.sessions(NOW)} == dict(
        busy="working", done="finished", lost="finished", stop="finished")
    running(monkeypatch)                    # Codex isn't even open
    assert {s.state for s in agents.sessions(NOW)} == {"finished"}


def test_two_agents_in_one_project(monkeypatch, repo):
    running(monkeypatch, 1, codex=True)
    claude(repo, "claude-0", [use("Edit", dict(file_path=repo + "/a.py")), answer()],
           dict(pid=1, status="busy"))
    codex("codex-000", [event("task_started"), event("item_completed", item=dict(
        type="FileChange", status="completed", changes={"a.py": {"type": "update"}, "b.py": {"add": {}}}))],
        cwd=repo)
    one, two = agents.sessions(NOW)
    assert one.shares == [two.id] and two.shares == [one.id]
    assert agents.details(one)["both"] == ["a.py"]
    assert {f["name"]: f["what"] for f in agents.details(two)["files"]} == {"a.py": "changed", "b.py": "made"}


def test_a_copy_belongs_to_its_project(repo):
    copy = os.path.join(repo, ".claude/worktrees/fix")
    git(repo, "worktree", "add", "-q", "-b", "fix", copy)
    os.makedirs(copy + "/src")
    assert agents.place(copy + "/src") == (copy, "shop", "fix")
    assert agents.place(repo) == (repo, "shop", "")
    assert agents.place(repo + "/.claude/worktrees/gone") == (repo, "shop", "")   # it was deleted
    assert agents.place(HOME) == ("", "", "") and agents.place("") == ("", "", "")


# ---- what it did ----

def test_files(monkeypatch, repo, fresh):
    running(monkeypatch)
    log = claude(repo, "work-000", [
        use("Write", dict(file_path=repo + "/new.py"), "w"),
        answer("w", toolUseResult=dict(type="create")),
        use("Edit", dict(file_path=repo + "/new.py"), "e"), answer("e"),
        use("Edit", dict(file_path=repo + "/no.py"), "f"), answer("f", error=True),
        use("Edit", dict(file_path=repo + "/unanswered.py"), "g"),
        use("Edit", dict(file_path=fresh + "/elsewhere.txt"), "o"), answer("o"),
        use("Write", dict(file_path="/private/tmp/scratch"), "s"), answer("s"),
        dict(type="user", timestamp=iso(NOW), cwd=repo, bashEditDiff=dict(
            changedFiles=["a.py"], createdFiles=["made.txt"], deletedFiles=["old.txt"], moreFiles=3)),
        dict(type="user", timestamp=iso(NOW), cwd=repo, bashEditDiff=dict(deletedFiles=["made.txt"])),
        use("Bash", dict(command="cd x && npm run test"), "t"), answer("t"),
        use("Bash", dict(command="pytest -q"), "u"), answer("u", error=True),
        dict(use("Bash", dict(command="pytest"), "n"), timestamp=None), answer("n", error=True),
        use("Bash", dict(command="cat pytest.ini; echo latest"), "v"), answer("v")])
    d = agents.details(agents.find("work-000"))
    assert {f["name"]: f["what"] for f in d["files"]} == {
        "new.py": "made", "a.py": "changed", "old.txt": "deleted"}
    assert [f["path"] for f in d["outside"]] == [fresh + "/elsewhere.txt"]
    assert (d["tests"], d["failed"], d["more"]) == (3, True, 3) and d["tested"] > NOW - 700
    assert d["git"]["uncommitted"] == 0 and d["git"]["remote"] is False
    assert os.path.getsize(log)


@pytest.mark.parametrize("command,runs", [
    ("pytest", 1), ("python3 -m pytest tests", 1), ("./venv/bin/pytest -q", 1), ("npm t", 0),
    ("cargo test", 1), ("make test", 1), ("grep pytest_plugins x", 0), ("npm run test:unit", 1),
    ("echo contest", 0), ("xcodebuild -scheme A test", 1), ("go vet && go test ./...", 1)])
def test_what_counts_as_a_test_run(command, runs):
    assert bool(agents._TESTS.search(command)) == bool(runs)


def test_changes_and_lines(repo):
    assert agents.changes(repo) == dict(since="Not committed yet", files=[])
    git(repo, "checkout", "-qb", "feature")
    with open(repo + "/a.py", "w") as f:
        f.write("one\n2\n")
    git(repo, "commit", "-qam", "second")
    with open(repo + "/new file é.txt", "w") as f:
        f.write("hello\nthere")
    with open(repo + "/pic.bin", "wb") as f:
        f.write(b"\0\1\2")
    open(repo + "/.env", "w").close()               # ignored: not shown
    found = agents.changes(repo)
    assert found["since"] == "Since it left main"
    assert {f["path"]: (f["what"], f["added"], f["removed"]) for f in found["files"]} == {
        "a.py": ("changed", 1, 1), "new file é.txt": ("made", 2, 0), "pic.bin": ("made", -1, 0)}
    assert agents.diff(repo, "a.py")["lines"][1:] == [" one", "-two", "+2"]
    assert agents.diff(repo, "new file é.txt")["lines"][1:3] == ["+hello", "+there"]
    assert agents.diff(repo, "pic.bin")["lines"] == []
    for path in (".env", "../../etc/passwd", "/etc/passwd", "--output=/tmp/x", ""):
        with pytest.raises(ValueError):
            agents.diff(repo, path)


def test_changes_before_the_first_commit(fresh):
    path = os.path.join(fresh, "empty")
    os.makedirs(path)
    git(path, "init", "-q")
    with open(path + "/x", "w") as f:
        f.write("1\n")
    assert agents.changes(path)["files"][0]["path"] == "x"
    git(path, "add", "x")
    assert agents.diff(path, "x")["lines"][1] == "+1"


def test_a_very_long_diff_is_cut(repo):
    with open(repo + "/long.txt", "w") as f:
        f.write("line\n" * 9000)
    d = agents.diff(repo, "long.txt")
    assert len(d["lines"]) == agents.MOST_LINES and d["cut"]


def test_looking_never_runs_a_projects_programs(repo, fresh):
    trap = os.path.join(fresh, "ran")
    for key in ("core.fsmonitor", "diff.external"):
        git(repo, "config", key, f"touch {trap}")
    git(repo, "config", "diff.evil.textconv", f"touch {trap}; cat")
    with open(repo + "/.gitattributes", "w") as f:
        f.write("*.py diff=evil\n")
    with open(repo + "/a.py", "a") as f:
        f.write("three\n")
    agents.changes(repo), agents.diff(repo, "a.py"), agents.standing(repo)
    assert not os.path.exists(trap)


def test_find_takes_only_an_id(monkeypatch, repo):
    running(monkeypatch)
    claude(repo, "real-0000", [])
    assert agents.find("real-0000")
    for bad in ("../../etc/passwd", "", "x", "real-0000/..", "none-0000", None):
        assert agents.find(bad) is None


# ---- copies ----

def copy_of(repo, name, *more):
    path = os.path.join(repo, ".claude/worktrees", name)
    git(repo, "worktree", "add", "-q", *(more or ("-b", name)), path)
    return path


def test_only_copies_with_nothing_to_lose_can_go(monkeypatch, repo):
    running(monkeypatch, 1)
    clean = copy_of(repo, "clean")
    dirty = copy_of(repo, "dirty")
    open(dirty + "/new.txt", "w").close()
    secret = copy_of(repo, "secret")
    open(secret + "/.env", "w").close()
    rebuilt = copy_of(repo, "rebuilt")
    os.makedirs(rebuilt + "/node_modules/x")
    locked = copy_of(repo, "locked")
    git(repo, "worktree", "lock", locked)
    loose = copy_of(repo, "loose", "--detach")
    with open(loose + "/a.py", "w") as f:
        f.write("only here")
    git(loose, "commit", "-qam", "on no branch")
    copy_of(repo, "same", "--detach")
    busy = copy_of(repo, "busy")
    os.makedirs(busy + "/src")
    claude(busy + "/src", "live-000", [], dict(pid=1, status="idle"))
    claude(repo, "past-000", [], title="Past")
    mine = os.path.join(os.path.dirname(repo), "my-own")          # you made this one
    git(repo, "worktree", "add", "-q", "-b", "mine", mine)
    found = {c.name: c.blocked for c in agents.copies()}
    assert found == dict(
        clean="", rebuilt="", same="", dirty="1 change isn’t committed", secret="Git doesn’t have .env",
        locked="It’s locked in Git", loose="Its commits aren’t on any branch",
        busy="An agent has it open")
    monkeypatch.setattr(agents, "_open_folders", lambda: {clean})
    assert {c.name: c.blocked for c in agents.copies()}["clean"] == "An agent has it open"
    monkeypatch.setattr(safety, "in_synced_folder", lambda p: True)
    assert {c.name: c.blocked for c in agents.copies()}["same"] == "Synced across devices"


def test_a_copy_goes_to_the_trash_and_comes_back(monkeypatch, repo, fresh):
    running(monkeypatch)
    copy = copy_of(repo, "clean")
    claude(repo, "past-000", [])
    bin_ = os.path.join(fresh, "bin")
    monkeypatch.setattr(safety, "trash", lambda p: (os.rename(p, bin_), bin_)[1])
    row = workspace.dispatch(dict(mode="copies"))["rows"][0]
    assert row["action"] == "Move to Trash" and row["path"] == copy
    ask = dict(mode="copies", ids=[row["id"]], paths=[copy], confirm="yes")
    # Something new since you looked: nothing happens.
    open(copy + "/late.txt", "w").close()
    with pytest.raises(ValueError):
        workspace.dispatch(ask)
    os.remove(copy + "/late.txt")
    row = workspace.dispatch(dict(mode="copies"))["rows"][0]
    done = workspace.dispatch(ask | dict(ids=[row["id"]]))
    assert done["done"] == [row["id"]] and not os.path.exists(copy)
    old = next(r for r in workspace.dispatch(dict(mode="history"))["rows"] if r["path"] == copy)
    assert workspace.dispatch(dict(mode="history", ids=[old["id"]], paths=[copy], confirm="yes"))["done"]
    assert git(copy, "status", "--porcelain") == ""         # and Git still knows it


def test_the_window_gets_one_answer(monkeypatch, repo):
    running(monkeypatch, 1)
    claude(repo, "open-000", [], dict(pid=1, status="idle"))
    said = json.loads(workspace.dispatch(dict(mode="agents"))["summary"])
    assert said["sessions"][0]["project"] == "shop" and said["keeping"]["on"] is False
    assert json.loads(workspace.dispatch(dict(mode="changes", value="open-000"))["summary"])["files"] == []
    for bad in (dict(mode="agent", value="/etc/passwd"), dict(mode="changes", value="gone-000"),
                dict(mode="changes", value="open-000", file="nope")):
        with pytest.raises(ValueError):
            workspace.dispatch(bad)
    assert projects.git_state(repo)


def test_two_chats_that_only_begin_alike_stay_two(fresh, repo, monkeypatch):
    running(monkeypatch)
    for n in range(2):
        claude(repo, f"same-000{n}", [], age=60 * n + 60, title=None)
        claude(repo, f"cont-000{n}", [], age=60 * n + 60, title="Fix the login")
    found = {s.id: len(s.earlier) for s in agents.sessions()}
    assert found == {"same-0000": 0, "same-0001": 0, "cont-0000": 1}
