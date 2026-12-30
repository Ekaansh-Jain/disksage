import AppKit
import SwiftUI
import UniformTypeIdentifiers

enum Place: String, CaseIterable, Identifiable {
  case overview, agents, map, memory, cleanup, downloads, apps, compress
  case models, environments, projects, tools, history
  var id: String { rawValue }
  var title: String {
    switch self {
    case .overview: return "Overview"
    case .agents: return "Agents"
    case .map: return "Disk Map"
    case .memory: return "Memory"
    case .cleanup: return "Clean Up"
    case .downloads: return "Downloads"
    case .apps: return "Apps"
    case .compress: return "Compress"
    case .models: return "AI Models"
    case .environments: return "Venvs & Packages"
    case .projects: return "Projects"
    case .tools: return "Docker & Tools"
    case .history: return "History"
    }
  }
  var icon: String {
    switch self {
    case .overview: return "house"
    case .agents: return "sparkles"
    case .map: return "chart.pie"
    case .memory: return "cpu"
    case .cleanup: return "eraser"
    case .downloads: return "arrow.down.circle"
    case .apps: return "square.grid.2x2"
    case .compress: return "arrow.down.right.and.arrow.up.left"
    case .models: return "cube"
    case .environments: return "shippingbox"
    case .projects: return "folder"
    case .tools: return "terminal"
    case .history: return "clock"
    }
  }
  /// ⌘1 to ⌘0 in the sidebar's order, then ⌘Y for History, as in Safari. Memory
  /// and Agents came later and have letters, so the numbers stayed where people
  /// know them.
  var key: Character {
    if self == .memory { return "u" }
    if self == .agents { return "j" }
    let numbered = Place.allCases.filter { ![.memory, .agents].contains($0) }
    guard self != .history, let index = numbered.firstIndex(of: self) else { return "y" }
    return Character("\((index + 1) % 10)")
  }
}

extension Notification.Name {
  static let exclusions = Notification.Name("EpuraExclusions")  // the list in Settings changed
}

/// What the Settings window stores and every scan is asked with.
enum Defaults {
  static let minimum = "minimumMB"
  static let large = "largeMB"
  static let duplicate = "duplicateMB"
  static let ai = "labelWithAI"
  static let hidden = "lookInHiddenFolders"
  static let apps = "lookInAppFolders"
  static let drives = "lookOnDrives"

  /// What decides which things are big enough to list.
  static var sizes: String {
    [minimum, large, duplicate].map { "\(UserDefaults.standard.integer(forKey: $0))" }
      .joined(separator: " ")
  }

  /// The places Epura skips when it looks for projects, that you turned on.
  static var places: [String] {
    [(hidden, "hidden"), (apps, "apps"), (drives, "drives")]
      .filter { UserDefaults.standard.bool(forKey: $0.0) }.map(\.1)
  }

  static var scan: [String: Any] {
    let store = UserDefaults.standard
    func number(_ key: String, _ fallback: Int) -> Int {
      store.object(forKey: key) == nil ? fallback : store.integer(forKey: key)
    }
    return [
      "minimum": number(minimum, 20), "large": number(large, 200),
      "duplicate": number(duplicate, 50), "ai": store.bool(forKey: ai),
    ]
  }
}

/// Last results, so a screen opens with something on it while it looks again.
enum Remembered {
  private static var folder: URL? {
    guard
      let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
    else { return nil }
    let folder = base.appendingPathComponent("com.ekaanshjain.epura", isDirectory: true)
    try? FileManager.default.createDirectory(
      at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    return folder
  }

  /// Whether Epura has ever finished a scan for this person.
  static var any: Bool {
    guard let folder else { return false }
    return ["kinds", "growth", "cleanup"].contains {
      FileManager.default.fileExists(atPath: folder.appendingPathComponent($0 + ".json").path)
    }
  }

  static func load<T: Decodable>(_ type: T.Type, _ name: String) -> (T, Date)? {
    guard let url = folder?.appendingPathComponent(name + ".json"),
      let data = try? Data(contentsOf: url),
      let value = try? JSONDecoder().decode(type, from: data),
      let date = try? url.resourceValues(forKeys: [.contentModificationDateKey])
        .contentModificationDate
    else { return nil }
    return (value, date)
  }

  static func save<T: Encodable>(_ value: T, _ name: String) {
    guard let url = folder?.appendingPathComponent(name + ".json"),
      let data = try? JSONEncoder().encode(value)
    else { return }
    try? data.write(to: url, options: .atomic)
  }

  static func map() -> (DiskMap, Date)? {
    guard let url = folder?.appendingPathComponent("map.bin"),
      let data = try? Data(contentsOf: url), let map = DiskMap(saved: data),
      let date = try? url.resourceValues(forKeys: [.contentModificationDateKey])
        .contentModificationDate
    else { return nil }
    return (map, date)
  }

  static func save(_ map: DiskMap) {
    guard let url = folder?.appendingPathComponent("map.bin") else { return }
    try? map.saved().write(to: url, options: .atomic)
  }
}

struct Heading: Identifiable {
  let id: String
  let title: String
  let note: String
  let part: String  // the section this group is in; without one it is a section itself
  let color: Color?
  let rows: [Finding]
  let size: Int64

