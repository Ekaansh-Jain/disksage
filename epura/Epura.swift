import AppKit
import Charts
import SwiftUI

struct Finding: Codable, Identifiable {
  let id, name, detail, group, path, original, action, blocked: String
  let size: Int64
  var canSelect: Bool { !action.isEmpty }
  var destructive: Bool { action.contains("permanent") || action == "Run cleanup" }
}

struct Report: Codable {
  let rows: [Finding]
  let total, free: Int64
  let summary, home: String
  let series: [[Double]]
}

struct Request: Encodable {
  var mode: String
  var root = "", value = "", url = "", model = "", secret = ""
  var minimum = 20, large = 200, duplicate = 50
  var foldersOnly = false, ai = false
  var ids: [String] = []
  var confirm = ""
}

struct Response: Decodable {
  var error: String?
  var result: String?
}

func bytes(_ size: Int64) -> String {
  ByteCountFormatter.string(fromByteCount: size, countStyle: .decimal)
}

let ocean = Color(red: 0.08, green: 0.45, blue: 0.91)
let lagoon = Color(red: 0.02, green: 0.65, blue: 0.62)

func groupColor(_ group: String) -> Color {
  switch group {
  case "Caches", "Shrank": return lagoon
  case "Projects", "Project": return .indigo
  case "Large files", "Folder": return ocean
  case "Models", "Grew": return .orange
  case "Duplicates", "Duplicate": return .pink
  case "Protected": return .secondary
  default: return .purple
  }
}

enum Backend {
  static func call(_ request: Request) throws -> Data {
    let process = Process()
    let input = Pipe()
    let output = Pipe()
    if let python = Bundle.main.object(forInfoDictionaryKey: "Python") as? String,
      let root = Bundle.main.object(forInfoDictionaryKey: "PackageRoot") as? String {
      process.executableURL = URL(fileURLWithPath: python)
      process.arguments = [
        "-I", "-c",
        "import sys;sys.path.insert(0,sys.argv[1]);from epura.desktop import main;main()", root,
      ]
    } else {
      process.executableURL = Bundle.main.bundleURL.appendingPathComponent(
        "Contents/Helpers/EpuraEngine.app/Contents/MacOS/epura")
      process.arguments = ["--desktop"]
    }
    process.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
    var env = ProcessInfo.processInfo.environment
    env["PATH"] =
      (env["PATH"] ?? "/usr/bin:/bin")
      + ":/opt/homebrew/bin:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin:"
      + NSHomeDirectory() + "/.local/bin"
    process.environment = env
    process.standardInput = input
    process.standardOutput = output
    let data = try JSONEncoder().encode(request)
    try process.run()
    try input.fileHandleForWriting.write(contentsOf: data)
    try input.fileHandleForWriting.close()
    let response = output.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else {
      throw NSError(
        domain: "Epura", code: 1,
        userInfo: [
          NSLocalizedDescriptionKey:
            "Couldn’t finish. Check folder access or reinstall Epura if its files have moved."
        ])
    }
    return response
  }
}

struct Page: Identifiable, Hashable {
  let id, title, icon: String
  let modes: [String]
  init(_ title: String, _ icon: String, _ modes: String...) {
    self.id = modes[0]
    self.title = title
    self.icon = icon
    self.modes = modes
  }
}

let sections: [(String, [Page])] = [
  (
    "Storage",
    [
      Page("Overview", "internaldrive", "overview", "clean"),
      Page("Space Explorer", "chart.pie", "why", "grew"),
      Page("Free Space Plan", "target", "need"),
      Page("Downloads", "arrow.down.circle", "downloads", "sort", "unsort"),
    ]
  ),
  (
    "Developer",
    [
      Page("Projects", "folder", "projects", "slim", "archive", "restore"),
      Page("Deduplication", "square.on.square", "dedupe", "packages", "models"),
      Page("Compression", "arrow.down.right.and.arrow.up.left", "compress", "expand"),
      Page("Docker", "shippingbox", "docker"),
      Page("Xcode", "hammer", "xcode"),
      Page("Tool Caches", "wrench.and.screwdriver", "tools"),
    ]
  ),
  (
    "Activity",
    [
      Page("History", "clock.arrow.circlepath", "history", "trash"),
      Page("Reminders", "bell", "reminders", "watch"),
      Page("Settings", "gearshape", "ignore", "setup", "doctor"),
    ]
  ),
]

