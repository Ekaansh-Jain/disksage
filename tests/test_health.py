"""Heat, battery, memory and who's behind them: Vitals.swift, compiled alone.

Stop is tried on real programs, but only ones these tests start themselves.
"""

import os
import shutil
import signal
import subprocess
import sys
import textwrap
import time

import pytest

from epura import desktop, macapps

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or not shutil.which("xcrun"), reason="needs Swift")

CHECK = r"""
import Foundation

var failed = 0
func same<T: Equatable>(_ got: T, _ want: T, _ what: String) {
  if got != want { failed += 1; print("\(what): got \(got), wanted \(want)") }
}
let t = Date(timeIntervalSince1970: 1_800_000_000)
func at(_ minutes: Double, heat: Double? = 50) -> Reading {
  Reading(date: t.addingTimeInterval(minutes * 60), heat: heat, thermal: 0)
}

func jobs() {
  func job(_ line: String) -> Job? { Job.of(line.components(separatedBy: " ")) }
  for line in [
    "pytest", "/x/.venv/bin/python3.12 -m pytest -q", "python -X dev -m unittest", "python /x/bin/pytest a",
    "node /p/node_modules/.bin/jest --watch", "npm test", "npm run test:unit", "npx vitest", "bun test",
    "cargo test", "go test ./...", "swift test", "xcodebuild -scheme A test", "make test", "uv run pytest",
    "python manage.py test", "bundle exec rspec", "yarn test",
  ] { same(job(line), .tests, line) }
  for line in ["cargo build --release", "make", "make -j8", "npm run build", "tsc -p .", "xcodebuild -scheme A", "./gradlew assemble", "next build", "ninja"] {
    same(job(line), .build, line)
  }
  for line in ["npm run dev", "vite", "next dev", "python -m http.server", "webpack serve", "flask run", "uvicorn app:app"] {
    same(job(line), .server, line)
  }
  // npm shows itself as one line of text.
  same(Job.of(["npm run dev"]), .server, "one line")
  // Not jobs: naming one isn't running one, and some must not be cut off.
  for line in [
    "grep pytest", "vim pytest.py", "tail -f make.log", "bash make.sh", "python train.py", "python -c import pytest",
    "make install", "make deploy", "npm install", "npm run deploy", "npm publish", "cargo install x", "cargo publish",
    "npm run release:build", "npm run build:deploy", "xcodebuild archive", "python manage.py migrate", "make clean", "python", "node",
    "git push", "postgres", "claude", "brew install make", "python -m pip install pytest", "gradle publish", "flask db upgrade", "",
  ] { same(job(line), nil, line) }
  same(Job.of([]), nil, "no arguments")
}

func spoken() {
  same(Verdicts.heat(nil, thermal: 0).word, "Normal", "no number")
  same(Verdicts.heat(40, thermal: 0).word, "Cool", "cool")
  same(Verdicts.heat(85, thermal: 0), Verdict(word: "Warm", title: "Running warm"), "warm isn't a problem")
  same(Verdicts.heat(40, thermal: 3).alert, true, "macOS's word wins")
  same(Verdicts.memory(MemoryUse(used: 15, total: 16, pressure: 1)).alert, false, "full is fine")
  same(Verdicts.memory(MemoryUse(used: 4, total: 16, pressure: 2)).alert, true, "macOS says low")
  same(MemoryUse(used: 20, total: 16, pressure: 1).available, 0, "never below nothing")
  same(Verdicts.brief(0), "0 min", "0"); same(Verdicts.brief(120), "2 h", "2 h"); same(Verdicts.brief(61), "1 h 1 min", "1 h 1")
  same(Verdicts.long(61), "1 hour 1 minute", "long"); same(Verdicts.long(0), "Less than a minute", "none")
}

func batteries() {
  func read(_ change: [String: Any], _ raw: [String: Any] = [:]) -> Battery? {
    var source: [String: Any] = [
      "Type": "InternalBattery", "Is Present": true, "Current Capacity": 67, "Max Capacity": 100,
      "Power Source State": "Battery Power", "Is Charging": false, "Time to Empty": 160, "Time to Full Charge": 0,
    ]
    source.merge(change) { $1 }
    return Sensors.battery([source], { raw[$0] })
  }
  same(Sensors.battery([], { _ in nil }), nil, "a desktop")
  same(read(["Type": "UPS"]), nil, "a desktop with a UPS")
  same(read(["Is Present": false]), nil, "a battery that was taken out")
  same(read(["Max Capacity": 0]), nil, "nothing to divide by")
  same(read([:])?.minutes, 160, "time left")
  same(read(["Time to Empty": -1])?.minutes, nil, "macOS is still working it out")
  same(read(["Time to Empty": 65535])?.minutes, nil, "macOS's other way to say so")
  let full = read(["Power Source State": "AC Power", "Current Capacity": 100])!
  same(Verdicts.battery(full).word, "Plugged in", "full"); same(full.minutes, nil, "no time when full")
  let charging = read(["Power Source State": "AC Power", "Is Charging": true, "Time to Full Charge": 55])!
  same(Verdicts.battery(charging).word, "Full in 55 min", "charging")
  same(read(["Current Capacity": 12])!.low, true, "low"); same(charging.low, false, "not while plugged in")
  let raw: [String: Any] = ["DesignCapacity": 5760, "NominalChargeCapacity": 5352, "CycleCount": 209, "Voltage": 11779,
    "AppleRawCurrentCapacity": 3321, "InstantAmperage": NSNumber(value: UInt64(bitPattern: -2034))]
  let real = read([:], raw)!
  same(Int(real.health! * 100), 92, "health as System Settings says it"); same(real.cycles, 209, "cycles")
  same(Int(real.watts!.rounded()), 24, "an unsigned current"); same(Int(real.left!.rounded()), 39, "watt-hours")
  same(read([:], ["DesignCapacity": 0, "NominalChargeCapacity": 5352])!.health, nil, "no design capacity")
  same(read([:], ["DesignCapacity": 5760, "AppleRawMaxCapacity": 6000])!.health, 1, "better than new is new")
  // 40 Wh at 20 W is two hours; without 10 W it would be four.
  var b = Battery(percent: 50, plugged: false, charging: false, left: 40, watts: 20)
  same(Verdicts.cost(10, b), 120, "cost"); same(Verdicts.cost(0, b), nil, "nothing costs nothing")
  same(Verdicts.cost(500, b)! < 60 * 24, true, "never endless")
  b.plugged = true; same(Verdicts.cost(10, b), nil, "plugged in"); b.plugged = false; b.watts = nil
  same(Verdicts.cost(10, b), nil, "draw not known")
}

func hours() {
  same(Sensors.typical([]), nil, "no sensors"); same(Sensors.typical([-1.5, 0, 200]), nil, "all broken")
  same(Sensors.typical([-1.5, 60, 70, 50, 40]), 65, "the hotter half")
  var hour = LastHour()
  same(hour.points { $0.heat }, [], "nothing yet"); same(hour.minutes(t), 10, "nothing yet")
  hour.add(at(0)); same(hour.points { $0.heat }.count, 1, "one")
  for minute in stride(from: 0.5, through: 20, by: 0.5) { hour.add(at(minute)) }
  same(hour.minutes(t.addingTimeInterval(1200)), 20, "length")
  same(Set(hour.points { $0.heat }.map(\.stretch)).count, 1, "no gap")
  for minute in stride(from: 40.0, through: 45, by: 0.5) { hour.add(at(minute)) }  // asleep for 20 minutes
  same(Set(hour.points { $0.heat }.map(\.stretch)).count, 2, "asleep")
  hour.add(at(75)); same(hour.readings.first!.date >= t.addingTimeInterval(900), true, "an hour at most")
  hour.add(at(41)); same(hour.readings.last!.date, t.addingTimeInterval(41 * 60), "the clock was set back")
  hour.add(at(41)); same(hour.readings.filter { $0.date == t.addingTimeInterval(41 * 60) }.count, 1, "twice")
  hour.add(at(41.1, heat: nil)); same(hour.points { $0.heat }.last!.date, t.addingTimeInterval(41 * 60), "no number")
  hour.trim(t.addingTimeInterval(1e7)); same(hour.readings.count, 0, "opened days later")
}

func who() {
  let app = "/Applications/Claude.app/Contents/MacOS/Claude"
  func p(_ pid: Int32, _ parent: Int32, _ exe: String, _ owner: Int32, _ arguments: String = "", energy: Double = 0,
    graphics: Double = 0, folder: String = "") -> Running {
    Running(pid: pid, parent: parent, started: UInt64(pid) * 1_000_000, exe: exe, owner: owner, energy: energy, cpu: 0,
      memory: 100, graphics: graphics, arguments: arguments.components(separatedBy: " "), folder: folder)
  }
  let home = NSHomeDirectory()
  func mac(_ e: Double, _ g: Double = 0) -> [Int32: Running] {
    let all = [
      p(10, 1, app, 10, energy: 5 + e), p(11, 10, "/Applications/Claude.app/Contents/Helpers/H", 10, energy: 5),
      p(12, 10, home + "/Library/claude.app/Contents/MacOS/claude", 12, "claude", energy: 5, folder: home + "/code/shop/web"),
      p(13, 12, "/bin/zsh", 12, "zsh -c x"), p(14, 13, "/usr/bin/python3", 12, "python3 -m pytest", energy: 5 + 10 * e, folder: home + "/code/shop"),
      p(15, 14, "/usr/bin/python3", 12, "python3 worker", energy: 5 + 10 * e), p(16, 13, "/usr/bin/python3", 12, "python3 draw.py", energy: 1, graphics: 1 + g, folder: home + "/code/art"),
      p(30, 1, "/usr/libexec/siriactionsd", 30, energy: 1 + e), p(31, 1, "/System/Library/CoreServices/WiFiAgent.app/Contents/MacOS/WiFiAgent", 31),
      p(32, 1, "/System/Applications/Notes.app/Contents/MacOS/Notes", 32),
      p(40, 1, "/opt/homebrew/bin/postgres", 40, "postgres"),
    ]
    return Dictionary(uniqueKeysWithValues: all.map { ($0.pid, $0) })
  }
  let git: (String) -> Bool = { $0 == home + "/code/shop" }
  let loads = Who.loads(mac(0), mac(1), seconds: 2, git: git)
  same(loads.reduce(0) { $0 + $1.count }, 11, "everything counted once")
  same(loads[0].title, "Tests in shop", "tests first"); same(loads[0].count, 2, "with its worker")
  same(loads[0].watts, 10, "watts"); same(loads[0].note, "Started by Claude Code", "who started it")
  same(loads[0].canStop, true, "tests can stop"); same(loads[0].app, 10, "shows Claude")
  let agent = loads.first { $0.kind == .agent }!
  same(agent.title, "Claude Code in shop", "the project, not the folder in it"); same(agent.note, "In Claude", "its app")
  same(agent.canStop, false, "agents aren't stopped here")
  same(loads.filter { $0.title == "macOS" }.count, 1, "macOS is one line"); same(loads.first { $0.title == "macOS" }!.count, 2, "two helpers")
  same(loads.contains { $0.title == "Notes" }, true, "Apple's apps keep their name")
  same(loads.first { $0.title == "postgres" }!.canStop, false, "a database isn't stopped")
  let drawing = Who.loads(mac(0), mac(0, 2), seconds: 2, power: 20, git: git)
  same(drawing[0].kind, .agent, "graphics work is found"); same(drawing[0].watts, 15, "what's left of the battery's draw")
  same(Who.loads([:], mac(1), seconds: 0).map(\.watts).max(), 0, "the first look knows nothing")
  var again = mac(1); again[14]!.started = 9; again[14]!.energy = 9999
  same(Who.loads(mac(0), again, seconds: 2, git: git).allSatisfy { $0.watts < 20 }, true, "a number used again")
  var loop = mac(1); loop[13]!.parent = 14
  same(Who.loads(mac(0), loop, seconds: 2, git: git).reduce(0) { $0 + $1.count }, 11, "a circle ends")
  same(Who.project(home, git: git), "", "home isn't a project"); same(Who.project("/", git: git), "", "nor the disk")
  same(Who.project("/private/tmp/x", git: git), "", "nor a temporary folder")
  same(Who.graphicsWatts(nil, processor: 1, busy: 1), nil, "plugged in"); same(Who.graphicsWatts(20, processor: 1, busy: 0.01), nil, "hardly used")
  same(Who.graphicsWatts(6, processor: 9, busy: 1), 3, "never negative")
  same(Processes.creator("pid 123, Safari"), 123, "creator"); same(Processes.creator("x"), nil, "creator"); same(Processes.creator(nil), nil, "creator")
}

func arguments() {
  let text = "\u{2}\0\0\0/bin/x\0\0\0x\0a b\0SECRET=1\0"
  same(Processes.split(Array(text.utf8)), ["x", "a b"], "never the environment"); same(Processes.split([1, 0]), [], "short")
  same(Processes.split(Array("\u{9}\0\0\0/x".utf8)), [], "cut off"); same(Processes.split([255, 255, 255, 255]), [], "nonsense")
}

func stops() {
  func p(_ pid: Int32, _ parent: Int32, _ line: String, _ exe: String = "/x/python3") -> Running {
    Running(pid: pid, parent: parent, started: UInt64(pid), exe: exe, owner: pid, energy: 0, cpu: 0, memory: 0,
      arguments: line.components(separatedBy: " "))
  }
  func load(_ kind: Load.Kind = .job, started: UInt64 = 50) -> Load {
    Load(id: "", kind: kind, title: "", note: "", icon: "", root: 50, started: started, app: 0, folder: "", watts: 0, memory: 0, count: 1)
  }
  /// `deaf` ignores the first request, `stuck` both.
  func run(_ all: [Running], _ load: Load, deaf: Set<Int32> = [], stuck: Set<Int32> = []) -> (Stopper.Answer, [[Int32]]) {
    var live = Dictionary(uniqueKeysWithValues: all.map { ($0.pid, $0) })
    var sent: [[Int32]] = []
    let answer = Stopper.stop(load, processes: { live }, send: { pid, signal in
      sent.append([pid, signal])
      if stuck.contains(pid) || (deaf.contains(pid) && signal == SIGINT) { return }
      live[pid] = nil
    }, wait: { _ in })
    return (answer, sent)
  }
  let tests = [p(50, 1, "python3 -m pytest"), p(51, 50, "python3 worker"), p(99, 1, "python3 -m pytest")]
  let easy = run([tests[0], tests[2]], load())
  same(easy.0, .stopped, "stops"); same(easy.1, [[50, SIGINT]], "only itself, once")
  let slow = run(tests, load(), deaf: [50])
  same(slow.0, .stopped, "stops the second time"); same(slow.1.contains { $0[0] == 99 }, false, "nobody else's")
  let stuck = run(tests, load(), stuck: [51])
  same(stuck.0, .still, "says it didn't"); same(stuck.1.contains { $0[1] == SIGKILL }, false, "never forced")
  same(run(tests, load(started: 7)).0, .gone, "a number used again"); same(run(tests, load(started: 7)).1, [], "untouched")
  same(run([], load()).0, .gone, "already finished")
  same(run([p(50, 1, "python3 train.py")], load()).0, .changed, "does something else now")
  same(run(tests, load(.agent)).1, [], "an agent"); same(run(tests, load(.app)).1, [], "an app"); same(run(tests, load(.command)).1, [], "a command")
  let nest = run([p(50, 1, "npm run dev"), p(52, 50, "claude", "/x/claude")], load())
  same(nest.0, .changed, "an agent runs inside it"); same(nest.1, [], "an agent runs inside it")
  let me = getpid(); let mine = run([p(50, 1, "npm run dev"), p(me, 50, "Epura", "/x/Epura")], load())
  same(mine.1, [], "Epura runs inside it")
}

func real() {
  let memory = Sensors.memory()!
  print("memory", memory.used, memory.pressure)
  let all = Processes().all()
  same(all[getpid()]?.exe == nil, false, "finds itself"); same(all.values.allSatisfy { $0.memory >= 0 }, true, "sizes")
  if let heat = Sensors.temperature() { same(heat > 10 && heat < 130, true, "a real temperature") }
  if let battery = Sensors.battery() { same((0...100).contains(battery.percent), true, "a real battery") }
}

@main enum Check {
  static func main() {
    let words = CommandLine.arguments
    if words.count == 3, words[1] == "stop", let pid = Int32(words[2]) {
      let now = Processes().all()
      // By itself: it's really part of the test run that started it.
      let own = now[pid].map { root in now.filter { $0.key == root.pid } } ?? [:]
      let load = Who.loads([:], own, seconds: 0).first
      print(load.map { "\($0.title)|\($0.canStop)" } ?? "none")
      if let load { print(Stopper.stop(load)) }
      return
    }
    [jobs, spoken, batteries, hours, who, arguments, stops, real].forEach { $0() }
    print(failed == 0 ? "ok" : "\(failed) failed")
  }
}
"""