  init(
    _ title: String, id: String? = nil, note: String = "", part: String = "", color: Color? = nil,
    rows: [Finding], size: Int64? = nil
  ) {
    self.size = size ?? rows.reduce(0) { $0 + $1.size }
    self.id = id ?? title
    self.title = title
    self.note = note
    self.part = part
    self.color = color
    self.rows = rows
  }
}

/// Which items to tick for a wanted amount: least painful first, in the order
/// `epura need` uses.
enum Ladder {
  private static let steps = ["cache", "copy", "stale", "tooling", "recent", "models"]

  static func items(_ rows: [Finding]) -> [Finding] {
    rows.filter { $0.canSelect && steps.contains($0.step) }
  }

  /// Fill the amount from the easiest step up, with the smallest item that
  /// finishes the job rather than a 20 GB folder for the last gigabyte.
  static func pick(_ wanted: Int64, from rows: [Finding]) -> Set<String> {
    var got: Int64 = 0
    var ids: Set<String> = []
    for step in steps {
      var left = items(rows).filter { $0.step == step }.sorted { $0.size > $1.size }
      while got < wanted, !left.isEmpty {
        let index = left.lastIndex { $0.size >= wanted - got } ?? 0
        let item = left.remove(at: index)
        ids.insert(item.id)
        got += item.size
      }
    }
    return ids
  }
}

/// One screen's list: what was found, what's ticked, what's happening.
@MainActor final class ListModel: ObservableObject {
  let name: String
  let modes: [String]
  let scans: Bool
  @Published private(set) var rows: [Finding] = []
  @Published private(set) var summaries: [String: String] = [:]
  @Published private(set) var busy = false
  @Published private(set) var applying = false
  @Published private(set) var progress = Progress()
  @Published private(set) var updated: Date?
  @Published private(set) var looked = false  // there's an answer, now or from last time
  @Published private(set) var notice = ""
  private(set) var whole: [Finding] = []  // what the whole disk had, while a folder is shown
  @Published var problem = ""
  @Published var outcome: Outcome?
  @Published private(set) var told = ""  // the outcome in words
  @Published private(set) var stayed: [Stayed] = []  // what couldn't be done, and why
  @Published private(set) var trashed: Int64 = 0  // what the last run left in the Trash
  @Published private(set) var stuck: [Finding] = []  // the same, to try again
  @Published private(set) var moving: Set<String> = []  // being done, or waiting for it
  @Published private(set) var queue: [Batch] = []  // confirmed, not started
  private var finished = 0  // items done since the queue was last empty
  @Published var chosen: Set<String> = []
  @Published var focus: String?
  @Published var query = ""
  @Published var root = ""
  var onChange: () -> Void = {}
  var onApply: () -> Void = {}  // once, right after something was done
  var onDone: () -> Void = {}  // the same, for what the whole window shows
  private var touched = false
  private var fresh = false
  private var sized = ""  // the size settings it was last asked with
  var extra: [String: Any] = [:]  // what else its requests say
  private var task: Task<Void, Never>?
  private var turn = 0  // which look this is: the last one's rows may still be on their way
  private var cutShort = false  // a look was stopped to do something first

  /// What one confirmation covered.
  struct Batch {
    let items: [Finding]
    let direct: Bool
  }

  var waiting: Int { queue.reduce(0) { $0 + $1.items.count } }
  func isMoving(_ items: [Finding]) -> Bool { items.contains { moving.contains($0.id) } }

  /// Something that stayed where it was.
  struct Stayed: Identifiable {
    let id = UUID()
    let name: String
    let why: String
  }

  init(_ name: String, _ modes: [String], scans: Bool = false) {
    self.name = name
    self.modes = modes
    self.scans = scans
    if let (saved, date) = Remembered.load([String: Report].self, name) {
      show(modes.compactMap { mode in saved[mode].map { (mode, $0) } })
      updated = date
      looked = true
    }
  }

  var selected: [Finding] { rows.filter { chosen.contains($0.id) } }
  var selectedBytes: Int64 { rows.reduce(0) { chosen.contains($1.id) ? $0 + $1.size : $0 } }
  var focused: Finding? { focus.flatMap { id in rows.first { $0.id == id } } }
  /// Nothing to show yet. Until it has looked, "nothing found" would be a guess.
  var first: Bool { rows.isEmpty && (busy || !looked) }
  /// The whole disk's list, also while only one folder is shown.
  var everything: [Finding] { root.isEmpty ? rows : whole }

  func matches(_ row: Finding) -> Bool {
    query.isEmpty
      || [row.name, row.path, row.group].contains { $0.localizedCaseInsensitiveContains(query) }
  }