let pages = sections.flatMap { $0.1 }
let names = [
  "overview": "Move to Trash", "clean": "Delete caches", "why": "Disk usage", "grew": "Changes",
  "downloads": "Review", "sort": "Organize", "unsort": "Undo sort", "projects": "All projects",
  "slim": "Slim", "archive": "Archive", "restore": "Restore", "dedupe": "Model copies",
  "packages": "Packages", "models": "All models", "compress": "Compress", "expand": "Expand",
  "history": "All changes", "trash": "Empty Trash", "reminders": "Schedule",
  "watch": "Latest report",
  "ignore": "Exclusions", "setup": "AI labeling", "doctor": "Diagnostics",
]

let guidance = [
  "clean": "Known caches are deleted permanently. Other selected files go to Trash.",
  "why": "Measured folders and system storage overlap. Expand a row for details.",
  "need":
    "Choose a target for available space. Review the suggested items before moving them to Trash.",
  "projects": "Review Git status and the size of rebuildable dependencies.",
  "slim":
    "Move rebuildable dependencies to Trash. Your next build may need to download them again.",
  "archive":
    "Only idle projects backed by Git are eligible. Epura verifies the remote before archiving.",
  "restore": "Recover archived projects from Trash or clone the recorded Git remote.",
  "docker": "Only unused resources are listed. Removing a volume permanently deletes its data.",
  "xcode": "Simulator removal is permanent. Build folders go to Trash.",
  "tools": "Run installed tools’ cleanup commands. Their effects cannot be undone in Epura.",
  "models": "Local weights in Ollama, Hugging Face and LM Studio.",
  "history": "Select items still in Trash to restore them to their original locations.",
  "trash": "This affects every item in Finder’s Trash.",
  "ignore": "Add a path or glob, or select an existing rule to remove it.",
  "setup": "The scanner stays offline unless you enable AI in Scan Options.",
  "doctor": "Check the active provider and available local model servers.",
  "reminders": "Pick a schedule and review the change. Reminders only report usage.",
]

@MainActor final class Store: ObservableObject {
  @Published var page: String? = "overview"
  @Published var mode = "overview"
  @Published var report: Report?
  @Published var request = Request(mode: "overview")
  @Published var chosen = Set<String>()
  @Published var group = ""
  @Published var query = ""
  @Published var order = "Default"
  @Published var busy = false
  @Published var writing = false
  @Published var notice = ""
  @Published var error = ""
  @Published var review = false
  @Published var confirm = ""
  @Published var options = false
  @Published var expanded: String?
  @Published var updated: Date?
  private var revision = 0
  private var selections: [String: Set<String>] = [:]
  private var cache: [String: (Report, Date, Request)] = [:]

