import SwiftUI

struct OverviewScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var map: MapModel
  @ObservedObject var cleanup: ListModel
  @ObservedObject var history: ListModel
  @ObservedObject var compress: ListModel
  @ObservedObject var downloads: ListModel
  @ObservedObject var models: ListModel
  @ObservedObject var projects: ListModel
  let health: Health  // each part watches it by itself; it changes every few seconds
  @ObservedObject var memory: ListModel
  @State private var parking: [Finding] = []
  @State private var hover: Kind?
  @State private var asking = false
  @State private var span = Span.month
  @State private var grew = true
  @Environment(\.room) private var room

  enum Span: Double, CaseIterable {
    case week = 7
    case month = 31
    case year = 366
    var title: String { self == .week ? "Week" : self == .month ? "Month" : "Year" }
  }

  var body: some View {
    Page(spacing: 24) {
      VitalStrip(
        chosen: $app.vital, disk: app.disk, health: health)
      switch app.vital {
      case .storage: storage
      case .memory: MemoryView(health: health, list: memory, asking: $parking)
      case .heat, .battery: HealthView(vital: app.vital, health: health).id(app.vital)
      }
    }
    .overlay(alignment: .bottom) {
      if app.vital == .memory { ActionBar(list: memory, items: [], verb: "") { _ in } }
    }
    .sheet(isPresented: $asking) { WhySheet() }
    .parks($parking, with: memory)
    .keepsLooking(at: memory, unless: app.vital != .memory || !parking.isEmpty)
  }

  @ViewBuilder private var storage: some View {
    drive
    if map.sizes.isEmpty {
      RoundedRectangle(cornerRadius: 7).fill(.quaternary.opacity(0.6)).frame(height: 28)
    } else {
      StorageBar(sizes: map.sizes, disk: app.disk, hover: $hover) { kind in
        app.show(kind)
      }
    }
    // Side by side, or below each other before any words are cut off.
    let columns =
      room.width < 860
      ? AnyLayout(VStackLayout(spacing: 14)) : AnyLayout(HStackLayout(alignment: .top, spacing: 14))
    columns {
      makeRoom
      VStack(spacing: 14) {
        trend
        changes
      }
    }.fixedSize(horizontal: false, vertical: true)  // both sides end level
  }

  private var drive: some View {
    let best = best
    // How much is free is said right above. This says what you can do about it.
    let safe = [(Place.cleanup, cleanup), (.compress, compress), (.downloads, downloads)]
      .reduce(Int64(0)) { $0 + Way.bytes($1.0, $1.1) }
    let looking = cleanup.first
    return HStack(spacing: 16) {
      VStack(alignment: .leading, spacing: 3) {
        Rolling(
          text: safe > 0 ? "\(size(safe)) can go safely" : looking ? "Looking for what can go" : "Nothing to clear right now",
          value: Double(safe)
        ).font(.lead).accessibilityAddTraits(.isHeader)
        HStack(spacing: 4) {
          Text("\(FileManager.default.displayName(atPath: "/")), \(size(app.disk.total)) ·")
            .foregroundStyle(.secondary)
          Button("Why isn’t more free?") { asking = true }.buttonStyle(Words()).foregroundStyle(Color.accentColor)
        }
      }
      Spacer()
      if map.scanning || map.asked {
        HStack(spacing: 10) {
          Rolling(text: "\(map.files.formatted()) files", value: Double(map.files), rolls: false)
            .font(.note).foregroundStyle(.secondary)
          SwiftUI.ProgressView(value: map.fraction).frame(width: 90)
        }.transition(.opacity)
      }
      if let (place, label) = best {
        Button {
          if place == .downloads { app.sortingShown = false }
          app.go(place)
        } label: {
          Text(label)
        }.buttonStyle(Prominent())
      }
    }
  }

  /// The most room you can make without missing anything, and where.
  private var best: (Place, String)? {
    let ways = [(Place.cleanup, cleanup), (.compress, compress), (.downloads, downloads)]
      .map { ($0, Way.bytes($0, $1)) }
    guard let (place, bytes) = ways.max(by: { $0.1 < $1.1 }), bytes > 0 else { return nil }
    switch place {
    case .compress: return (place, "Compress to Free \(size(bytes))")
    case .downloads: return (place, "Clear \(size(bytes)) of Downloads")
    default: return (place, "Clean Up \(size(bytes))")
    }
  }

  // MARK: Make room

  private var makeRoom: some View {
    let ways = Way.all(
      cleanup: cleanup, compress: compress, downloads: downloads, models: models,
      projects: projects)
    return VStack(alignment: .leading, spacing: 0) {
      Text("Make Room").font(.heading).padding(.horizontal, 18).padding(.top, 17)
        .padding(.bottom, 5)
      // One list: what's safe first, and what has nothing now last.
      ForEach(ways.filter(\.has) + ways.filter { !$0.has }) { way in
        WayRow(way: way) {
          if way.place == .downloads { app.sortingShown = false }  // to what can go
          app.go(way.place)
        }
      }
      sorting
    }.padding(.bottom, 8).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
      .card()
  }

  /// Sorting frees nothing, so it has its own line instead of a size.
  @ViewBuilder private var sorting: some View {
    if let info = SortingInfo.read(app.sorting.summaries["sorting"]), info.waiting > 0 {
      WayRow(
        way: Way(
          place: .downloads, title: "Sort Downloads into folders",
          note: "With a way back for every file", bytes: 0, safe: true),
        amount: info.waiting.formatted() + (info.waiting == 1 ? " file" : " files")
      ) {
        app.sortingShown = true
        app.go(.downloads)
      }
    }
  }

  // MARK: Over time

  private var points: [FreePoint] {
    let from = Date().addingTimeInterval(-span.rawValue * 86400)
    return (app.growth?.series ?? []).filter { $0.count == 2 }.map {
      FreePoint(date: Date(timeIntervalSince1970: $0[0]), free: $0[1])
    }.filter { $0.date >= from }
  }

  private var trend: some View {
    let marks = Dictionary(
      grouping: history.rows.filter {
        $0.mode == "history" && !HistoryScreen.back.contains($0.step)
      }, by: \.tag
    ).compactMap { run, rows -> Marker? in
      guard let date = rows.compactMap(\.date).min() else { return nil }
      // What's still in the Trash made no room yet.
      let bytes = rows.reduce(Int64(0)) { $0 + ($1.part > 0 ? 0 : $1.size) }
      return bytes > 50_000_000 ? Marker(id: run, date: date, bytes: bytes) : nil
    }
    return Block("Free Space") {
      Picker("Time", selection: $span) {
        ForEach(Span.allCases, id: \.self) { Text($0.title).tag($0) }
      }.pickerStyle(.segmented).labelsHidden().fixedSize()
    } content: {
      Group {
        if points.count > 1 {
          FreeSpaceChart(points: points, marks: marks)
        } else {
          Text("The line starts with your next few scans.").foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
      }.frame(minHeight: 170, idealHeight: 170, maxHeight: .infinity)
    }
  }

  /// Two folders called "models" are told apart by the folder they're in.
  private func name(_ row: Finding, among rows: [Finding]) -> String {
    let path = row.path as NSString
    let same = rows.filter { ($0.path as NSString).lastPathComponent == path.lastPathComponent }
    let above = (path.deletingLastPathComponent as NSString).lastPathComponent
    return same.count > 1 ? above + "/" + path.lastPathComponent : path.lastPathComponent
  }

  private var changes: some View {
    let all = app.growth?.rows ?? []
    let rows = Array(all.filter { $0.group == (grew ? "Grew" : "Shrank") }.prefix(5))
    let since = all.first?.date
    return Block(
      since.map { "Changed Since " + $0.formatted(.dateTime.day().month(.wide)) } ?? "Changed Lately"
    ) {
      Picker("Which", selection: $grew) {
        Text("Grew").tag(true)
        Text("Shrank").tag(false)
      }.pickerStyle(.segmented).labelsHidden().fixedSize()
    } content: {
      VStack(spacing: 0) {
        if rows.isEmpty {
          Text(
            app.growth == nil
              ? "Epura compares each scan with the last ones."
              : app.growth?.notice?.isEmpty == false ? app.growth!.notice!
              : grew ? "Nothing grew much." : "Nothing shrank much."
          ).foregroundStyle(.secondary).multilineTextAlignment(.center)
            .frame(maxWidth: .infinity, minHeight: 60)
        }
        ForEach(rows) { row in
          if row.id != rows.first?.id { Divider() }
          Button {
            app.show(row.path)
          } label: {
            HStack(spacing: 10) {
              Text(name(row, among: rows)).lineLimit(1).truncationMode(.middle)
              Spacer(minLength: 8)
              Text((grew ? "+" : "−") + size(row.size)).monospacedDigit().fontWeight(.semibold)
                .foregroundStyle(grew ? Color.grew : .safe).fixedSize()
            }
            .frame(height: 38).contentShape(Rectangle())
          }.buttonStyle(Lit(radius: 8, inset: 8)).help(short(row.path) + "\n" + row.detail)
          .contextMenu {
            Button("Show in Disk Map") { app.show(row.path) }
            Button("Show in Finder") { reveal(row.path) }
            Button("Copy Path") { copy(row.path) }
          }
        }
      }
    }
  }
}

