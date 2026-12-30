import Darwin
import Foundation
import IOKit
import IOKit.ps

// What the Mac is doing right now: heat, battery, memory, and who's behind it.
// Everything here only reads, needs no password, and answers nil when a Mac
// can't say. The one thing that acts is Stop, at the end. No SwiftUI, so the
// tests can compile this file by itself.

// MARK: - Readings

struct Battery: Codable, Equatable {
  var percent: Double
  var plugged: Bool
  var charging: Bool
  var minutes: Int?  // left, or until it's full; macOS needs a while to know
  var health: Double?  // 0.9: holds 90% of what it did when new
  var cycles: Int?
  var left: Double?  // watt-hours still in it
  var watts: Double?  // what the whole Mac draws

  var low: Bool { !plugged && percent <= 20 }
}

struct MemoryUse: Codable, Equatable {
  var used: Int64
  var total: Int64
  var pressure: Int  // 1 normal, 2 warning, 4 critical: macOS's own verdict
  var available: Int64 { max(0, total - used) }
}

struct Reading: Codable, Equatable {
  var date: Date
  var heat: Double?  // Celsius
  var thermal: Int  // 0 nominal to 3 critical
  var memory: MemoryUse?
  var battery: Battery?
}

enum Sensors {
  static func read() -> Reading {
    Reading(
      date: Date(), heat: temperature(), thermal: ProcessInfo.processInfo.thermalState.rawValue,
      memory: memory(), battery: battery())
  }

  // MARK: Heat

  private typealias Make = @convention(c) (CFAllocator?) -> Unmanaged<AnyObject>?
  private typealias Match = @convention(c) (AnyObject, CFDictionary) -> Int32
  private typealias List = @convention(c) (AnyObject) -> Unmanaged<CFArray>?
  private typealias Property = @convention(c) (AnyObject, CFString) -> Unmanaged<AnyObject>?
  private typealias Event = @convention(c) (AnyObject, Int64, Int32, Int64) -> Unmanaged<AnyObject>?
  private typealias Value = @convention(c) (AnyObject, Int32) -> Double