  var single: Bool { ["setup", "reminders", "trash", "unsort"].contains(mode) }
  var current: Page { pages.first { $0.id == page } ?? pages[0] }
  var rows: [Finding] { report?.rows ?? [] }
  var selected: [Finding] { rows.filter { chosen.contains($0.id) } }
  var visible: [Finding] {
    var list = rows.filter { row in
      (group.isEmpty || row.group == group)
        && (query.isEmpty
          || [row.name, row.path, row.group, row.detail].contains {
            $0.localizedCaseInsensitiveContains(query)
          })
    }
    switch order {
    case "Largest": list.sort { $0.size > $1.size }
    case "Smallest": list.sort { $0.size < $1.size }
    case "Name": list.sort { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    default: break
    }
    return list
  }

  func change(_ next: String) {
    guard !writing else { return }
    revision += 1
    selections[mode] = chosen
    let samePage = current.modes.contains(request.mode)
    mode = next
    query = ""
    group = ""
    order = "Default"
    expanded = nil
    error = ""
    busy = false
    chosen.removeAll()
    if !["setup", "ignore", "reminders", "doctor", "history", "watch", "trash"].contains(next),
      let (data, date, settings) = cache[next],
      !samePage
        || (settings.root == request.root && settings.minimum == request.minimum
          && settings.large == request.large && settings.duplicate == request.duplicate
          && settings.foldersOnly == request.foldersOnly && settings.ai == request.ai)
    {
      chosen = selections[next] ?? []
      report = data
      updated = date
      request = settings
      return
    }
    let root =
      current.modes.contains(request.mode) && !["restore", "unsort"].contains(next)
      ? request.root : ""
    if samePage {
      request.mode = next
      request.root = root
      request.secret = ""
      request.model = ""
    } else {
      request = Request(mode: next, root: root)
    }
    request.value = ["need": "30 GB", "setup": "off", "reminders": "month"][next] ?? ""
    request.url = "http://localhost:11434/v1"
    report = nil
    updated = nil
    if !["need", "expand"].contains(next) { load() }
  }

  func load(commit: Bool = false) {
    guard !writing else { return }
    var payload = request
    if commit {
      guard confirm == "yes", !chosen.isEmpty else { return }
      payload.confirm = confirm
      payload.ids = Array(chosen)
      review = false
      confirm = ""
      writing = true
    } else {
      payload.secret = ""
      chosen.removeAll()
      expanded = nil
      group = ""
    }
    busy = true
    error = ""
    revision += 1
    let token = revision
    let job = payload
    Task {
      do {
        let data = try await Task.detached { try Backend.call(job) }.value
        guard token == revision else { return }
        let result = try JSONDecoder().decode(Response.self, from: data)
        if let message = result.error {
          throw NSError(domain: "Epura", code: 2, userInfo: [NSLocalizedDescriptionKey: message])
        }
        if let message = result.result {
          writing = false
          busy = false
          chosen.removeAll()
          cache.removeAll()
          selections.removeAll()
          report = nil
          request.secret = ""
          if mode == "ignore" { request.value = "" }
          notice = message
          load()
          return
        }
        let response = try JSONDecoder().decode(Report.self, from: data)
        report = response
        updated = Date()
        cache[mode] = (response, Date(), job)
      } catch {
        if token != revision { return }
        self.error = error.localizedDescription
        report = nil
        cache[mode] = nil
      }
      busy = false
      writing = false
    }
  }

  func chooseFolder() {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = true
    panel.canChooseFiles = mode == "ignore"
    if panel.runModal() == .OK, let url = panel.url {
      if mode == "ignore" { request.value = url.path } else { request.root = url.path }
      load()
    }
  }

  func export() {
    guard let report else { return }
    let panel = NSSavePanel()
    panel.nameFieldStringValue = "Epura-\(mode).json"
    if panel.runModal() == .OK, let url = panel.url {
      do {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        try encoder.encode(report).write(to: url, options: .atomic)
      } catch { notice = error.localizedDescription }
    }
  }
}

// System glass only behind the floating selection controls. Older SDKs can
// still use AppKit's public NSGlassEffectView when running on macOS 26.
struct SelectionMaterial: NSViewRepresentable {
  func makeNSView(context: Context) -> NSView {
    if #available(macOS 26, *), let glass = NSClassFromString("NSGlassEffectView") as? NSView.Type {
      let view = glass.init()
      view.setValue(24.0, forKey: "cornerRadius")
      return view
    }
    let view = NSVisualEffectView()
    view.material = .popover
    view.blendingMode = .withinWindow
    return view
  }
  func updateNSView(_ view: NSView, context: Context) {}
}

struct Gauge: View {
  let used: Double
  var body: some View {
    ZStack {
      Canvas { context, size in
        let mid = CGPoint(x: size.width / 2, y: size.height / 2)
        let radius = size.width / 2 - 3
        for index in 0..<92 {
          let fraction = Double(index) / 91
          let angle = 2.32 + fraction * 4.785
          let length: CGFloat = index % 7 == 0 ? 19 : 13
          var path = Path()
          for distance in [radius, radius - length] {
            let point = CGPoint(x: mid.x + cos(angle) * distance, y: mid.y + sin(angle) * distance)
            if distance == radius { path.move(to: point) } else { path.addLine(to: point) }
          }
          let color = Color(hue: 0.48 + fraction * 0.16, saturation: 0.77, brightness: 0.88)
          context.stroke(
            path, with: .color(fraction <= used ? color : .secondary.opacity(0.21)),
            style: StrokeStyle(lineWidth: 2.65, lineCap: .round))
        }
      }
      VStack(spacing: 1) {
        Text(used.formatted(.percent.precision(.fractionLength(0))))
          .font(.system(size: 34, weight: .semibold, design: .rounded)).monospacedDigit()
        Text("Used").foregroundStyle(.secondary)
      }
      Image(systemName: "internaldrive.fill").font(.title2).foregroundStyle(.secondary).offset(
        y: 61)
    }.frame(width: 174, height: 174).accessibilityElement(children: .combine)
  }
}