  func toggle(_ ids: [String], _ on: Bool) {
    touched = true
    outcome = nil
    let ids = ids.filter { !moving.contains($0) }
    if on { chosen.formUnion(ids) } else { chosen.subtract(ids) }
  }

  func choose(_ ids: Set<String>) {
    touched = true
    outcome = nil
    chosen = ids.subtracting(moving)
  }

  /// Look once per launch. After that only when asked, or after a change.
  func appear() {
    if (!fresh && !busy) || (scans && fresh && sized != Defaults.sizes) { load() }
  }

  /// What's shown is out of date: look again the next time it's opened.
  func expire() { fresh = false }

  /// Only one folder, or everything again.
  func look(in folder: String) {
    guard !applying, folder != root else { return }
    root = folder
    touched = false
    focus = nil
    chosen = []
    rows = folder.isEmpty ? whole : []
    load()
  }

  private func request(_ mode: String) -> Request {
    var values: [String: Any] = scans ? Defaults.scan : extra
    if !root.isEmpty { values["root"] = root }
    if mode == "manage" { values["places"] = Defaults.places }
    return Request(mode, values)
  }

  private func show(_ reports: [(String, Report)]) {
    var all: [Finding] = []
    // A part that couldn't be read says nothing, not what it said last time.
    summaries = Dictionary(reports.map { ($0, $1.summary) }) { $1 }
    notice = reports.first?.1.notice ?? ""
    for (mode, report) in reports {
      all += report.rows.map { row in
        var row = row
        row.mode = mode
        return row
      }
    }
    let able = Set(all.filter(\.canSelect).map(\.id))
    withAnimation(.settle) {
      rows = all
      if root.isEmpty { whole = all }
      chosen =
        touched ? chosen.intersection(able) : Set(all.filter { $0.safe && $0.canSelect }.map(\.id))
      if let focus, !all.contains(where: { $0.id == focus }) { self.focus = nil }
    }
  }

  func load() {
    // Not now, then right after.
    guard !applying else { return cutShort = true }
    task?.cancel()
    turn += 1
    let turn = turn
    cutShort = false
    busy = true
    fresh = true
    sized = Defaults.sizes
    problem = ""
    progress = Progress()
    let streaming = rows.isEmpty
    task = Task {
      do {
        var found: [(String, Report)] = []
        // A chosen folder is about that folder only.
        let modes = root.isEmpty ? modes : modes.filter { $0 != "icloud" }
        try await withThrowingTaskGroup(of: (String, Report?).self) { group in
          for mode in modes {
            let request = request(mode)
            let main = mode == modes[0]
            group.addTask {
              do {
                let report = try await Engine.report(request) { event in
                  Task { @MainActor in if self.turn == turn { self.hear(event, streaming) } }
                }
                return (mode, report)
              } catch {
                // One part that can't be read doesn't hide the others.
                if main { throw error }
                return (mode, nil)
              }
            }
          }
          for try await (mode, report) in group {
            if let report { found.append((mode, report)) }
          }
        }
        guard !Task.isCancelled else { return }
        found.sort { modes.firstIndex(of: $0.0)! < modes.firstIndex(of: $1.0)! }
        show(found)
        updated = Date()
        looked = true
        if root.isEmpty {
          Remembered.save(Dictionary(uniqueKeysWithValues: found), name)
        }
        busy = false
        onChange()
      } catch {
        guard !Task.isCancelled else { return }
        if !(error is CancellationError) { problem = error.localizedDescription }
        looked = true
        busy = false
      }
    }
  }

  private func hear(_ event: Engine.Event, _ streaming: Bool) {
    guard busy || applying else { return }
    switch event {
    case .progress(var next):
      if applying {
        // The engine counts one batch; the bar counts all of them.
        guard let done = next.done else { return }
        next.done = finished + done
        next.of = progress.of
      }
      progress = next
    case .row(let row):
      guard streaming, busy, !rows.contains(where: { $0.id == row.id }) else { return }
      withAnimation(.settle) { rows.append(row) }
    }
  }

  private static func words(_ items: [Finding], trash: Int64, freed: Int64, left stuck: [Finding])
    -> String
  {
    let stayed = stuck.count
    if let first = stuck.first, ["Park", "Bring back"].contains(first.action) {
      return first.name + (first.action == "Park" ? " is still open" : " didn’t open")
    }
    let left = stayed > 0 ? ", \(plural(stayed, "item")) stayed" : ""
    guard !items.isEmpty else { return stayed > 0 ? "Nothing moved" + left : "Nothing changed" }
    let count = plural(items.count, "item")
    let bytes = items.reduce(Int64(0)) { $0 + $1.size }
    switch items[0].action {
    case "Park", "Bring back":
      let one = items.count == 1
      return (one ? items[0].name + " is" : "\(items.count) apps are")
        + (items[0].action == "Park" ? " parked" : " back")
    case "Put back", "Restore": return "\(count) put back" + left
    case "Compress", "Create APFS clone": return "\(size(bytes)) saved" + left
    case "Organize": return "\(plural(items.count, "file")) sorted" + left
    case "Expand": return "Stored the normal way again"
    case "Remove Download": return "\(size(bytes)) now only in iCloud" + left
    case "Run cleanup": return freed > 0 ? "\(size(freed)) freed" : "Done"
    default:
      if trash > 0 && trash < bytes {
        return "\(size(trash)) moved to the Trash, \(size(bytes - trash)) freed" + left
      }
      return bytes == 0
        ? "Done" + left : "\(size(bytes)) \(trash > 0 ? "moved to the Trash" : "freed")" + left
    }
  }