/// A titled card with a control in its corner.
struct Block<Control: View, Content: View>: View {
  let title: String
  @ViewBuilder var control: Control
  @ViewBuilder var content: Content
  init(
    _ title: String, @ViewBuilder control: () -> Control, @ViewBuilder content: () -> Content
  ) {
    self.title = title
    self.control = control()
    self.content = content()
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      HStack {
        Text(title).font(.heading).lineLimit(1)
        Spacer(minLength: 8)
        control
      }
      content
    }.padding(18).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading).card()
  }
}

/// One way to make room, and the screen that does it.
struct Way: Identifiable {
  let place: Place
  let title: String
  let note: String
  let bytes: Int64
  let safe: Bool
  var looking = false  // no answer yet, so 0 isn't one
  var id: Place { place }
  var has: Bool { bytes > 0 || looking }

  @MainActor static func safe(_ list: ListModel) -> Int64 { sum(list) { $0.safe } }

  @MainActor private static func sum(_ list: ListModel, _ wanted: (Finding) -> Bool) -> Int64 {
    list.everything.reduce(0) { $1.canSelect && wanted($1) ? $0 + $1.size : $0 }
  }

  /// What a screen can free: the number beside it in the sidebar too.
  @MainActor static func bytes(_ place: Place, _ list: ListModel) -> Int64 {
    switch place {
    case .cleanup, .downloads: return safe(list)
    case .compress: return sum(list) { _ in true }
    // Not models that belong to another app or a project.
    case .models:
      let rows = list.rows.filter { $0.mode == "library" && $0.canSelect }
      // One that goes whole holds the ones that can go alone.
      let whole = Set(rows.filter { $0.tag == "store" }.map(\.group))
      return rows.reduce(0) { $1.tag == "store" || !whole.contains($1.group) ? $0 + $1.size : $0 }
    case .environments: return sum(list) { $0.group == "Build files" }
    case .tools: return sum(list) { $0.mode != "tools" }
    default: return 0
    }
  }