struct Overview: View {
  let data: Report
  @Binding var filter: String
  @State private var hover = ""
  var body: some View {
    let totals = Dictionary(grouping: data.rows, by: \.group).mapValues {
      $0.reduce(Int64(0)) { $0 + $1.size }
    }
    let groups = totals.keys.sorted { totals[$0]! > totals[$1]! }
    let total = totals.values.reduce(0, +)
    HStack(spacing: 30) {
      VStack(spacing: 1) {
        Gauge(used: 1 - Double(data.free) / Double(max(data.total, 1)))
        Text("\(bytes(data.free)) available").font(.headline)
        Text("of \(bytes(data.total))").foregroundStyle(.secondary)
      }.frame(width: 185)
      Divider().frame(height: 175)
      VStack(alignment: .leading, spacing: 11) {
        HStack(alignment: .firstTextBaseline) {
          Text("Scan results").font(.title3.weight(.semibold))
          Spacer()
          Text(bytes(total)).font(.title3.weight(.semibold)).monospacedDigit()
        }
        GeometryReader { geo in
          HStack(spacing: 0) {
            ForEach(groups, id: \.self) { key in
              Rectangle().fill(groupColor(key))
                .frame(width: geo.size.width * CGFloat(totals[key]!) / CGFloat(max(1, total)))
                .opacity(hover.isEmpty || hover == key ? 1 : 0.4)
                .onHover { hover = $0 ? key : "" }
                .onTapGesture { filter = filter == key ? "" : key }
                .help("\(key) · \(bytes(totals[key]!))")
            }
          }.clipShape(Capsule())
        }.frame(height: 10)
        LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 4) {
          ForEach(groups, id: \.self) { key in
            Button {
              filter = filter == key ? "" : key
            } label: {
              HStack(spacing: 6) {
                Circle().fill(groupColor(key)).frame(width: 8, height: 8)
                Text(key).lineLimit(1)
                Spacer()
                Text(bytes(totals[key]!)).monospacedDigit().foregroundStyle(.secondary)
              }.padding(5).background(
                groupColor(key).opacity(hover == key || filter == key ? 0.12 : 0),
                in: RoundedRectangle(cornerRadius: 6)
              ).contentShape(Rectangle())
            }.buttonStyle(.plain).onHover { hover = $0 ? key : "" }
          }
        }
        Text("Includes protected items. Select a category to filter.").font(.callout)
          .foregroundStyle(.secondary)
      }
    }.padding(.vertical, 14)
  }
}

struct Trend: View {
  let points: [[Double]]
  var body: some View {
    VStack(alignment: .leading) {
      Text("Available space (GB)").font(.headline)
      Chart(points, id: \.self) { pair in
        LineMark(
          x: .value("Date", Date(timeIntervalSince1970: pair[0])), y: .value("GB", pair[1] / 1e9)
        )
        .foregroundStyle(ocean).symbol(.circle)
      }.chartYScale(domain: .automatic(includesZero: false)).frame(height: 130)
    }.padding(.vertical)
  }
}

struct OptionsView: View {
  @ObservedObject var store: Store
  @State var draft: Request
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      Text("Scan Options").font(.title2.bold())
      Form {
        if !["dedupe", "models"].contains(draft.mode) {
          Stepper("Folders from \(draft.minimum) MB", value: $draft.minimum, in: 1...5000)
          Toggle("Folders only", isOn: $draft.foldersOnly)
          Stepper(
            "Large files from \(draft.large) MB", value: $draft.large, in: 1...10000, step: 10)
        }
        Stepper(
          "Copies and models from \(draft.duplicate) MB", value: $draft.duplicate, in: 1...5000)
        if !["dedupe", "models"].contains(draft.mode) {
          Toggle("Label unknown folders with AI", isOn: $draft.ai)
        }
      }
      if !["dedupe", "models"].contains(draft.mode) {
        Text(
          "When enabled, the provider in Settings receives unknown paths and sizes. File contents stay on this Mac."
        )
        .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
      }
      HStack {
        Spacer()
        Button("Cancel") { store.options = false }.keyboardShortcut(.cancelAction)
        Button("Scan") {
          store.request = draft
          store.options = false
          store.load()
        }.keyboardShortcut(.defaultAction)
      }
    }.padding(24).frame(width: 420)
  }
}

