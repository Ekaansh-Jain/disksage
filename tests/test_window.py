"""Where the window opens, and how History puts clean-ups into lines."""

import shutil
import subprocess
import sys

import pytest

from epura import desktop

CHECK = r"""
import Foundation

var failed = 0
func same<T: Equatable>(_ got: T, _ want: T, _ what: String) {
  if got != want { failed += 1; print("\(what): got \(got), wanted \(want)") }
}
func box(_ x: Double, _ y: Double, _ w: Double, _ h: Double) -> CGRect { CGRect(x: x, y: y, width: w, height: h) }

func windows() {
  let main = box(0, 80, 1710, 990)
  let right = box(1710, 0, 2560, 1400)
  same(Opening.frame(nil, screens: [main]), box(275, 175, 1160, 800), "the first time, in the middle")
  same(Opening.frame(nil, screens: [box(0, 0, 1024, 640)]), box(0, 0, 1024, 640), "a small screen")
  let kept = box(215, 181, 1214, 800)
  same(Opening.frame(kept, screens: [main]), kept, "where it was left")
  same(Opening.frame(box(-300, 200, 1000, 700), screens: [main]), box(-300, 200, 1000, 700), "half off, on purpose")
  let away = box(2000, 300, 1200, 800)
  same(Opening.frame(away, screens: [main, right]), away, "on the second screen")
  same(main.contains(Opening.frame(away, screens: [main])), true, "that screen was unplugged")
  same(Opening.frame(away, screens: [main]).size, away.size, "same size")
  same(main.contains(Opening.frame(box(100, 700, 1200, 800), screens: [main])), true, "its top out of reach")
  same(main.contains(Opening.frame(box(1700, 200, 1200, 800), screens: [main])), true, "only a sliver left")
  same(Opening.frame(box(0, 0, 2560, 1400), screens: [main]), main, "from a bigger screen")
  same(Opening.frame(box(0, 0, 0, 0), screens: [main]), box(275, 175, 1160, 800), "nonsense")
  same(Opening.frame(kept, screens: []), kept, "no screen at all")
  same(Opening.read("215 181 1214 800 0 0 1710 1073 "), kept, "read")
  same(Opening.read(nil), nil, "nothing"); same(Opening.read("a b c d"), nil, "words"); same(Opening.read("1 2 3"), nil, "short")
  same(Opening.read("nan 1 2 3"), nil, "not a number")
  same(Opening.write(kept, screen: main), "215 181 1214 800 0 80 1710 990 ", "write")
}

var utc = Calendar(identifier: .gregorian)
func row(_ name: String, _ size: Int64, _ run: String, _ hour: Double, step: String = "trashed", path: String? = nil, able: Bool = false) -> Finding {
  let o: [String: Any] = ["id": UUID().uuidString, "name": name, "detail": "", "group": "", "path": path ?? "/h/Downloads/" + name, "original": "",
    "action": able ? "Put back" : "", "blocked": "", "size": size, "direct": "", "safe": false, "step": step, "when": 1_800_000_000 + hour * 3600, "part": 0, "tag": run, "parent": ""]
  return try! JSONDecoder().decode(Finding.self, from: JSONSerialization.data(withJSONObject: o))
}

func history() {
  utc.timeZone = TimeZone(identifier: "UTC")!
  func lines(_ rows: [Finding]) -> [Past] { Past.gather(rows, home: "/h", calendar: utc) }
  func titles(_ rows: [Finding]) -> [String] { lines(rows).map { $0.title(\.name) } }
  same(titles([]), [], "nothing")
  let many = [row("a.pdf", 5, "1", 0), row("b.pdf", 3, "1", 0), row("c.zip", 9, "2", 0.1), row("uv cache", 50, "3", 0.2, step: "deleted", path: "/h/.cache/uv")]
  same(titles(many), ["uv cache", "3 items from Downloads"], "one job, one line")
  same(lines(many).reduce(0) { $0 + $1.rows.count }, 4, "nothing lost")
  same(lines(many).last!.saved, 17, "its size"); same(lines(many).last!.rows.first!.name, "c.zip", "biggest first")
  same(titles([row("a", 1, "1", 0), row("b", 1, "2", 30)]), ["b", "a"], "another day, another line")
  same(titles([row("a", 1, "1", 0), row("b", 1, "2", 0.1, step: "deleted")]), ["b", "a"], "deleting isn't trashing")
  same(titles([row("a", 9, "1", 0), row("x", 1, "1", 0, path: "/h/Documents/x")]), ["a and x"], "not only Downloads")
  let caches = (1...4).map { row("c\($0)", Int64(10 - $0), "1", 0, step: "deleted", path: "/h/c\($0)") }
  same(titles(caches), ["c1, c2 and 2 more"], "the two biggest")
  same(titles([row("m", 2, "1", 0, path: "/a/m"), row("m", 1, "1", 0, path: "/b/m")]), ["m"], "the same name twice")
  let undone = lines([row("a", 5, "1", 0, step: "undone"), row("b", 3, "1", 0, able: true)])[0]
  same(undone.saved, 3, "what came back saved nothing"); same(undone.able.map(\.name), ["b"], "one can still come back")
}

@main enum Check {
  static func main() {
    windows()
    history()
    print(failed == 0 ? "ok" : "\(failed) failed")
  }
}
"""


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("xcrun"), reason="needs Swift")
def test_window_and_history(tmp_path):
    (tmp_path / "Check.swift").write_text(CHECK)
    names = ("Opening.swift", "Past.swift", "Engine.swift")
    done = subprocess.run(
        ["xcrun", "swiftc", "-parse-as-library", *(str(desktop.SOURCE / n) for n in names),
         str(tmp_path / "Check.swift"), "-o", str(tmp_path / "check")],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-3000:]
    out = subprocess.run([str(tmp_path / "check")], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "ok", out.stdout + out.stderr[-2000:]