  /// What the amount is made of: only what's ticked for you, by name.
  @MainActor private static func easy(_ list: ListModel) -> String {
    let groups = Set(list.everything.filter { $0.safe && $0.canSelect }.map(\.group))
    let words = [
      ("Caches", "caches"), ("Project build files", "old build files"),
      ("Duplicate files", "extra copies"),
    ].filter { groups.contains($0.0) }.map(\.1)
    guard !words.isEmpty else { return "Caches, build files and extra copies" }
    return words == ["caches"] ? "Caches that apps make again" : sentence(words.formatted(.list(type: .and)))
  }

  @MainActor static func all(
    cleanup: ListModel, compress: ListModel, downloads: ListModel, models: ListModel,
    projects: ListModel
  ) -> [Way] {
    [
      Way(
        place: .cleanup, title: "Clean up", note: easy(cleanup),
        bytes: bytes(.cleanup, cleanup), safe: true, looking: cleanup.first),
      Way(
        place: .compress, title: "Compress apps and tools", note: "Same files, less space",
        bytes: bytes(.compress, compress), safe: true,
        looking: compress.first),
      Way(
        place: .downloads, title: "Clear used downloads", note: "Extra copies and old installers",
        bytes: bytes(.downloads, downloads), safe: true,
        looking: downloads.first),
      Way(
        place: .models, title: "AI models", note: "You’d download them again",
        bytes: bytes(.models, models), safe: false, looking: models.first),
      Way(
        place: .environments, title: "Venvs and packages", note: "From projects you’re done with",
        bytes: bytes(.environments, projects), safe: false, looking: projects.first),
    ]
  }
}

struct WayRow: View {
  let way: Way
  var amount = ""  // instead of a size
  let go: () -> Void
  var body: some View {
    Button(action: go) {
      HStack(spacing: 14) {
        VStack(alignment: .leading, spacing: 2) {
          Text(way.title).fontWeight(.medium)
            .foregroundStyle(way.has || !amount.isEmpty ? .primary : .secondary)
          Text(way.note).font(.note).foregroundStyle(.secondary)
        }.lineLimit(1)
        Spacer(minLength: 8)
        if !amount.isEmpty {
          Text(amount).font(.title3.weight(.semibold)).monospacedDigit().fixedSize()
        } else if way.bytes > 0 {
          Text(size(way.bytes)).font(.title3.weight(.semibold)).monospacedDigit().fixedSize()
            .foregroundStyle(way.safe ? Color.safe : .look)
            .help(way.safe ? "Safe: nothing you’d miss" : "Check first")
            .accessibilityLabel(size(way.bytes) + (way.safe ? ", safe" : ", check first"))
        } else if way.looking {
          SwiftUI.ProgressView().controlSize(.small)
        } else {
          Text("Nothing now").foregroundStyle(.secondary).fixedSize()
        }
        Image(systemName: "chevron.right").font(.caption.weight(.bold)).foregroundStyle(.secondary)
      }
      .padding(.horizontal, 18).padding(.vertical, 10).frame(maxHeight: .infinity)
      .contentShape(Rectangle())
    }.buttonStyle(Lit(radius: 10, inset: -6))
  }
}