struct SettingsStrip: View {
  @ObservedObject var store: Store
  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      switch store.mode {
      case "need", "ignore":
        HStack {
          TextField(
            store.mode == "need" ? "Target free space, e.g. 30 GB" : "~/Projects/*/data",
            text: $store.request.value
          ).textFieldStyle(.roundedBorder)
            .onSubmit { store.load() }
          if store.mode == "ignore" {
            Button("Choose…") { store.chooseFolder() }
          }
          Button(store.mode == "need" ? "Build Plan" : "Preview Rule") { store.load() }
            .buttonStyle(.borderedProminent)
        }
      case "grew", "reminders", "setup":
        HStack {
          if store.mode == "grew" {
            TextField("Compare since 7d, 2w or 1m", text: $store.request.value)
              .textFieldStyle(.roundedBorder).frame(width: 210)
              .onSubmit { store.load() }
            Button("Measure") { store.load() }
          } else {
            Picker(
              store.mode == "reminders" ? "Frequency" : "Provider", selection: $store.request.value
            ) {
              if store.mode == "reminders" {
                Text("Weekly").tag("week")
                Text("Monthly").tag("month")
                Text("Off").tag("off")
              } else {
                Text("Off").tag("off")
                Text("Local server").tag("local")
                Text("Groq").tag("groq")
                Text("Google Gemini").tag("gemini")
              }
            }.frame(width: 245).onChange(of: store.request.value) { _ in
              store.request.secret = ""
              store.load()
            }
          }
          Spacer()
        }
        if store.mode == "setup" && store.request.value == "local" {
          HStack {
            TextField("Server URL", text: $store.request.url)
            TextField("Model", text: $store.request.model)

          }.textFieldStyle(.roundedBorder)
        } else if store.mode == "setup" && store.request.value != "off" {
          SecureField("API key", text: $store.request.secret).textFieldStyle(.roundedBorder)
        }
      default: EmptyView()
      }
    }
  }
}

struct ItemRow: View {
  let row: Finding
  let home: String
  let peak: Int64
  @ObservedObject var store: Store
  private var open: Bool { store.expanded == row.id }
  private var icon: String {
    switch row.group {
    case "Caches": return "tray.full.fill"
    case "Projects", "Project": return "folder.fill"
    case "Duplicates", "Duplicate": return "square.on.square.fill"
    case "Protected": return "lock.fill"
    case "Large files": return "doc.fill"
    case "Models": return "cpu"
    case "Grew": return "arrow.up.right"
    case "Shrank": return "arrow.down.right"
    default: return store.current.icon
    }
  }
  private func reveal(_ path: String) {
    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
  }
  private var secondary: String {
    if row.path.isEmpty { return row.detail }
    let path = row.path.hasPrefix(home + "/") ? "~" + row.path.dropFirst(home.count) : row.path
    return ["history", "slim", "projects", "downloads", "sort", "grew"].contains(store.mode)
      ? row.detail + " · " + path : path
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      HStack(spacing: 12) {
        if row.canSelect {
          Toggle(
            row.name,
            isOn: Binding(
              get: { store.chosen.contains(row.id) },
              set: { selected in
                if selected { store.chosen.insert(row.id) } else { store.chosen.remove(row.id) }
              })
          ).labelsHidden().toggleStyle(.checkbox).frame(width: 16)
        } else if !row.blocked.isEmpty {
          Image(systemName: "lock").foregroundStyle(.secondary).frame(width: 16).help(row.blocked)
        }
        Button {
          store.expanded = open ? nil : row.id
        } label: {
          HStack(spacing: 12) {
            Image(systemName: icon).font(.system(size: 19, weight: .medium))
              .foregroundStyle(groupColor(row.group)).frame(width: 26)
            VStack(alignment: .leading, spacing: 3) {
              Text(row.name).fontWeight(.medium).lineLimit(1).truncationMode(.middle)
              if !secondary.isEmpty {
                Text(secondary).font(.callout).foregroundStyle(.secondary).lineLimit(1)
                  .truncationMode(.middle)
              }
            }
            Spacer(minLength: 5)
            if row.destructive {
              Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange).help(
                row.action)
            }
            Text(row.group).font(.callout).foregroundStyle(.secondary).lineLimit(1).frame(
              maxWidth: 130, alignment: .trailing)
            if peak > 0 {
              VStack(alignment: .trailing, spacing: 5) {
                Text(bytes(row.size)).monospacedDigit()
                GeometryReader { geo in
                  ZStack(alignment: .leading) {
                    Capsule().fill(.quaternary)
                    Capsule().fill(groupColor(row.group)).frame(
                      width: geo.size.width * CGFloat(row.size) / CGFloat(max(1, peak)))
                  }
                }.frame(width: 80, height: 4)
              }.frame(width: 92, alignment: .trailing)
            }
            Image(systemName: open ? "chevron.up" : "chevron.down").font(.caption).foregroundStyle(
              .secondary)
          }.contentShape(Rectangle())
        }.buttonStyle(.plain)
      }
      if open {
        VStack(alignment: .leading, spacing: 7) {
          if !row.detail.isEmpty { Text(row.detail).textSelection(.enabled) }
          if !row.path.isEmpty {
            Text(row.path).textSelection(.enabled).foregroundStyle(.secondary)
          }
          if !row.blocked.isEmpty { Label(row.blocked, systemImage: "lock") }
          if row.canSelect {
            Text(row.action).fontWeight(.semibold).foregroundColor(
              row.destructive ? .red : .secondary)
          }
          HStack {
            if row.path.hasPrefix("/") {
              Button("Show in Finder") { reveal(row.path) }
              Button("Copy Path") {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(row.path, forType: .string)
              }
            }
            if !row.original.isEmpty { Button("Show Original") { reveal(row.original) } }
          }.controlSize(.small)
        }.padding(.leading, 40).padding(.bottom, 6)
      }
    }.padding(.vertical, 11).padding(.horizontal, 7)
      .background(
        store.chosen.contains(row.id) ? ocean.opacity(0.075) : .clear,
        in: RoundedRectangle(cornerRadius: 8))
  }
}