  /// Report something a sheet did on this list's behalf, and list it afresh.
  func finished(_ message: String) {
    load()
    withAnimation(.settle) {
      told = message
      stayed = []
      trashed = 0
      outcome = Outcome(result: "1", done: [], problems: [], freed: 0)
    }
    onDone()
  }

  /// Remove, compress, put back… Only what's named here is looked at again, so
  /// this starts right away instead of after another whole scan. Asked for while
  /// something is still going, it waits its turn: one at a time keeps the undo
  /// history right, and is no slower on one disk.
  func apply(_ items: [Finding], direct: Bool = false) {
    let items = items.filter { !moving.contains($0.id) }
    guard !items.isEmpty else { return }
    outcome = nil
    moving.formUnion(items.map(\.id))
    chosen.subtract(items.map(\.id))
    queue.append(Batch(items: items, direct: direct))
    guard !applying else {
      progress.of = (progress.of ?? 0) + items.count
      return
    }
    task?.cancel()
    if busy { cutShort = true }
    busy = false
    applying = true
    problem = ""
    progress = Progress(done: 0, of: items.count)
    Task { await work() }
  }

  /// Forget what hasn't started yet, and tick it again.
  func stopWaiting() {
    let waiting = queue.flatMap(\.items).map(\.id)
    queue = []
    moving.subtract(waiting)
    chosen.formUnion(waiting)
    progress.of = (progress.of ?? 0) - waiting.count
  }

  private func work() async {
    var gone: [Finding] = []
    var left: [Finding] = []
    var why: [Stayed] = []
    var freed: Int64 = 0
    var trash: Int64 = 0
    while !queue.isEmpty {
      let batch = queue.removeFirst()
      let (done, problems, bytes) = await run(batch)
      let out = batch.items.filter { done.contains($0.id) || done.contains($0.direct) }
      let stuck = batch.items.filter { item in !out.contains { $0.id == item.id } }
      gone += out
      left += stuck
      freed += bytes
      why += problems.map { text in
        guard let dash = text.range(of: " — ") else { return Stayed(name: "", why: text) }
        return Stayed(name: String(text[..<dash.lowerBound]), why: String(text[dash.upperBound...]))
      }
      trash += out.filter {
        ["Move to Trash", "Archive"].contains($0.action) && !(batch.direct && !$0.direct.isEmpty)
      }.reduce(0) { $0 + $1.size }
      finished += batch.items.count
      progress.done = finished
      withAnimation(.settle) {
        rows.removeAll { row in out.contains { $0.id == row.id } }
        whole.removeAll { row in out.contains { $0.path == row.path && $0.mode == row.mode } }
        moving.subtract(batch.items.map(\.id))
      }
    }
    finished = 0
    withAnimation(.settle) {
      chosen.formUnion(left.map(\.id))
      applying = false
      stuck = left
      stayed = why
      trashed = trash
      told = Self.words(gone, trash: trash, freed: freed, left: left)
      outcome = Outcome(
        result: "\(gone.count)", done: gone.map(\.id), problems: why.map(\.why), freed: freed)
    }
    onChange()
    onApply()
    if !gone.isEmpty { onDone() }
    // Everything here is quick to list again; a whole scan can wait for ⌘R.
    if !scans || gone.isEmpty || cutShort { load() }
  }

  private func run(_ batch: Batch) async -> (Set<String>, [String], Int64) {
    var done: Set<String> = []
    var problems: [String] = []
    var freed: Int64 = 0
    for (mode, group) in Dictionary(grouping: batch.items, by: \.mode) {
      let ids = group.map { batch.direct && !$0.direct.isEmpty ? $0.direct : $0.id }
      do {
        var request = request(mode)
        if mode == "expand" { request.values["root"] = group[0].path }
        let result = try await Engine.apply(request, ids: ids, paths: group.map(\.path)) {
          event in Task { @MainActor in self.hear(event, false) }
        }
        done.formUnion(result.done)
        problems += result.problems
        freed += result.freed
      } catch { problems.append(error.localizedDescription) }
    }
    return (done, problems, freed)
  }
}

/// The map you see is always a finished one. A new scan happens behind it and
/// takes its place when it's done; only the very first is drawn as it grows.
@MainActor final class MapModel: ObservableObject {
  @Published private(set) var map: DiskMap?
  @Published private(set) var scanning = false  // the first scan, with nothing to show yet
  @Published private(set) var asked = false  // you pressed Rescan
  @Published private(set) var files = 0
  @Published private(set) var bytes: Int64 = 0
  @Published private(set) var sizes: [Kind: Int64] = [:]
  @Published private(set) var version = 0
  @Published var focus: Node?
  @Published var hover: Int?
  private var working = false
  private var again = false  // something was removed while a scan was under way
  private var last: DiskMap?  // its folders may still be on screen for a moment
  var onDone: ([String: Any]) -> Void = { _ in }
  var onMove: () -> Void = {}  // right before another folder is opened