  /// The chip's own sensors. These functions aren't in Apple's headers, so each
  /// is looked up by name: a macOS without them only loses the exact number.
  private static let chip: (sensors: [AnyObject], read: (AnyObject) -> Double?)? = {
    let kit = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW)
    func find<T>(_ name: String, _ type: T.Type) -> T? {
      dlsym(kit, name).map { unsafeBitCast($0, to: type) }
    }
    guard let make = find("IOHIDEventSystemClientCreate", Make.self),
      let match = find("IOHIDEventSystemClientSetMatching", Match.self),
      let list = find("IOHIDEventSystemClientCopyServices", List.self),
      let property = find("IOHIDServiceClientCopyProperty", Property.self),
      let event = find("IOHIDServiceClientCopyEvent", Event.self),
      let value = find("IOHIDEventGetFloatValue", Value.self),
      let client = make(nil)?.takeRetainedValue()
    else { return nil }
    _ = match(client, ["PrimaryUsagePage": 0xff00, "PrimaryUsage": 5] as CFDictionary)
    let all = (list(client)?.takeRetainedValue() as? [AnyObject]) ?? []
    let dies = all.filter {
      let name = property($0, "Product" as CFString)?.takeRetainedValue() as? String ?? ""
      return name.contains("tdie") || name.contains("SOC MTR") || name.contains("ACC MTR")
    }
    guard !dies.isEmpty else { return nil }
    // The client has to outlive its sensors.
    return (
      dies,
      { [client] sensor in
        withExtendedLifetime(client) {
          event(sensor, 15, 0, 0).map { value($0.takeRetainedValue(), 15 << 16) }
        }
      }
    )
  }()

  static func temperature() -> Double? {
    guard let chip else { return nil }
    return typical(chip.sensors.compactMap(chip.read))
  }

  /// One number for many sensors. Broken ones say -1.5 or 0, and a single hot
  /// spot jumps around, so: the average of the hotter half.
  static func typical(_ values: [Double]) -> Double? {
    let real = values.filter { $0 > 10 && $0 < 130 }.sorted(by: >)
    guard !real.isEmpty else { return nil }
    let hot = real.prefix(max(1, real.count / 2))
    return hot.reduce(0, +) / Double(hot.count)
  }

  // MARK: Battery

  static func battery() -> Battery? {
    guard let blob = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
      let list = IOPSCopyPowerSourcesList(blob)?.takeRetainedValue() as? [AnyObject]
    else { return nil }
    let sources = list.compactMap {
      IOPSGetPowerSourceDescription(blob, $0)?.takeUnretainedValue() as? [String: Any]
    }
    let service = IOServiceGetMatchingService(0, IOServiceMatching("AppleSmartBattery"))
    defer { if service != 0 { IOObjectRelease(service) } }
    func raw(_ key: String) -> Any? {
      service == 0
        ? nil : IORegistryEntryCreateCFProperty(service, key as CFString, nil, 0)?.takeRetainedValue()
    }
    return battery(sources, raw)
  }

  static func battery(_ sources: [[String: Any]], _ raw: (String) -> Any?) -> Battery? {
    // A desktop with a UPS has a power source too, but no battery.
    guard
      let source = sources.first(where: {
        $0["Type"] as? String == "InternalBattery" && $0["Is Present"] as? Bool != false
      }), let now = number(source["Current Capacity"]),
      let most = number(source["Max Capacity"]), most > 0
    else { return nil }
    let plugged = source["Power Source State"] as? String == "AC Power"
    let charging = plugged && source["Is Charging"] as? Bool == true
    let time = number(source[plugged ? "Time to Full Charge" : "Time to Empty"]).map(Int.init)
    let known = time.map { $0 > 0 && $0 < 60 * 48 } ?? false
    var battery = Battery(
      percent: min(100, max(0, now / most * 100)), plugged: plugged, charging: charging,
      minutes: known && (charging || !plugged) ? time : nil)
    if let design = number(raw("DesignCapacity")), design > 0,
      let holds = number(raw("NominalChargeCapacity")) ?? number(raw("AppleRawMaxCapacity")),
      holds > design * 0.05
    {
      battery.health = min(1, holds / design)
    }
    battery.cycles = number(raw("CycleCount")).map(Int.init)
    if let volts = number(raw("Voltage")), volts > 0 {
      battery.left = number(raw("AppleRawCurrentCapacity")).map { $0 * volts / 1e6 }
      if !plugged, let amps = number(raw("InstantAmperage")), amps < 0 {
        battery.watts = -amps * volts / 1e6
      }
    }
    return battery
  }

  /// A negative current can come back as a huge unsigned number.
  static func number(_ value: Any?) -> Double? {
    (value as? NSNumber).map { Double($0.int64Value) }
  }

  // MARK: Memory

  /// The same sum as macapps.py, so both say the same number.
  static func memory() -> MemoryUse? {
    var stats = vm_statistics64()
    var count = mach_msg_type_number_t(
      MemoryLayout<vm_statistics64>.stride / MemoryLayout<integer_t>.stride)
    let host = mach_host_self()
    defer { mach_port_deallocate(mach_task_self_, host) }
    let done = withUnsafeMutablePointer(to: &stats) {
      $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
        host_statistics64(host, HOST_VM_INFO64, $0, &count)
      }
    }
    guard done == KERN_SUCCESS else { return nil }
    let pages =
      Int64(stats.internal_page_count) - Int64(stats.purgeable_count) + Int64(stats.wire_count)
      + Int64(stats.compressor_page_count)
    var level: Int32 = 1
    var size = MemoryLayout<Int32>.size
    sysctlbyname("kern.memorystatus_vm_pressure_level", &level, &size, nil, 0)
    let total = Int64(ProcessInfo.processInfo.physicalMemory)
    return MemoryUse(
      used: min(total, max(0, pages * Int64(getpagesize()))), total: total, pressure: Int(level))
  }
}

// MARK: - What it means

/// A value on Overview, said in words. `alert` is for what's worth acting on.
struct Verdict: Equatable {
  var word: String
  var title: String
  var alert = false
}

enum Verdicts {
  /// macOS's own verdict comes first. The number only separates cool from warm.
  static func heat(_ celsius: Double?, thermal: Int) -> Verdict {
    if thermal >= 2 { return Verdict(word: "Too hot", title: "Too hot", alert: true) }
    if thermal == 1 { return Verdict(word: "Warm", title: "Running warm", alert: true) }
    guard let celsius else { return Verdict(word: "Normal", title: "Running normally") }
    if celsius >= 95 { return Verdict(word: "Hot", title: "Running hot", alert: true) }
    if celsius >= 80 { return Verdict(word: "Warm", title: "Running warm") }
    if celsius >= 55 { return Verdict(word: "Normal", title: "Running normally") }
    return Verdict(word: "Cool", title: "Nice and cool")
  }

