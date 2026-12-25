import AppKit
import SwiftUI

enum Place: String, CaseIterable, Identifiable {
  case overview, map, cleanup, downloads, compress, models, environments, projects, tools, history
  var id: String { rawValue }
  var title: String {
    switch self {
    case .overview: return "Overview"
    case .map: return "Disk Map"
    case .cleanup: return "Clean Up"
    case .downloads: return "Downloads"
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
    case .overview: return "internaldrive"
    case .map: return "chart.pie"
    case .cleanup: return "eraser"
    case .downloads: return "arrow.down.circle"
    case .compress: return "arrow.down.right.and.arrow.up.left"
    case .models: return "brain"
    case .environments: return "shippingbox"
    case .projects: return "folder"
    case .tools: return "wrench.and.screwdriver"
    case .history: return "clock.arrow.circlepath"
    }
  }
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
  @Published var problem = ""
  @Published var outcome: Outcome?
  @Published private(set) var told = ""  // the outcome in words
  @Published var chosen: Set<String> = []
  @Published var focus: String?
  @Published var query = ""
  @Published var root = ""
  var onChange: () -> Void = {}
  private var touched = false
  private var fresh = false
  private var task: Task<Void, Never>?

  init(_ name: String, _ modes: [String], scans: Bool = false) {
    self.name = name
    self.modes = modes
    self.scans = scans
    if let (saved, date) = Remembered.load([String: Report].self, name) {
      show(modes.compactMap { mode in saved[mode].map { (mode, $0) } })
      updated = date
    }
  }

  var selected: [Finding] { rows.filter { chosen.contains($0.id) } }
  var selectedBytes: Int64 { rows.reduce(0) { chosen.contains($1.id) ? $0 + $1.size : $0 } }
  var focused: Finding? { focus.flatMap { id in rows.first { $0.id == id } } }
  var first: Bool { rows.isEmpty && busy }

  func matches(_ row: Finding) -> Bool {
    query.isEmpty
      || [row.name, row.path, row.group].contains { $0.localizedCaseInsensitiveContains(query) }
  }

  func toggle(_ ids: [String], _ on: Bool) {
    touched = true
    outcome = nil
    if on { chosen.formUnion(ids) } else { chosen.subtract(ids) }
  }

  func choose(_ ids: Set<String>) {
    touched = true
    outcome = nil
    chosen = ids
  }

  /// Look once per launch. After that only when asked, or after a change.
  func appear() { if !fresh && !busy { load() } }

  private func request(_ mode: String) -> Request {
    var values: [String: Any] = scans ? Defaults.scan : [:]
    if !root.isEmpty { values["root"] = root }
    if mode == "manage" { values["places"] = Defaults.places }
    return Request(mode, values)
  }

  private func show(_ reports: [(String, Report)]) {
    var all: [Finding] = []
    for (mode, report) in reports {
      summaries[mode] = report.summary
      all += report.rows.map { row in
        var row = row
        row.mode = mode
        return row
      }
    }
    let able = Set(all.filter(\.canSelect).map(\.id))
    withAnimation(.settle) {
      rows = all
      chosen =
        touched ? chosen.intersection(able) : Set(all.filter { $0.safe && $0.canSelect }.map(\.id))
      if let focus, !all.contains(where: { $0.id == focus }) { self.focus = nil }
    }
  }

  func load() {
    guard !applying else { return }
    task?.cancel()
    busy = true
    fresh = true
    problem = ""
    progress = Progress()
    let streaming = rows.isEmpty
    task = Task {
      do {
        var found: [(String, Report)] = []
        try await withThrowingTaskGroup(of: (String, Report).self) { group in
          for mode in modes {
            let request = request(mode)
            group.addTask {
              (
                mode,
                try await Engine.report(request) { event in
                  Task { @MainActor in self.hear(event, streaming) }
                }
              )
            }
          }
          for try await item in group { found.append(item) }
        }
        guard !Task.isCancelled else { return }
        found.sort { modes.firstIndex(of: $0.0)! < modes.firstIndex(of: $1.0)! }
        show(found)
        updated = Date()
        if root.isEmpty {
          Remembered.save(Dictionary(uniqueKeysWithValues: found), name)
        }
        busy = false
        onChange()
      } catch {
        guard !Task.isCancelled else { return }
        if !(error is CancellationError) { problem = error.localizedDescription }
        busy = false
      }
    }
  }

