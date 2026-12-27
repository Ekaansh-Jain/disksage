"""The disk map that's kept between launches: what's read back is what was saved."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCANNER = Path(__file__).resolve().parents[1] / "epura/app/Scanner.swift"

CHECK = """
import Foundation

func lines(_ node: Node, _ depth: Int = 0) -> [String] {
  let kids = node.kids.filter { $0.total >= DiskMap.smallest || $0.kind != nil }
  return ["\\(depth) \\(node.name) \\(node.total) \\(node.isFile) \\(node.path ?? "-")"]
    + kids.flatMap { lines($0, depth + 1) }
}

func find(_ name: String, _ node: Node) -> Node? {
  if node.name == name { return node }
  for kid in node.kids { if let found = find(name, kid) { return found } }
  return nil
}

@main enum Check {
  static func main() {
    let map = DiskMap()
    map.scan(quietly: true)
    let data = map.saved()
    guard let again = DiskMap(saved: data) else { fatalError("not read back") }
    precondition(lines(map.top) == lines(again.top), "read back differently")
    precondition(map.sizes == again.sizes)

    guard let deep0 = find("deep é", again.top) else { fatalError("no folder") }

    // Any cut or damaged file is refused or read, never a crash.
    for cut in stride(from: 0, to: data.count, by: max(1, data.count / 60)) {
      precondition(DiskMap(saved: data.prefix(cut)) == nil, "half a map was accepted")
      var bad = data
      bad[cut] ^= 0xff
      _ = DiskMap(saved: bad)
    }

    // Finding a path, and taking something off the map.
    let path = deep0.path!
    precondition(again.node(at: path + "/big.bin")?.name == "big.bin")
    precondition(again.node(at: path + "/gone/deeper") === deep0)
    precondition(again.node(at: "/nowhere") == nil)
    precondition(again.place(at: DiskMap.trail(to: deep0)) === deep0)
    let (all, documents, hidden) = (
      again.top.total, again.kinds[.documents]!.total, again.kinds[.hidden]!.total)
    let gone = deep0.total
    again.drop(deep0)
    precondition(again.top.total == all && find("deep é", again.top) == nil)
    precondition(again.kinds[.documents]!.total == documents - gone)
    precondition(again.kinds[.hidden]!.total == hidden + gone)

    // The open folder stays open, or the closest one that's left.
    guard let deep = find("deep é", map.top) else { fatalError("no folder") }
    precondition(map.same(as: deep) === deep)
    try! FileManager.default.removeItem(atPath: deep.path!)
    let after = DiskMap()
    after.scan()
    precondition(after.same(as: deep) === find("the project", after.top))
    print("ok")
  }
}
"""


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("xcrun"), reason="needs Swift")
def test_the_map_is_the_same_after_a_restart(tmp_path):
    home = tmp_path / "home"
    deep = home / "Documents/the project/deep é"
    deep.mkdir(parents=True)
    (deep / "big.bin").write_bytes(os.urandom(6_000_000))
    (home / "Documents/the project/other.bin").write_bytes(os.urandom(300_000))
    (tmp_path / "Check.swift").write_text(CHECK)
    tool = tmp_path / "check"
    subprocess.run(
        ["xcrun", "swiftc", "-O", "-parse-as-library", str(SCANNER),
         str(tmp_path / "Check.swift"), "-o", str(tool)],
        check=True, capture_output=True, text=True, timeout=300)
    done = subprocess.run([str(tool)], capture_output=True, text=True, timeout=300,
                          env={**os.environ, "HOME": str(home), "CFFIXED_USER_HOME": str(home)})
    assert done.stdout.strip() == "ok", done.stderr[-2000:]