  /// A Mac uses the memory it has. It's only a problem when macOS says so.
  static func memory(_ use: MemoryUse) -> Verdict {
    if use.pressure >= 4 {
      return Verdict(word: "Very low", title: "Memory is very low", alert: true)
    }
    if use.pressure >= 2 {
      return Verdict(word: "Running low", title: "Memory is running low", alert: true)
    }
    return use.available * 4 >= use.total
      ? Verdict(word: "Plenty left", title: "Plenty of memory")
      : Verdict(word: "Well used", title: "Memory is well used")
  }

  static func battery(_ battery: Battery) -> Verdict {
    if battery.charging {
      let time = battery.minutes.map { "Full in " + brief($0) }
      return Verdict(
        word: time ?? "Charging", title: battery.minutes.map { "Full in " + long($0) } ?? "Charging")
    }
    if battery.plugged { return Verdict(word: "Plugged in", title: "Plugged in") }
    let time = battery.minutes.map { brief($0) + " left" }
    return Verdict(
      word: time ?? "On battery", title: battery.minutes.map { long($0) + " left" } ?? "On battery",
      alert: battery.low)
  }

  static func brief(_ minutes: Int) -> String {
    let (hours, rest) = minutes.quotientAndRemainder(dividingBy: 60)
    return hours == 0 ? "\(rest) min" : rest == 0 ? "\(hours) h" : "\(hours) h \(rest) min"
  }

  static func long(_ minutes: Int) -> String {
    let (hours, rest) = minutes.quotientAndRemainder(dividingBy: 60)
    let words = [(hours, "hour"), (rest, "minute")].filter { $0.0 > 0 }
      .map { "\($0.0) \($0.1)\($0.0 == 1 ? "" : "s")" }
    return words.isEmpty ? "Less than a minute" : words.joined(separator: " ")
  }

  /// Minutes of battery you'd have back without something that draws `watts`.
  static func cost(_ watts: Double, _ battery: Battery) -> Int? {
    guard !battery.plugged, let left = battery.left, let all = battery.watts, all > 0.5, left > 0,
      watts > 0
    else { return nil }
    // The rest of the Mac never drops to nothing.
    let rest = max(all - watts, all * 0.15)
    return Int(((left / rest - left / all) * 60).rounded())
  }
}

// MARK: - The last hour

/// Readings while Epura was open. Where it wasn't, or the Mac slept, there's a
/// gap, and the graph shows one.
struct LastHour: Codable {
  private(set) var readings: [Reading] = []
  static let length: TimeInterval = 3600
  static let gap: TimeInterval = 180

  mutating func add(_ reading: Reading) {
    // Two for the same moment, or a clock that was set back.
    readings.removeAll { $0.date >= reading.date }
    readings.append(reading)
    trim(reading.date)
  }

  mutating func trim(_ now: Date) {
    readings.removeAll { now.timeIntervalSince($0.date) > Self.length || $0.date > now }
  }

  struct Point: Equatable, Identifiable {
    let date: Date
    let value: Double
    let stretch: Int  // a line is drawn only within one
    var id: Date { date }
  }

  /// One point for every few seconds, averaged, so the line is calm.
  func points(_ value: (Reading) -> Double?) -> [Point] {
    let age = readings.last.flatMap { l in readings.first.map { l.date.timeIntervalSince($0.date) } }
    let step: TimeInterval = age ?? 0 < 60 ? 1 : age ?? 0 < 300 ? 4 : 20
    var out: [Point] = []
    var stretch = 0
    var bucket: [(Date, Double)] = []
    func close() {
      guard let last = bucket.last else { return }
      out.append(
        Point(
          date: last.0, value: bucket.reduce(0) { $0 + $1.1 } / Double(bucket.count),
          stretch: stretch))
      bucket = []
    }
    for reading in readings {
      guard let number = value(reading) else { continue }
      if let first = bucket.first, reading.date.timeIntervalSince(first.0) >= step { close() }
      if let before = bucket.last?.0 ?? out.last?.date,
        reading.date.timeIntervalSince(before) > Self.gap
      {
        close()
        stretch += 1
      }
      bucket.append((reading.date, number))
    }
    close()
    return out
  }