struct Review: View {
  @ObservedObject var store: Store
  var body: some View {
    let items = store.selected
    let dangerous = items.contains { $0.destructive }
    VStack(alignment: .leading, spacing: 14) {
      Text("Review changes").font(.title.bold())
      if dangerous {
        Label("Permanent actions cannot be undone.", systemImage: "exclamationmark.triangle.fill")
          .foregroundStyle(.orange)
      }
      if items.contains(where: { $0.action == "Move to Trash" || $0.action == "Archive" }) {
        Text("Trashed files still use storage until you empty the Trash.").foregroundStyle(
          .secondary)
      }
      if store.mode == "setup" && store.request.value == "local" {
        Text(store.request.url + " · " + store.request.model).textSelection(.enabled)
      }
      ScrollView {
        LazyVStack(alignment: .leading, spacing: 7) {
          ForEach(items) { row in
            Divider()
            HStack {
              Text(row.action).fontWeight(.semibold).foregroundColor(row.destructive ? .red : ocean)
              Spacer()
              if row.size > 0 { Text(bytes(row.size)).monospacedDigit() }
            }
            Text(row.name).fontWeight(.medium)
            if !row.path.isEmpty { Text(row.path).textSelection(.enabled) }
            Text(row.detail).foregroundStyle(.secondary).textSelection(.enabled)
          }
        }
      }.frame(maxHeight: 300)
      TextField("Type yes to confirm", text: $store.confirm).textFieldStyle(.roundedBorder)
      HStack {
        Spacer()
        Button("Cancel") { store.review = false }.keyboardShortcut(.cancelAction)
        Button(
          Set(items.map(\.action)).count == 1 ? items.first?.action ?? "Apply" : "Apply Changes"
        ) {
          store.load(commit: true)
        }.buttonStyle(.borderedProminent).tint(dangerous ? .red : ocean).disabled(
          store.confirm != "yes")
      }
    }.padding(26).frame(width: 540)
  }
}