/// "Why isn't more free?": what holds space back, quick answers first.
struct WhySheet: View {
  @EnvironmentObject var app: AppModel
  @Environment(\.dismiss) private var dismiss
  @State private var held: [Finding]?
  @State private var places: [Finding]?
  @State private var problem = ""
  @State private var unheld = ""  // why the quick answers couldn't be had

  private static let words: [String: (String, String)] = [
    "trash": ("Still takes space until you empty it", "trash"),
    "snapshots": ("macOS removes these when it needs the room", "clock.arrow.circlepath"),
    "update": ("Goes away once macOS has updated", "arrow.down.app"),
    "purgeable": ("macOS frees this by itself when an app needs it", "sparkles"),
    "icloud": ("Files keep their space until iCloud has them", "icloud"),
    "docker": ("Images and caches nothing uses", "shippingbox"),
  ]

  var body: some View {
    VStack(alignment: .leading, spacing: 16) {
      Text("Why isn’t more free?").font(.title3.weight(.semibold))
      ScrollView {
        VStack(alignment: .leading, spacing: 0) {
          if let held {
            ForEach(held) { row in line(row) }
            if held.isEmpty {
              Text(unheld.isEmpty ? "Nothing is holding space back." : unheld)
                .foregroundStyle(unheld.isEmpty ? .primary : Color.red).padding(.vertical, 10)
            }
          } else {
            SwiftUI.ProgressView().progressViewStyle(.linear).padding(.vertical, 20)
          }
          HStack(spacing: 10) {
            Text("What the rest is").font(.heading)
            if places == nil && problem.isEmpty { SwiftUI.ProgressView().controlSize(.small) }
          }.padding(.top, 20).padding(.bottom, 4)
          let rows = (places ?? []).filter { ["Folder", "Volume"].contains($0.group) && $0.size > 0 }
            .sorted { $0.size > $1.size }
          let peak = Double(rows.first?.size ?? 1)
          ForEach(rows.prefix(14)) { row in
            share(sentence(row.name), row.size, peak).help(row.detail)
          }
          if rows.count > 14 {
            share("Everything else", rows.dropFirst(14).reduce(0) { $0 + $1.size }, peak)
          }
          if !problem.isEmpty { Text(problem).foregroundStyle(.red) }
        }
      }.frame(height: 400)
      HStack {
        Spacer()
        Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
          .buttonStyle(Prominent(small: true))
      }
    }
    .padding(22).frame(width: 480)
    .task {
      do { held = try await Engine.report(Request("held")).rows } catch {
        unheld = error.localizedDescription
        held = []
      }
    }
    .task {
      // The map has measured every folder already, unless it's still at it.
      let known = app.map.scanning ? nil : app.map.map?.snapshot(shared: true)
      let request = Request("why", known.map { ["snapshot": $0] } ?? [:])
      do { places = try await Engine.report(request).rows } catch is CancellationError {
      } catch { problem = error.localizedDescription }
    }
  }

  private func share(_ name: String, _ bytes: Int64, _ peak: Double) -> some View {
    HStack(spacing: 12) {
      Text(name).lineLimit(1).frame(width: 226, alignment: .leading)
      Meter(value: Double(bytes), of: peak, color: Kind.apps.color, height: 5)
      Text(size(bytes)).monospacedDigit().frame(width: 74, alignment: .trailing)
    }.padding(.vertical, 6)
  }

  private func line(_ row: Finding) -> some View {
    let (words, symbol) = Self.words[row.group] ?? ("", "circle")
    return VStack(spacing: 0) {
      HStack(spacing: 12) {
        Image(systemName: symbol).font(.title3).foregroundStyle(Color.accentColor).frame(width: 26)
        VStack(alignment: .leading, spacing: 2) {
          Text(row.name).fontWeight(.medium)
          Text(words).font(.note).foregroundStyle(.secondary)
        }
        Spacer()
        if row.size > 0 { Text(size(row.size)).fontWeight(.semibold).monospacedDigit() }
        if row.group == "trash" || row.group == "docker" {
          Button("Open") {
            dismiss()
            app.go(row.group == "trash" ? .history : .tools)
          }.buttonStyle(Raised())
        }
      }.padding(.vertical, 10)
      Divider()
    }
  }
}