@pytest.fixture(scope="module")
def tool(tmp_path_factory):
    folder = tmp_path_factory.mktemp("vitals")
    (folder / "Check.swift").write_text(CHECK)
    done = subprocess.run(
        ["xcrun", "swiftc", "-parse-as-library", str(desktop.SOURCE / "Vitals.swift"),
         str(folder / "Check.swift"), "-o", str(folder / "check")],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-3000:]
    return folder / "check"


def test_what_the_numbers_mean(tool):
    out = subprocess.run([str(tool)], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().endswith("ok"), out.stdout + out.stderr[-2000:]
    used = int(next(x for x in out.stdout.splitlines() if x.startswith("memory")).split()[1])
    # The app and the engine measure memory each their own way. They must agree.
    assert abs(used - macapps.memory().used) < 1.5 * 2**30


def start(folder, code, name="pytest"):
    """A real program of ours, in a project folder."""
    folder.mkdir()
    script = folder / name
    script.write_text(textwrap.dedent(code))
    child = subprocess.Popen([sys.executable, str(script)], cwd=folder, stdout=subprocess.PIPE,
                             text=True, start_new_session=True)
    assert child.stdout.readline().strip() == "ready"
    return child


def stop(tool, child):
    out = subprocess.run([str(tool), "stop", str(child.pid)], capture_output=True, text=True,
                         timeout=60)
    return out.stdout.split()


def test_stop_is_control_c(tool, tmp_path):
    # A program started in the background would ignore Control-C from birth.
    child = start(tmp_path / "shop", """
        import signal, time
        signal.signal(signal.SIGINT, signal.default_int_handler)
        print("ready", flush=True)
        try:
            time.sleep(60)
        except KeyboardInterrupt:
            open("saved", "w").close()
    """)
    out = stop(tool, child)
    assert out[-1] in {"stopped", "gone"} and "Tests|true" in " ".join(out)
    child.wait(10)
    assert (tmp_path / "shop/saved").exists()       # it had time to clean up


def test_stop_asks_twice_and_never_forces(tool, tmp_path):
    child = start(tmp_path / "stubborn", """
        import signal, time
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        print("ready", flush=True)
        time.sleep(60)
    """)
    try:
        assert stop(tool, child)[-1] == "still"
        assert child.poll() is None
    finally:
        child.kill()
        child.wait(10)


def test_stop_leaves_other_programs_alone(tool, tmp_path):
    child = start(tmp_path / "training", """
        import time
        print("ready", flush=True)
        time.sleep(60)
    """, name="train.py")
    try:
        assert "changed" in stop(tool, child)[-1]
        time.sleep(0.3)
        assert child.poll() is None
    finally:
        os.kill(child.pid, signal.SIGTERM)
        child.wait(10)