  /// How far back the graph goes, in minutes that divide well: a new line would
  /// be a sliver in an empty hour.
  func minutes(_ now: Date) -> Int {
    let age = readings.first.map { now.timeIntervalSince($0.date) / 60 } ?? 0
    return [10, 20, 40, 60].first { Double($0) >= age } ?? 60
  }
}

// MARK: - Who's behind it

struct Running: Equatable {
  var pid: Int32
  var parent: Int32
  var started: UInt64  // microseconds; with the pid it names one process for good
  var exe: String
  var owner: Int32  // the app macOS holds responsible
  var energy: Double  // joules since it started
  var cpu: Double  // seconds since it started
  var memory: Int64
  var graphics: Double = 0  // seconds of the graphics chip since it started
  var arguments: [String] = []
  var folder = ""

  var name: String { (exe as NSString).lastPathComponent }
  var born: Date { Date(timeIntervalSince1970: Double(started) / 1e6) }
}

/// Everything one app, agent or command does, helpers included.
struct Load: Identifiable, Equatable {
  enum Kind: Equatable { case app, agent, job, command }
  var id: String
  var kind: Kind
  var title: String
  var note: String
  var icon: String  // an app to borrow it from
  var root: Int32
  var started: UInt64
  var app: Int32  // the app to bring to the front, 0 for none
  var folder: String
  var watts: Double
  var memory: Int64
  var count: Int
  var agent: Int32 = 0  // the coding agent that started it

  var born: Date { Date(timeIntervalSince1970: Double(started) / 1e6) }
  var canStop: Bool { kind == .job }
  /// "tests in photo-sorter", for the middle of a sentence.
  var inline: String { kind == .job ? title.prefix(1).lowercased() + title.dropFirst() : title }
}

/// What a command line is doing, for the few kinds that can safely be started
/// again. Only the program itself counts: `grep pytest` isn't a test run.
enum Job: String {
  case tests = "Tests"
  case build = "Build"
  case server = "Dev server"

  /// Stopping these halfway could leave something half done.
  private static let careful: Set<String> = [
    "install", "deploy", "publish", "migrate", "push", "upload", "release", "uninstall", "archive",
    "clean", "apply", "sync", "db:migrate", "notarize",
  ]
  private static let shells: Set<String> = ["sh", "bash", "zsh", "fish", "dash", "env", "time", "nice"]

  static func of(_ arguments: [String]) -> Job? {
    var words = arguments
    // npm and others replace their arguments with one line of text.
    if words.count == 1 { words = words[0].split(separator: " ").map(String.init) }
    guard var program = words.first.map(base) else { return nil }
    var rest = Array(words.dropFirst())
    if program.hasPrefix("python") || program == "Python" {
      while let first = rest.first, first.hasPrefix("-"), first != "-m", first != "-c" {
        rest.removeFirst(min(rest.count, ["-X", "-W"].contains(first) ? 2 : 1))
      }
      if rest.first == "-c" { return nil }
      if rest.first == "-m" { rest.removeFirst() }
    } else if ["node", "ruby", "bun", "deno"].contains(program) {
      while rest.first?.hasPrefix("-") == true { rest.removeFirst() }
    } else if shells.contains(program) {
      return nil
    }
    if ["node", "ruby", "deno"].contains(program) || program.lowercased().hasPrefix("python") {
      guard let script = rest.first else { return nil }
      program = base(script)
      rest.removeFirst()
    }
    if ["uv", "poetry", "npx", "bunx", "pnpx", "bundle"].contains(program) {
      if ["run", "exec"].contains(rest.first) { rest.removeFirst() }
      while rest.first?.hasPrefix("-") == true { rest.removeFirst() }
      guard let next = rest.first else { return nil }
      program = base(next)
      rest.removeFirst()
    }
    for end in [".js", ".mjs", ".cjs", ".py"] where program.hasSuffix(end) {
      program.removeLast(end.count)
    }
    let plain = rest.map { $0.lowercased() }
    if plain.contains(where: { word in
      careful.contains(word) || careful.contains { word.hasPrefix($0 + ":") || word.hasSuffix(":" + $0) }
    }) { return nil }
    let first = plain.first { !$0.hasPrefix("-") } ?? ""
    switch program {
    case "pytest", "py.test", "unittest", "jest", "vitest", "mocha", "rspec", "tox", "nox", "ava":
      return .tests
    case "playwright": return first == "test" ? .tests : nil
    case "npm", "npm-cli", "yarn", "pnpm", "bun":
      let script = first == "run" || first == "run-script" ? plain.dropFirst().first ?? "" : first
      if script == "test" || script.hasPrefix("test:") || script == "t" { return .tests }
      if script == "build" || script.hasPrefix("build:") { return .build }
      if ["dev", "start", "serve"].contains(script) || script.hasPrefix("dev:") { return .server }
      return nil
    case "go", "cargo", "swift":
      if first == "test" || first == "nextest" { return .tests }
      return ["build", "check", "clippy", "b", "vet"].contains(first) ? .build : nil
    case "xcodebuild": return plain.contains("test") ? .tests : .build
    case "gradle", "gradlew", "mvn", "mvnw":
      return plain.contains("test") ? .tests : .build
    case "make", "gmake", "ninja", "tsc", "webpack", "rollup", "esbuild":
      if plain.contains("serve") { return .server }
      return first == "test" || first == "check" ? .tests : .build
    case "vite", "next", "astro", "nuxt": return first == "build" ? .build : .server
    case "http.server", "uvicorn", "gunicorn": return .server
    case "flask": return first == "run" ? .server : nil
    case "manage": return first == "runserver" ? .server : first == "test" ? .tests : nil
    default: return nil
    }
  }

