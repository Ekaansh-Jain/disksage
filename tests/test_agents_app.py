"""The Mac app reads what the engine really writes about agents, and what it
hands you to paste is safe to paste."""

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from epura import agents, desktop

CHECK = r"""
import Foundation

struct Out: Encodable { let resume: [String]; let place: [String]; let states: [String]; let words: [String]; let files: Int; let changed: [String]; let lines: Int }

@main enum Check {
  static func read<T: Decodable>(_ type: T.Type, _ name: String) -> T {
    try! JSONDecoder().decode(type, from: Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1] + "/" + name)))
  }
  static func main() {
    let found = read(AgentsReport.self, "report").sessions
    let now = Date(timeIntervalSince1970: 1_800_000_000)
    let words = [Double](arrayLiteral: -50, 0, 59, 60, 3599, 3600, 169_200, 172_800, 2_592_000).map { stretch(now.addingTimeInterval(-$0), to: now) }
    let changes = read(AgentChanges.self, "changes")
    let out = Out(resume: found.map(\.resume), place: found.map(\.place), states: found.map(\.state), words: words,
      files: read(AgentWork.self, "work").files.count, changed: changes.files.map(\.path), lines: read(AgentLines.self, "lines").lines.count)
    print(String(decoding: try! JSONEncoder().encode(out), as: UTF8.self))
  }
}
"""


def log(home, name, folder, *entries):
    path = os.path.join(home, "projects", "p", name + ".jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    first = dict(type="user", cwd=folder, gitBranch="main", timestamp=stamp, message=dict(content="Go"))
    with open(path, "w") as f:
        for e in (first, *(dict(e, timestamp=stamp) for e in entries)):
            f.write(json.dumps(e) + "\n")


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("xcrun"), reason="needs Swift")
def test_the_app_reads_what_the_engine_writes(tmp_path, monkeypatch):
    base = os.path.join(os.path.expanduser("~"), "agents-app-" + tmp_path.name)
    monkeypatch.setattr(agents, "CLAUDE", os.path.join(base, ".claude"))
    monkeypatch.setattr(agents, "CODEX", os.path.join(base, ".codex"))
    monkeypatch.setattr(agents, "_open_folders", set)
    monkeypatch.setattr(agents, "_running", dict)
    folders = [os.path.join(base, n) for n in ("plain", "it's a $(touch oops) `x`", "ünï \"q\"; echo")]
    for n, folder in enumerate(folders):
        os.makedirs(folder)
        log(agents.CLAUDE, f"session-{n}", folder)
    odd = "x; touch oops"  # an id nobody would have, unless someone wrote it there
    log(agents.CLAUDE, odd, folders[0])
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", folders[0]]
    open(folders[0] + "/a.py", "w").write("one\n")
    for step in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
        subprocess.run([*git, *step], check=True, capture_output=True)
    open(folders[0] + "/a.py", "w").write("two\n")
    edit = dict(type="tool_use", id="e", name="Edit", input=dict(file_path=folders[0] + "/a.py"))
    log(agents.CLAUDE, "session-0", folders[0], dict(type="assistant", message=dict(content=[edit])),
        dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="e")])))

    found = agents.sessions()
    assert len(found) == 4
    from epura import workspace
    listed = workspace.dispatch({"mode": "agents"})["summary"]
    first = agents.find("session-0")
    data = dict(report=listed, work=json.dumps(agents.details(first)),
                changes=json.dumps(agents.changes(first.root)),
                lines=json.dumps(agents.diff(first.root, "a.py")))
    for name, text in data.items():
        (tmp_path / name).write_text(text)
    (tmp_path / "Check.swift").write_text(CHECK)
    done = subprocess.run(
        ["xcrun", "swiftc", "-parse-as-library", str(desktop.SOURCE / "Sessions.swift"),
         str(tmp_path / "Check.swift"), "-o", str(tmp_path / "check")],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-3000:]
    run = subprocess.run([str(tmp_path / "check"), str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout)

    assert set(out["states"]) == {"finished"} and out["files"] == 1
    assert out["changed"] == ["a.py"] and out["lines"] >= 2
    assert out["words"] == ["a moment", "a moment", "a moment", "1 min", "59 min", "1 h", "47 h", "2 days", "30 days"]

    # A shell that only says where it is and what it was asked to run.
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "claude").write_text('#!/bin/sh\npwd\nprintf "%s\\n" "$#" "$@"\n')
    (tools / "claude").chmod(0o755)
    seen = set()
    for command in out["resume"]:
        said = subprocess.run(["/bin/sh", "-c", command], capture_output=True, text=True, cwd=tmp_path,
                              env={"PATH": f"{tools}:/usr/bin:/bin"}, timeout=20)
        where, count, flag, name = said.stdout.splitlines()
        assert (count, flag) == ("2", "--resume")
        seen.add((os.path.realpath(where), name))
    assert seen == {*((os.path.realpath(f), f"session-{n}") for n, f in enumerate(folders)),
                    (os.path.realpath(folders[0]), odd)}
    assert not [p for p in (tmp_path, *map(type(tmp_path), folders)) if (p / "oops").exists()]