  private func hear(_ event: Engine.Event, _ streaming: Bool) {
    guard busy || applying else { return }
    switch event {
    case .progress(let progress): self.progress = progress
    case .row(let row):
      guard streaming, busy, !rows.contains(where: { $0.id == row.id }) else { return }
      withAnimation(.settle) { rows.append(row) }
    }
  }

  private static func words(_ items: [Finding], direct: Bool, freed: Int64) -> String {
    guard !items.isEmpty else { return "Nothing changed" }
    let count = plural(items.count, "item")
    let bytes = items.reduce(Int64(0)) { $0 + $1.size }
    switch items[0].action {
    case "Put back", "Restore": return "\(count) put back"
    case "Compress", "Create APFS clone": return "\(size(bytes)) saved"
    case "Organize": return "\(count) organized"
    default:
      let trashed = items.filter { !$0.permanent && !(direct && !$0.direct.isEmpty) }
      if trashed.isEmpty { return "\(size(max(freed, bytes))) freed" }
      return
        "\(count) cleaned up. Empty the Trash to free \(size(trashed.reduce(0) { $0 + $1.size }))."
    }
  }

  /// Report something a sheet did on this list's behalf, and list it afresh.
  func finished(_ message: String) {
    load()
    withAnimation(.settle) {
      told = message
      outcome = Outcome(result: "1", done: [], problems: [], freed: 0)
    }
  }

  /// Remove, compress, put back… Only what's named here is looked at again, so
  /// this starts right away instead of after another whole scan.
  func apply(_ items: [Finding], direct: Bool = false) {
    guard !items.isEmpty, !applying else { return }
    task?.cancel()
    busy = false
    applying = true
    problem = ""
    outcome = nil
    progress = Progress(done: 0, of: items.count)
    Task {
      var done: Set<String> = []
      var problems: [String] = []
      var freed: Int64 = 0
      for (mode, group) in Dictionary(grouping: items, by: \.mode) {
        let ids = group.map { direct && !$0.direct.isEmpty ? $0.direct : $0.id }
        do {
          let result = try await Engine.apply(request(mode), ids: ids, paths: group.map(\.path)) {
            event in Task { @MainActor in self.hear(event, false) }
          }
          done.formUnion(result.done)
          problems += result.problems
          freed += result.freed
        } catch { problems.append(error.localizedDescription) }
      }
      let gone = items.filter { done.contains($0.id) || done.contains($0.direct) }
      withAnimation(.settle) {
        rows.removeAll { row in gone.contains { $0.id == row.id } }
        chosen.subtract(gone.map(\.id))
        applying = false
        told = Self.words(gone, direct: direct, freed: freed)
        outcome = Outcome(
          result: "\(gone.count)", done: Array(done), problems: problems, freed: freed)
      }
      onChange()
      // Everything here is quick to list again; a whole scan can wait for ⌘R.
      if !scans || gone.isEmpty { load() }
    }
  }
}

@MainActor final class MapModel: ObservableObject {
  @Published private(set) var map: DiskMap?
  @Published private(set) var scanning = false
  @Published private(set) var files = 0
  @Published private(set) var bytes: Int64 = 0
  @Published private(set) var sizes: [Kind: Int64] = [:]
  @Published private(set) var version = 0
  @Published var focus: Node?
  @Published var hover: ObjectIdentifier?
  @Published private(set) var updated: Date?
  var onDone: ([String: Any]) -> Void = { _ in }

  init() {
    if let (saved, date) = Remembered.load([Int: Int64].self, "kinds") {
      sizes = Dictionary(
        uniqueKeysWithValues: saved.compactMap { key, value in
          Kind(rawValue: key).map { ($0, value) }
        })
      updated = date
    }
  }

  var fraction: Double { min(1, Double(bytes) / Double(max(1, Disk.now().used))) }

  func scan() {
    guard !scanning else { return }
    let next = DiskMap()
    let known = !sizes.isEmpty
    scanning = true
    files = 0
    bytes = 0
    focus = nil
    hover = nil
    map = next
    Task.detached(priority: .userInitiated) {
      next.scan()
      let snapshot = next.snapshot()
      await MainActor.run {
        self.refresh(next, measured: true)
        withAnimation(.settle) { self.scanning = false }
        self.updated = Date()
        Remembered.save(
          Dictionary(uniqueKeysWithValues: self.sizes.map { ($0.key.rawValue, $0.value) }), "kinds")
        self.onDone(snapshot)
      }
    }
    Task {
      while scanning {
        try? await Task.sleep(nanoseconds: 220_000_000)
        if scanning { refresh(next, measured: !known) }
      }
    }
  }