  init() {
    if let (saved, _) = Remembered.load([Int: Int64].self, "kinds") {
      sizes = Dictionary(
        uniqueKeysWithValues: saved.compactMap { key, value in
          Kind(rawValue: key).map { ($0, value) }
        })
    }
  }

  var fraction: Double { min(1, Double(bytes) / Double(max(1, Disk.now().used))) }

  /// Last time's map, at once. It's looked at again only when it's likely to be wrong.
  func open() {
    guard !working, map == nil else { return }
    working = true
    Task.detached(priority: .userInitiated) {
      let saved = Remembered.map()
      await MainActor.run {
        self.working = false
        guard let (map, date) = saved else { return self.scan() }
        self.show(map)
        let moved = abs(Disk.now().used - map.top.total)
        if self.again || abs(date.timeIntervalSinceNow) > 6 * 3600 || moved > 2_000_000_000 {
          self.scan(quietly: true)
        }
      }
    }
  }

  /// Something was removed, so what's shown is no longer quite right.
  func update() {
    if working { again = true } else { scan(quietly: true) }
  }

  func scan(quietly: Bool = false) {
    if !quietly && (map != nil || working) { asked = true }
    guard !working else { return }
    working = true
    again = false
    files = 0
    bytes = 0
    let next = DiskMap()
    if map == nil {
      scanning = true
      map = next
    }
    let known = !sizes.isEmpty
    Task.detached(priority: quietly ? .utility : .userInitiated) {
      next.scan(quietly: quietly)
      let snapshot = next.snapshot()
      await MainActor.run {
        self.count(next)
        withAnimation(.settle) {
          self.scanning = false
          self.asked = false
        }
        self.show(next)
        self.working = false
        self.onDone(snapshot)
        if self.again { self.scan(quietly: true) }
      }
      Remembered.save(next)
    }
    Task {
      while working {
        try? await Task.sleep(nanoseconds: 220_000_000)
        guard working, scanning || asked else { continue }
        count(next)
        guard scanning else { continue }
        version += 1
        // Last time's bar stays up until the new one is complete.
        if !known { withAnimation(.settle) { sizes = next.scanner.locked { next.sizes } } }
      }
    }
  }

  private func count(_ map: DiskMap) {
    (files, bytes) = map.scanner.locked { (map.scanner.files, map.scanner.bytes) }
  }

  /// Put a finished map on screen, open at the same folder as the one before it.
  private func show(_ next: DiskMap) {
    if next !== map {
      if let focus {
        let same = next.same(as: focus)
        self.focus = same.parent == nil ? nil : same
      }
      last = map
      map = next
      // Two maps at once is a lot of memory for one that nobody sees.
      Task {
        try? await Task.sleep(nanoseconds: 5_000_000_000)
        if last !== map { last = nil }
      }
    }
    version += 1
    withAnimation(.settle) { sizes = next.sizes }
    Remembered.save(
      Dictionary(uniqueKeysWithValues: sizes.map { ($0.key.rawValue, $0.value) }), "kinds")
  }

  func zoom(_ node: Node?) {
    guard let node, !node.isFile, !scanning,
      !node.kids.isEmpty || node.kind != nil || node.parent == nil
    else {
      return
    }
    let next = node.parent == nil ? nil : node
    guard next !== focus else { return }
    onMove()
    hover = nil
    focus = next
    version += 1
  }

  /// Back to a place it was at before.
  func jump(_ trail: [Int]) {
    guard let map, !scanning else { return }
    let node = map.place(at: trail)
    hover = nil
    focus = node.parent == nil ? nil : node
    version += 1
  }

  /// The folder at a path, or the one around it. False when the map hasn't got it.
  func show(_ path: String) -> Bool {
    guard let map, !scanning, var node = map.node(at: path) else { return false }
    while node.kids.isEmpty, let above = node.parent { node = above }
    jump(DiskMap.trail(to: node))
    return true
  }

  /// Something was moved to the Trash. It leaves the map now, and a new scan
  /// checks the numbers after.
  func took(_ path: String) {
    guard let map, let node = map.node(at: path), node.path == path else { return update() }
    var next = focus
    while let current = next {
      if current === node { focus = node.parent }
      next = current.parent
    }
    withAnimation(.settle) {
      map.drop(node)
      sizes = map.sizes
      version += 1
    }
    update()
  }