struct Results: View {
  @ObservedObject var store: Store
  let data: Report
  var body: some View {
    let items = store.visible
    let peak = items.map(\.size).max() ?? 0
    let groups = Set(data.rows.map(\.group)).sorted()
    VStack(alignment: .leading, spacing: 0) {
      if ["overview", "clean"].contains(store.mode) {
        Overview(data: data, filter: $store.group)
      } else if data.series.count > 1 {
        Trend(points: data.series)
      }
      if !data.summary.isEmpty {
        Text(data.summary).foregroundStyle(.secondary).textSelection(.enabled).padding(.vertical, 7)
      }
      if store.single, let row = data.rows.first {
        VStack(alignment: .leading, spacing: 12) {
          Text(row.detail).fixedSize(horizontal: false, vertical: true)
          Button(row.action + "…") {
            store.chosen = [row.id]
            store.confirm = ""
            store.review = true
          }.buttonStyle(.borderedProminent).tint(row.destructive ? .red : ocean)
        }.padding(.top, 12)
      } else if !data.rows.isEmpty {
        HStack {
          Text("\(items.count) \(items.count == 1 ? "item" : "items")").font(.headline)
          Spacer()
          if groups.count > 1 && store.mode != "history" {
            Picker("Filter", selection: $store.group) {
              Text("All groups").tag("")
              ForEach(groups, id: \.self) { Text($0).tag($0) }
            }.labelsHidden().frame(width: 142)
          }
          Picker("Sort", selection: $store.order) {
            ForEach(["Default", "Largest", "Smallest", "Name"], id: \.self) { Text($0) }
          }.labelsHidden().frame(width: 110)
          Menu {
            Button("Select Visible") { store.chosen.formUnion(items.filter(\.canSelect).map(\.id)) }
            Button("Deselect Visible") { store.chosen.subtract(items.map(\.id)) }
          } label: {
            Image(systemName: "checklist")
          }.fixedSize().help("Selection options")
        }.padding(.vertical, 10)
        Divider()
      }
      if items.isEmpty {
        if !store.query.isEmpty || data.rows.isEmpty && data.summary.isEmpty {
          VStack(spacing: 12) {
            Image(systemName: store.query.isEmpty ? "checkmark.circle" : "magnifyingglass").font(
              .largeTitle)
            Text(store.query.isEmpty ? "No eligible items found" : "No matches").font(.headline)
          }.foregroundStyle(.secondary).frame(maxWidth: .infinity).padding(.vertical, 58)
        }
      }
      if !store.single {
        LazyVStack(spacing: 0) {
          ForEach(items) { row in
            ItemRow(row: row, home: data.home, peak: peak, store: store)
            Divider()
          }
        }
      }
    }
  }
}