  private static func base(_ word: String) -> String { (word as NSString).lastPathComponent }
}

enum Who {
  /// Coding agents by the name of the program they run.
  static func agent(_ process: Running) -> String? {
    let script = process.name == "node" ? process.arguments.dropFirst().first ?? "" : ""
    switch process.name {
    case "claude": return "Claude Code"
    case "codex": return "Codex"
    case "cursor-agent": return "Cursor"
    case "gemini": return "Gemini"
    case "opencode": return "OpenCode"
    case "aider": return "Aider"
    default:
      if script.contains("claude-code/") { return "Claude Code" }
      if script.contains("@openai/codex") { return "Codex" }
      return script.contains("gemini-cli") ? "Gemini" : nil
    }
  }

  /// macOS's own helpers. Forty names nobody knows are one line.
  static func system(_ exe: String) -> Bool {
    let own = ["/System/", "/usr/libexec/", "/usr/sbin/", "/Library/Apple/"]
    return own.contains { exe.hasPrefix($0) } && !exe.hasPrefix("/System/Applications/")
      && !exe.hasPrefix("/System/Volumes/Preboot/Cryptexes/App/System/Applications/")
      && !exe.contains("/Finder.app/")
  }

  /// What a fully busy graphics chip draws. The energy each program is charged
  /// for leaves graphics out, so on battery it's what's left of the whole Mac's
  /// draw after the processor and `rest` for the screen and everything else.
  static func graphicsWatts(_ all: Double?, processor: Double, busy: Double) -> Double? {
    let rest = 5.0
    guard let all, busy > 0.2 else { return nil }
    return min(80, max(3, (all - processor - rest) / busy))
  }

  private static let shells: Set<String> = [
    "sh", "bash", "zsh", "fish", "dash", "login", "tmux", "screen", "-zsh", "-bash",
  ]

  /// The outermost app a program is part of.
  static func bundle(_ exe: String) -> String? {
    guard let range = exe.range(of: ".app/") else { return nil }
    return String(exe[..<range.lowerBound]) + ".app"
  }

  static func title(_ app: String) -> String {
    ((app as NSString).lastPathComponent as NSString).deletingPathExtension
  }

  /// "photo-sorter", or nothing for a command run in the home folder.
  static func project(_ folder: String, home: String = NSHomeDirectory(), git: (String) -> Bool)
    -> String
  {
    guard folder.hasPrefix(home + "/") || folder.hasPrefix("/Volumes/") else { return "" }
    // Run in a folder inside the project, it still belongs to the project.
    var at = folder
    while at.count > home.count + 1, at != "/", !at.hasSuffix("/Volumes") {
      if git(at) { return (at as NSString).lastPathComponent }
      at = (at as NSString).deletingLastPathComponent
    }
    return (folder as NSString).lastPathComponent
  }