  /// One step in. A folder that holds only one other folder isn't worth a stop.
  func enter(_ node: Node) {
    var node = node
    while node.kids.count == 1, let only = node.kids.first, !only.isFile, !only.kids.isEmpty {
      node = only
    }
    zoom(node)
  }

  /// The folder one step out, past ones that hold only one other.
  var above: Node? {
    var above = focus?.parent
    while let node = above, node.parent != nil, node.kids.count == 1 { above = node.parent }
    return above
  }

  func up() { zoom(above) }
}

@MainActor final class AppModel: ObservableObject {
  @Published var place: Place? = .overview {
    didSet {
      // ⌘-click in the sidebar would leave nothing chosen.
      guard let place else { return self.place = oldValue ?? .overview }
      if let oldValue, oldValue != place { leave(oldValue) }
    }
  }
  /// Where you were, for Back and Forward. In the map every folder is a stop.
  struct Stop: Equatable {
    let place: Place
    var trail: [Int] = []
  }
  @Published private(set) var past: [Stop] = []
  @Published private(set) var ahead: [Stop] = []
  private var travelling = false
  @Published private(set) var disk = Disk.now()
  @Published private(set) var growth: Report?
  let map = MapModel()
  let cleanup = ListModel("cleanup", ["cleanup", "icloud"], scans: true)
  let downloads = ListModel("downloads", ["downloads"])
  let sorting = ListModel("sorting", ["sorting"])
  let moves = ListModel("sort", ["sort"])  // what's loose, and where each file goes
  let apps = ListModel("apps", ["apps"])
  let projects = ListModel("projects", ["manage"])
  let compress = ListModel("compress", ["compress", "packages"])
  let models = ListModel("models", ["library", "dedupe"])
  let tools = ListModel("tools", ["tools", "docker", "xcode"])
  let history = ListModel("history", ["history", "restore"])
  let trash = ListModel("trash", ["trash"])
  let memory = ListModel("memory", ["memory"])
  let health = Health()
  let agents = AgentsModel()
  @Published var vital = Vital.storage {  // what Overview explains
    didSet {
      guard vital != oldValue else { return }
      if vital == .memory { lookAtMemory() }
      if vital != .storage { Task { await health.look() } }
    }
  }
  let item = ListModel("item", ["item"])  // the one thing picked on the map
  @Published var picked: [Finding] = []  // the same, waiting for a yes
  @Published var refused: Finding?  // or why it can't go
  @Published private(set) var checking = ""  // the name of what's being asked about
  @Published private(set) var expanding: Set<String> = []  // on their way to the usual way
  @Published var sortingShown = true  // which half of Downloads is open
  @Published var emptying = false  // the "Empty the Trash?" question
  private var started = false
  private var stale = false  // something was removed since the map was drawn

  init() {
    growth = Remembered.load(Report.self, "growth")?.0
    map.onDone = { [weak self] snapshot in self?.compare(snapshot) }
    map.onMove = { [weak self] in self?.leave(.map) }
    item.onApply = { [weak self] in
      guard let self, self.item.outcome?.done.isEmpty == false,
        let path = self.item.extra["value"] as? String
      else { return }
      self.map.took(path)
      self.cleanup.load()
    }
    NotificationCenter.default.addObserver(forName: .exclusions, object: nil, queue: .main) {
      [weak self] _ in
      Task { @MainActor in self?.excluded() }
    }
    for list in [cleanup, downloads, sorting, apps, projects, compress, models, tools, item] {
      list.onChange = { [weak self, weak list] in
        self?.disk = Disk.now()
        if list?.outcome != nil {
          self?.history.load()
          self?.trash.load()
        }
      }
    }
    for list in [
      cleanup, downloads, sorting, moves, apps, projects, compress, models, tools, history, trash,
    ] {
      list.onDone = { [weak self] in self?.changed() }
    }
    agents.list.onChange = { [weak self] in
      self?.agents.take()
      if self?.agents.list.outcome != nil { self?.history.load() }
    }
    agents.copies.onChange = { [weak self] in
      self?.disk = Disk.now()
      if self?.agents.copies.outcome != nil {
        self?.history.load()
        self?.trash.load()
      }
    }
    agents.copies.onDone = { [weak self] in self?.changed() }
    // The two halves of Downloads show the same files.
    let look = { [weak self] (lists: [ListModel?]) in
      self?.disk = Disk.now()
      lists.forEach { $0?.load() }
    }
    moves.onApply = { [weak self] in look([self?.sorting, self?.downloads]) }
    sorting.onApply = { [weak self] in look([self?.moves, self?.downloads]) }
    downloads.onApply = { [weak self] in look([self?.moves, self?.sorting]) }
    history.onApply = { [weak self] in look([self?.moves, self?.sorting, self?.downloads]) }
    history.onChange = { [weak self] in
      self?.disk = Disk.now()
      if self?.history.outcome != nil { self?.trash.load() }
    }
    trash.onChange = { [weak self] in
      self?.disk = Disk.now()
      if self?.trash.outcome != nil { self?.history.load() }
    }
  }

