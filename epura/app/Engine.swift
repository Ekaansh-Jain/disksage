import Foundation

struct Finding: Codable, Identifiable, Equatable {
  let id, name, detail, group, path, original, action, blocked: String
  let size: Int64
  let direct: String  // the same item's id for deleting it at once, if that's allowed
  let safe: Bool
  let step: String
  let when: Double
  let part: Int64
  let tag: String
  let parent: String
  var mode = ""

  enum CodingKeys: String, CodingKey {
    case id, name, detail, group, path, original, action, blocked, size
    case direct, safe, step, when, part, tag, parent
  }

  var canSelect: Bool { !action.isEmpty }
  var permanent: Bool { action.contains("permanent") || action == "Run cleanup" }
  var date: Date? { when > 0 ? Date(timeIntervalSince1970: when) : nil }
}

struct Report: Codable {
  var rows: [Finding]
  let total, free: Int64
  let summary, home: String
  let series: [[Double]]
  var notice: String?  // something to say beside a list that's still good
}

struct Request {
  var mode: String
  var values: [String: Any] = [:]

  init(_ mode: String, _ values: [String: Any] = [:]) {
    self.mode = mode
    self.values = values
  }

  func data() throws -> Data {
    try JSONSerialization.data(
      withJSONObject: values.merging(["mode": mode, "stream": true]) { $1 })
  }
}

struct Progress: Decodable, Equatable {
  var files: Int?
  var bytes: Int64?
  var note: String?
  var done: Int?
  var of: Int?
}

struct Outcome: Decodable {
  let result: String
  let done: [String]
  let problems: [String]
  let freed: Int64
}

struct EngineError: LocalizedError {
  let errorDescription: String?
  init(_ text: String) { errorDescription = text }
}

/// One short-lived engine process per request, over private pipes.
enum Engine {
  enum Event {
    case progress(Progress)
    case row(Finding)
  }

  private struct Line: Decodable {
    var error: String?
    var progress: Progress?
    var row: Finding?
  }

  static func report(_ request: Request, _ onEvent: @escaping (Event) -> Void = { _ in })
    async throws -> Report
  {
    var report = try JSONDecoder().decode(Report.self, from: try await call(request, onEvent))
    for index in report.rows.indices { report.rows[index].mode = request.mode }
    return report
  }

  static func apply(
    _ request: Request, ids: [String], paths: [String] = [],
    _ onEvent: @escaping (Event) -> Void = { _ in }
  ) async throws -> Outcome {
    var request = request
    request.values["ids"] = ids
    request.values["paths"] = paths
    request.values["confirm"] = "yes"
    return try JSONDecoder().decode(Outcome.self, from: try await call(request, onEvent))
  }

  /// Settings change in two steps like everything else: list the change, then make it.
  static func change(_ request: Request, only path: String? = nil) async throws {
    let rows = try await report(request).rows.filter {
      $0.canSelect && (path == nil || $0.name == path)
    }
    guard let row = rows.first else {
      if path == nil { return }
      throw EngineError("Nothing changed. It may be on the list already.")
    }
    let outcome = try await apply(request, ids: [row.id])
    if outcome.done.isEmpty { throw EngineError(outcome.problems.first ?? outcome.result) }
  }

  /// Engines that only look. One that's changing something is never cut off.
  private static var looking: [ObjectIdentifier: Process] = [:]
  private static let lock = NSLock()

  /// Quitting: nobody is waiting for these answers any more.
  static func stopLooking() {
    lock.lock()
    defer { lock.unlock() }
    for process in looking.values where process.isRunning { process.terminate() }
  }

  private static func call(_ request: Request, _ onEvent: @escaping (Event) -> Void) async throws
    -> Data
  {
    let process = Process()
    let changes = request.values["confirm"] != nil
    if !changes { lock.withLock { looking[ObjectIdentifier(process)] = process } }
    defer { if !changes { lock.withLock { looking[ObjectIdentifier(process)] = nil } } }
    let task = Task.detached(priority: .userInitiated) {
      try Task.checkCancellation()
      return try run(process, try request.data(), request.mode, onEvent)
    }
    return try await withTaskCancellationHandler {
      try await task.value
    } onCancel: {
      task.cancel()
      if process.isRunning { process.terminate() }
    }
  }

  static func run(
    _ process: Process, _ body: Data, _ mode: String, _ onEvent: (Event) -> Void
  ) throws -> Data {
    let input = Pipe()
    let output = Pipe()
    let bundle = Bundle.main
    if let python = bundle.object(forInfoDictionaryKey: "Python") as? String,
      let root = bundle.object(forInfoDictionaryKey: "PackageRoot") as? String
    {
      process.executableURL = URL(fileURLWithPath: python)
      process.arguments = [
        "-I", "-c",
        "import sys;sys.path.insert(0,sys.argv[1]);from epura.desktop import main;main()", root,
      ]
    } else {
      process.executableURL = bundle.bundleURL.appendingPathComponent(
        "Contents/Helpers/EpuraEngine.app/Contents/MacOS/epura")
      process.arguments = ["--desktop"]
    }
    process.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
    var env = ProcessInfo.processInfo.environment
    env["PATH"] =
      (env["PATH"] ?? "/usr/bin:/bin")
      + ":/opt/homebrew/bin:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin:"
      + NSHomeDirectory() + "/.local/bin"
    env["EPURA_SIZER"] = bundle.executablePath
    process.environment = env
    process.standardInput = input
    process.standardOutput = output
    // An engine that stops early must not take the window with it.
    _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
    try process.run()
    // Cancelled in the moment before it started.
    if Task.isCancelled { process.terminate() }
    try input.fileHandleForWriting.write(contentsOf: body)
    try input.fileHandleForWriting.close()

    let decoder = JSONDecoder()
    var pending = Data()
    var last = Data()
    func handle(_ line: Data) {
      guard !line.isEmpty else { return }
      if let event = try? decoder.decode(Line.self, from: line) {
        if let progress = event.progress { return onEvent(.progress(progress)) }
        if var row = event.row {
          row.mode = mode
          return onEvent(.row(row))
        }
      }
      last = line
    }
    while true {
      let chunk = output.fileHandleForReading.availableData
      if chunk.isEmpty { break }
      pending.append(chunk)
      while let end = pending.firstIndex(of: 10) {
        handle(pending[pending.startIndex..<end])
        pending = Data(pending[pending.index(after: end)...])
      }
    }
    handle(pending)
    process.waitUntilExit()
    if process.terminationReason == .uncaughtSignal {
      // SIGTERM is this app changing its mind. Anything else went wrong.
      guard process.terminationStatus != SIGTERM else { throw CancellationError() }
      throw EngineError("Epura’s engine stopped unexpectedly. Try again.")
    }
    guard process.terminationStatus == 0 else {
      throw EngineError(
        "Epura couldn’t finish. Check folder access in System Settings, or reinstall Epura if its files have moved."
      )
    }
    if let problem = try? decoder.decode(Line.self, from: last).error { throw EngineError(problem) }
    return last
  }
}