  /// Puts every process with the test run, agent, command or app it works for.
  /// `before` is the same Mac `seconds` earlier: the difference is the load.
  static func loads(
    _ before: [Int32: Running], _ now: [Int32: Running], seconds: Double, power: Double? = nil,
    git: (String) -> Bool = { FileManager.default.fileExists(atPath: $0 + "/.git") }
  ) -> [Load] {
    var made: [String: Load] = [:]
    /// Watts for the processor, and the part of the graphics chip it kept busy.
    func work(_ process: Running) -> (Double, Double) {
      guard seconds > 0 else { return (0, 0) }
      guard let old = before[process.pid], old.started == process.started else {
        let new = Date().timeIntervalSince(process.born) < seconds * 2  // started since
        return new ? (process.energy / seconds, min(1, process.graphics / seconds)) : (0, 0)
      }
      let joules = process.energy - old.energy
      // Without an energy meter (Intel), a busy core is about 5 watts.
      let used = process.energy > 0 ? joules : (process.cpu - old.cpu) * 5
      return (max(0, used) / seconds, min(1, max(0, process.graphics - old.graphics) / seconds))
    }
    let works = now.mapValues(work)
    let busy = works.values.reduce(0) { $0 + $1.1 }
    let full = graphicsWatts(power, processor: works.values.reduce(0) { $0 + $1.0 }, busy: busy) ?? 12
    for process in now.values {
      // From the process up to its app.
      var chain = [process]
      while let above = now[chain[chain.count - 1].parent], above.pid > 1, chain.count < 64,
        !chain.contains(where: { $0.pid == above.pid })
      {
        chain.append(above)
      }
      chain.reverse()
      var root = process
      var kind = Load.Kind.app
      var title = ""
      // A test run belongs to the agent above it. An agent below a dev server
      // isn't part of the server.
      let last = chain.lastIndex { Self.agent($0) != nil }
      let agent = last.map { chain[$0] }
      let job = chain[(last.map { $0 + 1 } ?? 0)...].first { Job.of($0.arguments) != nil }
      let shell = chain.firstIndex { shells.contains($0.name) }
      let owner = now[process.owner] ?? process
      // The app at the top: Claude, not the small claude.app it runs agents with.
      let above = chain.first { bundle($0.exe) != nil && Self.agent($0) == nil }
      let mine = bundle(owner.exe) != nil && Self.agent(owner) == nil ? owner : nil
      let host = agent != nil || job != nil || shell != nil ? above ?? mine : mine ?? above
      let home = (host ?? (bundle(owner.exe) == nil ? nil : owner)).flatMap { bundle($0.exe) }
      func place(_ what: String, _ of: Running) -> String {
        let project = Self.project(of.folder, git: git)
        return project.isEmpty ? what : what + " in " + project
      }
      if let job, let what = Job.of(job.arguments) {
        (root, kind, title) = (job, .job, place(what.rawValue, job))
      } else if let agent, let name = Self.agent(agent) {
        (root, kind, title) = (agent, .agent, place(name, agent))
      } else if let shell, let command = chain[shell...].first(where: { !shells.contains($0.name) }),
        bundle(command.exe) == nil || bundle(command.exe) == home || command.name == "Python"
      {
        (root, kind, title) = (command, .command, place(command.name, command))
      } else if system(owner.exe) && system(process.exe) {
        title = "macOS"
      } else if let home {
        root = host ?? owner
        title = Self.title(home)
      } else {
        title = process.name
      }
      let id = title == "macOS" ? title : kind == .app ? (home ?? process.exe) : "\(root.pid)-\(root.started)"
      let (processor, graphics) = works[process.pid] ?? (0, 0)
      let watts = processor + graphics * full
      var load =
        made[id]
        ?? Load(
          id: id, kind: kind, title: title, note: "", icon: title == "macOS" ? "macOS" : home ?? "", root: root.pid,
          started: root.started, app: title == "macOS" ? 0 : host?.pid ?? 0, folder: root.folder, watts: 0,
          memory: 0, count: 0)
      if load.count == 0 {
        load.agent = kind == .job || kind == .command ? agent?.pid ?? 0 : 0
        let by = agent.flatMap(Self.agent) ?? home.map(Self.title)
        switch kind {
        case .job, .command: load.note = by.map { "Started by " + $0 } ?? "Runs in the background"
        case .agent: load.note = home.map { "In " + Self.title($0) } ?? "Coding agent"
        case .app:
          load.note = title == "macOS" ? "What the system does for you" : home == nil ? "Runs in the background" : "App"
        }
      }
      load.watts += watts
      load.memory += process.memory
      load.count += 1
      made[id] = load
    }
    return made.values.sorted { ($0.watts, $0.id) > ($1.watts, $1.id) }
  }