  /// What was confirmed and isn't done, everywhere.
  var unfinished: Int {
    [
      cleanup, downloads, sorting, moves, apps, projects, compress, models, tools, history, trash,
      item, memory, agents.list, agents.copies,
    ].reduce(0) { $0 + $1.moving.count }
  }

  /// Nothing was ever scanned here, and nobody has been told what will happen.
  @Published private(set) var welcoming =
    !UserDefaults.standard.bool(forKey: "welcomed") && !Remembered.any

  func welcome() {
    UserDefaults.standard.set(true, forKey: "welcomed")
    withAnimation(.settle) { welcoming = false }
    start()
  }

  func start() {
    guard !started, !welcoming else { return }
    started = true
    health.watched = { [weak self] in
      NSApp.isActive
        && (self?.place == .agents || self?.place == .overview && self?.vital != .storage)
    }
    health.start()
    // The number in the sidebar. The screen itself looks more often.
    if AgentsModel.here {
      Task { [weak self] in
        while let self {
          if NSApp.isActive, self.place != .agents, !self.agents.list.busy { self.agents.list.load() }
          try? await Task.sleep(nanoseconds: 60_000_000_000)
        }
      }
    }
    cleanup.appear()
    history.appear()
    models.appear()
    downloads.appear()
    sorting.appear()
    trash.appear()
    map.open()
    // Overview has a line for these two as well. The first time, they're looked
    // at once everything else is done, one after the other.
    Task {
      for list in [projects, compress] where !list.looked {
        while cleanup.busy || map.scanning || projects.busy {
          try? await Task.sleep(nanoseconds: 1_000_000_000)
        }
        list.appear()
      }
    }
  }

  /// The Trash changes all the time, so its size is looked at again on the way.
  func askToEmpty() {
    trash.load()
    emptying = true
  }

  func empty() {
    list(place)?.outcome = nil
    moves.outcome = nil
    trash.apply(trash.rows.filter(\.canSelect))
  }

  /// The disk isn't what the map and Overview show. If one of them is open,
  /// they're looked at again now, and otherwise on the way there.
  private func changed() {
    stale = true
    if let place, [.overview, .map].contains(place) { arrive(place) }
  }

  func arrive(_ place: Place) {
    if place == .downloads {
      sorting.appear()
      moves.appear()
    }
    if place == .memory || (place == .overview && vital == .memory) { lookAtMemory() }
    if place == .memory || place == .agents { return }
    if place == .history { history.expire() }  // the terminal adds to it as well
    if let list = list(place) { return list.appear() }
    if stale {
      stale = false
      map.update()
      cleanup.load()
    }
  }

  func list(_ place: Place?) -> ListModel? {
    switch place {
    case .memory: return memory
    case .agents: return agents.list
    case .cleanup: return cleanup
    case .downloads: return sortingShown ? sorting : downloads
    case .apps: return apps
    case .projects, .environments: return projects
    case .compress: return compress
    case .models: return models
    case .tools: return tools
    case .history: return history
    default: return nil
    }
  }

  /// It changes by the minute, so what's known is always out of date.
  func lookAtMemory() {
    memory.expire()
    memory.appear()
  }

  func refresh() {
    disk = Disk.now()
    if place == .overview, vital != .storage {
      Task { await health.look() }
      if vital == .memory { memory.load() }
      return
    }
    if let list = list(place) {
      if place == .history { trash.load() }
      if place == .downloads { moves.load() }
      return list.load()
    }
    map.scan()
    if place == .overview { cleanup.load() }
  }

  func go(_ place: Place) { withAnimation(.settle) { self.place = place } }

  // MARK: Back and Forward

  private func here(_ place: Place) -> Stop {
    Stop(place: place, trail: place == .map ? DiskMap.trail(to: map.focus) : [])
  }

  private func leave(_ place: Place) {
    guard !travelling else { return }
    left(here(place))
  }

  private func left(_ stop: Stop) {
    if past.last != stop { past = past.suffix(49) + [stop] }
    ahead = []
  }

  private func travel(to stop: Stop) {
    travelling = true
    if stop.place == .map { withAnimation(.settle) { map.jump(stop.trail) } }
    go(stop.place)
    travelling = false
  }

  func back() { step(\.past, \.ahead) }
  func forward() { step(\.ahead, \.past) }

  /// A folder on the map may be gone since. A stop that leads to where you are
  /// already is passed over, or the button would seem to do nothing.
  private func step(
    _ from: ReferenceWritableKeyPath<AppModel, [Stop]>, _ to: ReferenceWritableKeyPath<AppModel, [Stop]>
  ) {
    let now = here(place ?? .overview)
    while var stop = self[keyPath: from].popLast() {
      if stop.place == .map, let disk = map.map {
        stop.trail = DiskMap.trail(to: disk.place(at: stop.trail))
      }
      guard stop != now else { continue }
      self[keyPath: to].append(now)
      return travel(to: stop)
    }
  }