  private func refresh(_ map: DiskMap, measured: Bool) {
    let (files, bytes, sizes) = map.scanner.locked {
      (map.scanner.files, map.scanner.bytes, map.kinds.mapValues(\.total))
    }
    self.files = files
    self.bytes = bytes
    version += 1
    // Last time's bar stays up until the new one is complete.
    if measured { withAnimation(.settle) { self.sizes = sizes } }
  }

  func zoom(_ node: Node?) {
    guard let node, !node.isFile, !scanning,
      !node.kids.isEmpty || node.kind != nil || node.parent == nil
    else {
      return
    }
    hover = nil
    focus = node.parent == nil ? nil : node
    version += 1
  }

  /// One step in. A folder that holds only one other folder isn't worth a stop.
  func enter(_ node: Node) {
    var node = node
    while node.kids.count == 1, let only = node.kids.first, !only.isFile, !only.kids.isEmpty {
      node = only
    }
    zoom(node)
  }

  func up() {
    guard let focus else { return }
    var above = focus.parent
    while let node = above, node.parent != nil, node.kids.count == 1 { above = node.parent }
    zoom(above)
  }
}

@MainActor final class AppModel: ObservableObject {
  @Published var place: Place? = .overview
  @Published private(set) var disk = Disk.now()
  @Published private(set) var growth: Report?
  let map = MapModel()
  let cleanup = ListModel("cleanup", ["cleanup"], scans: true)
  let downloads = ListModel("downloads", ["downloads"])
  let projects = ListModel("projects", ["manage"])
  let compress = ListModel("compress", ["compress", "packages"])
  let models = ListModel("models", ["library", "dedupe"])
  let tools = ListModel("tools", ["tools", "docker", "xcode"])
  let history = ListModel("history", ["history", "restore"])
  private var started = false
  private var stale = false  // something was removed since the map was drawn

  init() {
    growth = Remembered.load(Report.self, "growth")?.0
    map.onDone = { [weak self] snapshot in self?.compare(snapshot) }
    for list in [cleanup, downloads, projects, compress, models, tools] {
      list.onChange = { [weak self, weak list] in
        self?.disk = Disk.now()
        if list?.outcome != nil {
          self?.stale = true
          self?.history.load()
        }
      }
    }
    history.onChange = { [weak self] in
      self?.disk = Disk.now()
      if self?.history.outcome != nil { self?.stale = true }
    }
  }

  func start() {
    guard !started else { return }
    started = true
    cleanup.appear()
    history.appear()
    models.appear()
    downloads.appear()
    map.scan()
  }

  func arrive(_ place: Place) {
    if let list = list(place) { return list.appear() }
    if stale {
      stale = false
      map.scan()
      cleanup.load()
    }
  }

  func list(_ place: Place?) -> ListModel? {
    switch place {
    case .cleanup: return cleanup
    case .downloads: return downloads
    case .projects, .environments: return projects
    case .compress: return compress
    case .models: return models
    case .tools: return tools
    case .history: return history
    default: return nil
    }
  }

  func refresh() {
    disk = Disk.now()
    if let list = list(place) { return list.load() }
    map.scan()
    if place == .overview { cleanup.load() }
  }

  func go(_ place: Place) { withAnimation(.settle) { self.place = place } }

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

  /// "Never suggest this again": one more rule in Settings › Exclusions.
  func ignore(_ row: Finding, in list: ListModel) {
    Task {
      do {
        try await Engine.change(Request("ignore", ["value": row.path]), only: row.path)
        list.load()
      } catch { list.problem = error.localizedDescription }
    }
  }

  func export() {
    guard let list = list(place) ?? Optional(cleanup) else { return }
    let panel = NSSavePanel()
    panel.nameFieldStringValue = "Epura \(list.name).json"
    guard panel.runModal() == .OK, let url = panel.url else { return }
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
    do { try encoder.encode(list.rows).write(to: url, options: .atomic) } catch {
      list.problem = error.localizedDescription
    }
  }
}