  /// Everything a load is made of at this moment.
  static func members(of root: Running, _ now: [Int32: Running]) -> [Running] {
    now.values.filter { process in
      var at = process
      for _ in 0..<64 {
        if at.pid == root.pid { return true }
        guard let above = now[at.parent], above.pid > 1 else { return false }
        at = above
      }
      return false
    }
  }
}

/// Reads your own processes. macOS doesn't let an app measure other users'.
final class Processes {
  private typealias Responsible = @convention(c) (Int32) -> Int32
  private static let responsible: Responsible? = dlsym(
    UnsafeMutableRawPointer(bitPattern: -2), "responsibility_get_pid_responsible_for_pid"
  ).map { unsafeBitCast($0, to: Responsible.self) }
  private static let tick: Double = {
    var base = mach_timebase_info()
    mach_timebase_info(&base)
    return Double(base.numer) / Double(max(1, base.denom)) / 1e9
  }()

  /// Seconds of the graphics chip each process has used, on Apple silicon.
  static func graphics() -> [Int32: Double] {
    var out: [Int32: Double] = [:]
    var chips: io_iterator_t = 0
    IOServiceGetMatchingServices(0, IOServiceMatching("IOAccelerator"), &chips)
    defer { IOObjectRelease(chips) }
    while case let chip = IOIteratorNext(chips), chip != 0 {
      defer { IOObjectRelease(chip) }
      var users: io_iterator_t = 0
      guard IORegistryEntryGetChildIterator(chip, kIOServicePlane, &users) == KERN_SUCCESS else {
        continue
      }
      defer { IOObjectRelease(users) }
      while case let user = IOIteratorNext(users), user != 0 {
        defer { IOObjectRelease(user) }
        func ask(_ key: String) -> Any? {
          IORegistryEntryCreateCFProperty(user, key as CFString, nil, 0)?.takeRetainedValue()
        }
        guard let pid = creator(ask("IOUserClientCreator") as? String),
          let usage = ask("AppUsage") as? [[String: Any]]
        else { continue }
        out[pid, default: 0] += usage.reduce(0) {
          $0 + ((($1["accumulatedGPUTime"] as? NSNumber)?.doubleValue ?? 0) / 1e9)
        }
      }
    }
    return out
  }

  /// "pid 123, Safari"
  static func creator(_ text: String?) -> Int32? {
    guard let text, text.hasPrefix("pid ") else { return nil }
    return Int32(text.dropFirst(4).prefix { $0.isNumber })
  }

  /// What never changes about a process is asked once.
  private var known: [Int32: Running] = [:]