struct Workspace: View {
  @StateObject var store = Store()
  @State private var showHelp = false
  var sidebar: some View {
    List(selection: $store.page) {
      ForEach(sections, id: \.0) { section in
        Section(section.0) {
          ForEach(section.1) { item in
            Label(item.title, systemImage: item.icon).tag(item.id)
          }
        }
      }
    }.listStyle(.sidebar).navigationSplitViewColumnWidth(min: 185, ideal: 212, max: 270)
      .disabled(store.writing)
      .onChange(of: store.page) { page in
        if let page { store.change(page) }
      }
  }
  var selectionBar: some View {
    let count = store.chosen.count
    let total = store.selected.reduce(Int64(0)) { $0 + $1.size }
    return HStack(spacing: 14) {
      Text("\(count) selected").fontWeight(.medium)
      if total > 0 { Text(bytes(total)).monospacedDigit().foregroundStyle(.secondary) }
      Button("Clear") { store.chosen.removeAll() }.buttonStyle(.plain).foregroundStyle(.secondary)
      Divider().frame(height: 18)
      Button("Review") {
        store.confirm = ""
        store.review = true
      }
      .buttonStyle(.borderedProminent).controlSize(.large).fixedSize()
    }.fixedSize().padding(.leading, 20).padding(.trailing, 10).padding(.vertical, 9)
      .background(SelectionMaterial()).background(.regularMaterial).clipShape(Capsule())
      .overlay(Capsule().stroke(.quaternary))
      .shadow(color: .black.opacity(0.12), radius: 10, y: 4).padding(.bottom, 20)
  }
  var header: some View {
    VStack(alignment: .leading, spacing: 12) {
      if store.current.id == "overview" {
        HStack {
          Label(
            store.request.root.isEmpty ? "Home volume" : "Custom scan", systemImage: "internaldrive"
          )
          .font(.headline)
          Spacer()
          Picker("Cleanup", selection: Binding(get: { store.mode }, set: { store.change($0) })) {
            Text("Move to Trash").tag("overview")
            Text("Delete verified caches").tag("clean")
          }.fixedSize()
        }
      } else if store.current.modes.count > 1 {
        Picker("View", selection: Binding(get: { store.mode }, set: { store.change($0) })) {
          ForEach(store.current.modes, id: \.self) { key in Text(names[key] ?? key).tag(key) }
        }.labelsHidden().pickerStyle(.segmented).fixedSize()
      }
      if let tip = guidance[store.mode] {
        Text(tip).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
      }
      SettingsStrip(store: store)
      if !store.request.root.isEmpty {
        HStack {
          Image(systemName: "folder")
          Text(store.request.root).lineLimit(1).truncationMode(.middle)
          Button("Reset") {
            store.request.root = ""
            store.load()
          }.buttonStyle(.link)
        }.foregroundStyle(.secondary)
      }
    }.frame(maxWidth: .infinity, alignment: .leading).disabled(store.writing)
  }
  var detail: some View {
    VStack(spacing: 0) {
      ScrollView {
        VStack(alignment: .leading, spacing: 10) {
          header
          if store.busy {
            VStack(spacing: 16) {
              ProgressView()
              Text(
                store.writing
                  ? "Verifying and applying changes…"
                  : "Checking \(store.current.title.lowercased())…"
              )
              .foregroundStyle(.secondary)
            }.frame(maxWidth: .infinity).padding(.top, 105)
          } else if !store.error.isEmpty {
            Text(store.error).textSelection(.enabled).padding(.top)
            Button("Try Again") { store.load() }
          } else if let data = store.report {
            Results(store: store, data: data)
          } else if store.mode == "expand" {
            Button("Choose Folder…") { store.chooseFolder() }
          }
        }.padding(.horizontal, 28).padding(.top, 18).padding(.bottom, 24)
      }.id(store.mode)
      if !store.single && !store.chosen.isEmpty && !store.busy { selectionBar.padding(.top, 10) }
    }.navigationTitle(store.current.title)
      .navigationSubtitle(
        store.updated.map { "Updated " + $0.formatted(date: .omitted, time: .shortened) } ?? ""
      )
      .searchable(text: $store.query, placement: .toolbar, prompt: "Search results")
      .toolbar {
        ToolbarItemGroup {
          if [
            "overview", "clean", "projects", "slim", "archive", "downloads", "sort", "packages",
            "compress", "expand",
          ].contains(store.mode) {
            Button {
              store.chooseFolder()
            } label: {
              Label("Choose Folder", systemImage: "folder.badge.plus")
            }.help("Choose folder")
          }
          if ["overview", "clean", "dedupe", "models", "need"].contains(store.mode) {
            Button {
              store.options = true
            } label: {
              Label("Scan Options", systemImage: "slider.horizontal.3")
            }.help("Scan options")
          }
          Button {
            store.load()
          } label: {
            Label("Refresh", systemImage: "arrow.clockwise")
          }
          .keyboardShortcut("r").disabled(store.busy).help("Refresh and clear selection")
          Menu {
            Button("Export Report…") { store.export() }.disabled(store.report == nil)
            Button("Epura Help") { showHelp = true }
          } label: {
            Label("More", systemImage: "ellipsis.circle")
          }
        }
      }.disabled(store.writing)
  }
  var body: some View {
    NavigationSplitView {
      sidebar
    } detail: {
      detail
    }
    .frame(minWidth: 880, minHeight: 630)
    .onAppear { if store.report == nil && !store.busy { store.load() } }
    .sheet(isPresented: $store.review, onDismiss: { if store.single { store.chosen.removeAll() } })
    { Review(store: store) }
    .sheet(isPresented: $store.options) { OptionsView(store: store, draft: store.request) }
    .sheet(isPresented: $showHelp) {
      VStack(alignment: .leading, spacing: 14) {
        Text("Using Epura").font(.title.bold())
        Text(
          "Click a row for its path, explanation and Finder actions. Check items across filters, then review the full selection before typing yes."
        )
        Text(
          "Overview sends files to Trash by default. Delete caches permanently removes verified caches. Restore eligible items in History."
        )
        Text(
          "Space Explorer measures the whole volume. Changes tracks available space over time. Deduplication uses APFS clones, keeping each copy accessible."
        )
        Text(
          "Use the folder and slider controls to narrow a scan. Refresh with ⌘R. Export saves a JSON report containing paths."
        )
        Button("Done") { showHelp = false }.keyboardShortcut(.defaultAction)
      }.padding(24).frame(width: 465)
    }
    .alert(
      "Epura", isPresented: Binding(get: { !store.notice.isEmpty }, set: { _ in store.notice = "" })
    ) {
      Button("OK") { store.notice = "" }
    } message: {
      Text(store.notice)
    }
  }
}

@main
enum Launcher {
  @MainActor static func main() throws {
    // Exercise the installed GUI-to-engine path without opening a window or moving any files.
    if CommandLine.arguments.count == 3 && CommandLine.arguments[1] == "--check-scan" {
      let request = Request(mode: "overview", root: CommandLine.arguments[2], minimum: 1)
      let data = try Backend.call(request)
      _ = try JSONDecoder().decode(Report.self, from: data)
      FileHandle.standardOutput.write(data)
      return
    }
    Epura.main()
  }
}

struct Epura: App {
  var body: some Scene {
    Window("Epura", id: "main") { Workspace() }
      .defaultSize(width: 1050, height: 760)
      .windowResizability(.contentMinSize)
  }
}