  /// One place on the map, from another screen. One Back returns there.
  func show(_ kind: Kind) {
    let from = place ?? .overview
    guard let node = map.map?.kinds[kind] else { return go(.map) }
    if from != .map { leave(from) }
    travelling = from != .map
    map.enter(node)
    go(.map)
    travelling = false
  }

  func show(_ path: String) {
    let stop = here(place ?? .overview)
    guard map.show(path) else { return reveal(path) }
    left(stop)
    travelling = true
    go(.map)
    travelling = false
  }

  // MARK: One thing from the map

  /// Asks the engine about it first: it knows what must stay.
  func pick(_ node: Node) {
    guard let path = node.path, !item.applying, checking.isEmpty else { return }
    item.outcome = nil
    item.extra = ["value": path, "size": node.total]
    checking = node.name
    Task {
      defer { checking = "" }
      do {
        let row = try await Engine.report(Request("item", item.extra)).rows.first
        // You've gone somewhere else meanwhile: don't bring it up out of nowhere.
        guard place == .map else { return }
        guard let row else { throw EngineError("“\(node.name)” isn’t there any more.") }
        if row.canSelect { picked = [row] } else { refused = row }
      } catch { if place == .map { item.problem = error.localizedDescription } }
    }
  }

  /// Exclusions changed: what's offered now may be wrong.
  private func excluded() {
    for list in [downloads, sorting, moves, apps, projects, compress, models] { list.expire() }
    cleanup.load()
    if place != .cleanup { list(place)?.load() }
  }

  private func compare(_ snapshot: [String: Any]) {
    disk = Disk.now()
    Task {
      guard
        let report = try? await Engine.report(
          Request("grew", ["snapshot": snapshot, "value": "7d"]))
      else { return }
      withAnimation(.settle) { growth = report }
      Remembered.save(report, "growth")
    }
  }

  /// "Undo" on a notification: everything sorted in that go.
  func undo(_ batch: String) {
    Task {
      do {
        let rows = try await Engine.report(Request("sorting")).rows
        sorting.apply(rows.filter { $0.tag == batch && $0.canSelect })
      } catch { sorting.problem = error.localizedDescription }
    }
  }

  /// Store something compressed the ordinary way again.
  func expand(_ path: String) {
    guard expanding.insert(path).inserted else { return }
    Task {
      defer { expanding.remove(path) }
      do {
        let request = Request("expand", ["root": path])
        let rows = try await Engine.report(request).rows.filter { $0.canSelect && $0.path == path }
        guard let row = rows.first else {
          throw EngineError("That folder isn’t there any more, or an open app is using it.")
        }
        compress.apply([row])
      } catch { compress.problem = error.localizedDescription }
    }
  }

  /// "Never suggest this again": one more rule in Settings › Exclusions.
  func ignore(_ row: Finding, in list: ListModel) {
    Task {
      do {
        try await Engine.change(Request("ignore", ["value": row.path]), only: row.path)
        list.load()
      } catch { list.problem = error.localizedDescription }
    }
  }

  /// Rows for a spreadsheet. A name that starts like a formula stays a name.
  static func table(_ rows: [Finding]) -> String {
    func cell(_ text: String) -> String {
      let plain = "=+-@\t\r".contains(text.first ?? " ") ? "'" + text : text
      return "\"" + plain.replacingOccurrences(of: "\"", with: "\"\"") + "\""
    }
    let lines = rows.map { row in
      [
        cell(row.name), cell(row.group), "\(row.size)", cell(row.path),
        cell(row.blocked.isEmpty ? row.detail : row.blocked),
        cell(row.date?.formatted(.iso8601) ?? ""),
      ].joined(separator: ",")
    }
    return (["Name,Group,Bytes,Path,Note,Date"] + lines).joined(separator: "\r\n") + "\r\n"
  }

  func export() {
    guard let list = list(place) else { return }
    let panel = NSSavePanel()
    panel.nameFieldStringValue = "Epura \((place ?? .cleanup).title).csv"
    panel.allowedContentTypes = [.commaSeparatedText, .json]
    panel.message = "Opens in Numbers or Excel. End the name with .json for JSON."
    guard panel.runModal() == .OK, let url = panel.url else { return }
    guard url.pathExtension.lowercased() == "json" else {
      // Excel takes an é for two letters unless the file starts by saying how it's written.
      do { try Data(("\u{FEFF}" + Self.table(list.rows)).utf8).write(to: url, options: .atomic) } catch {
        list.problem = error.localizedDescription
      }
      return
    }
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
    do { try encoder.encode(list.rows).write(to: url, options: .atomic) } catch {
      list.problem = error.localizedDescription
    }
  }
}