  func all() -> [Int32: Running] {
    var pids = [Int32](repeating: 0, count: 8192)
    let count = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<Int32>.size))
    var out: [Int32: Running] = [:]
    for pid in pids.prefix(max(0, Int(count))) where pid > 1 {
      if let process = Self.one(pid, known: known[pid]) { out[pid] = process }
    }
    for (pid, seconds) in Self.graphics() { out[pid]?.graphics = seconds }
    known = out
    return out
  }

  static func one(_ pid: Int32, known: Running? = nil) -> Running? {
    var info = proc_bsdinfo()
    let size = Int32(MemoryLayout<proc_bsdinfo>.size)
    guard proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, size) == size,
      info.pbi_uid == getuid(), info.pbi_status != UInt32(SZOMB)
    else { return nil }
    let started = info.pbi_start_tvsec * 1_000_000 + info.pbi_start_tvusec
    var usage = rusage_info_v6()
    func ask(_ version: Int32) -> Bool {
      withUnsafeMutablePointer(to: &usage) {
        $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) {
          proc_pid_rusage(pid, version, $0) == 0
        }
      }
    }
    guard ask(RUSAGE_INFO_V6) || ask(RUSAGE_INFO_V4) else { return nil }
    var process: Running
    if let known, known.started == started, known.parent == Int32(info.pbi_ppid) {
      process = known
    } else {
      var path = [CChar](repeating: 0, count: 4096)
      proc_pidpath(pid, &path, 4096)
      let owner = responsible?(pid) ?? 0
      process = Running(
        pid: pid, parent: Int32(info.pbi_ppid), started: started, exe: String(cString: path),
        owner: owner > 0 ? owner : pid, energy: 0, cpu: 0, memory: 0,
        arguments: arguments(pid), folder: folder(pid))
    }
    // A shell becomes the program it runs (exec) and keeps its number.
    if Date().timeIntervalSince(process.born) < 60 {
      var path = [CChar](repeating: 0, count: 4096)
      proc_pidpath(pid, &path, 4096)
      process.exe = String(cString: path)
      process.arguments = arguments(pid)
      process.folder = folder(pid)
    }
    process.energy = Double(usage.ri_energy_nj) / 1e9
    process.cpu = Double(usage.ri_user_time + usage.ri_system_time) * tick
    process.memory = Int64(clamping: usage.ri_phys_footprint)
    return process
  }

  private static func folder(_ pid: Int32) -> String {
    var info = proc_vnodepathinfo()
    let size = Int32(MemoryLayout<proc_vnodepathinfo>.size)
    guard proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, &info, size) == size else { return "" }
    return withUnsafeBytes(of: &info.pvi_cdir.vip_path) {
      String(cString: $0.bindMemory(to: CChar.self).baseAddress!)
    }
  }

  private static func arguments(_ pid: Int32) -> [String] {
    var name = [CTL_KERN, KERN_PROCARGS2, pid]
    var size = 0
    guard sysctl(&name, 3, nil, &size, nil, 0) == 0, size > 4 else { return [] }
    var bytes = [UInt8](repeating: 0, count: size)
    guard sysctl(&name, 3, &bytes, &size, nil, 0) == 0, size > 4 else { return [] }
    return split(Array(bytes.prefix(size)))
  }

  /// A count, the program's path, padding, then each argument. After those
  /// comes the environment, which can hold passwords, so it stops before that.
  static func split(_ bytes: [UInt8]) -> [String] {
    guard bytes.count > 4 else { return [] }
    let count = bytes.prefix(4).enumerated().reduce(0) { $0 | Int($1.element) << (8 * $1.offset) }
    guard count > 0, count < 100_000 else { return [] }
    var at = 4
    while at < bytes.count, bytes[at] != 0 { at += 1 }
    while at < bytes.count, bytes[at] == 0 { at += 1 }
    var out: [String] = []
    while out.count < min(count, 40), at < bytes.count {
      let end = bytes[at...].firstIndex(of: 0) ?? bytes.count
      out.append(String(decoding: bytes[at..<end], as: UTF8.self))
      at = end + 1
    }
    return out
  }
}

// MARK: - Stop

/// Stops a test run, build or dev server the way Control-C does, then asks once
/// more politely. There is no force: what doesn't want to stop keeps running.
enum Stopper {
  enum Answer: Equatable { case stopped, gone, changed, still }

  static func stop(
    _ load: Load, processes: () -> [Int32: Running] = { Processes().all() },
    send: (Int32, Int32) -> Void = { kill($0, $1) },
    wait: (Double) -> Void = { Thread.sleep(forTimeInterval: $0) }
  ) -> Answer {
    let now = processes()
    // The number may belong to something else by now.
    guard let root = now[load.root], root.started == load.started else { return .gone }
    guard load.canStop, root.pid != getpid(), Job.of(root.arguments) != nil else { return .changed }
    let group = Who.members(of: root, now)
    // Never Epura itself, or an agent that happens to run inside it.
    guard !group.contains(where: { $0.pid == getpid() || Who.agent($0) != nil }) else {
      return .changed
    }
    func left() -> [Running] {
      let now = processes()
      return group.filter { now[$0.pid]?.started == $0.started }
    }
    send(root.pid, SIGINT)
    for _ in 0..<12 {
      wait(0.25)
      if left().isEmpty { return .stopped }
    }
    for process in left() { send(process.pid, SIGTERM) }
    for _ in 0..<20 {
      wait(0.25)
      if left().isEmpty { return .stopped }
    }
    return .still
  }
}
