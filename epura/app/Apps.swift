import SwiftUI

struct AppsScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @State private var ticked: Set<String> = []
  @State private var confirming: [Finding] = []
  @AppStorage("appsOrder") private var order = Order.size
  @Environment(\.room) private var room

  enum Order: String, CaseIterable {
    case size = "Size"
    case used = "Last Used"
    case name = "Name"
  }

  private func sorted(_ rows: [Finding]) -> [Finding] {
    switch order {
    case .size: return rows.sorted { $0.size > $1.size }
    // Longest ago first: those are the ones to look at. No date says nothing.
    case .used:
      return rows.sorted { ($0.date ?? .distantFuture, $1.size) < ($1.date ?? .distantFuture, $0.size) }
    case .name: return rows.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }
  }

  private static let caches = "Caches and logs"
  private static let saves = "Saves and settings"

  private func pieces(_ row: Finding, _ group: String? = nil) -> [Finding] {
    list.rows.filter { $0.parent == row.path && (group == nil || $0.group == group) }
  }

  private func total(_ rows: [Finding]) -> Int64 { rows.reduce(0) { $0 + $1.size } }

  var body: some View {
    let shown = list.rows.filter { list.query.isEmpty || $0.name.localizedCaseInsensitiveContains(list.query) }
    let apps = sorted(shown.filter { $0.group == "App" })
    let behind = shown.filter { $0.group == "Left behind" }
    let peak = Double(apps.map(\.size).max() ?? 1)
    Filled(
      list: list, scanning: "Measuring your apps",
      empty: Nothing(symbol: "square.grid.2x2", title: "No apps found"),
      isEmpty: apps.isEmpty && behind.isEmpty
    ) {
      WithPane(shows: current != nil) {
        Page {
          if list.query.isEmpty && !apps.isEmpty {
            Headline(
              "\(size(total(apps))) in \(plural(apps.count, "app"))",
              note: "Pick one to remove it, or only clear its caches.")
          }
          if !behind.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
              Title("Left by apps you removed")
              Rows(behind) { row($0, peak: Double(behind.map(\.size).max() ?? 1)) }
            }
          }
          if !apps.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
              HStack(spacing: 16) {
                key("The app", Kind.apps.color)
                // As everywhere: green can go, amber can't be downloaded again.
                key("What it keeps", Kind.documents.color)
                key("Caches", .safe)
              }
              Rows(apps) { row($0, peak: peak) }
            }
          }
        }
      } side: {
        if let row = current { pane(row) }
      }
    }
    .overlay(alignment: .bottom) { ActionBar(list: list, items: [], verb: "") { _ in } }
    .toolbar {
      ToolbarItem {
        Picker("Sort by", selection: $order.animation(.settle)) {
          ForEach(Order.allCases, id: \.self) { Text($0.rawValue).tag($0) }
        }.pickerStyle(.segmented).help("Sort by")
      }
    }
    .onChange(of: list.focus) { _ in tick() }
    .onChange(of: list.rows.count) { _ in tick() }
    .asks($confirming) { items in
      let bytes = total(items)
      let whole = items.contains { $0.group == "The app" }
      let title = current?.name ?? "this app"
      Confirm(
        items: items,
        title: whole ? "Remove \(title)?" : "Clear \(size(bytes)) from \(title)?",
        button: whole ? "Remove" : "Move to Trash",
        note: items.contains { $0.group == Self.saves }
          ? "It all goes to the Trash. Once you empty it, your saves are gone."
          : "It goes to the Trash. You can put it back from History.",
        allowsDirect: !whole && items.allSatisfy { !$0.direct.isEmpty },
        name: { $0.group == "The app" ? $0.name : ($0.path as NSString).lastPathComponent },
        icon: { _ in current?.path ?? "" }
      ) { items, direct in
        list.focus = nil
        list.apply(items, direct: direct)
      }
    }
  }

  private var current: Finding? {
    list.focused.flatMap { ["App", "Left behind"].contains($0.group) ? $0 : nil }
  }

  /// The app and what it makes again. Saves are yours to tick.
  private func tick() {
    guard let current else { return ticked = [] }
    ticked = Set(
      pieces(current).filter { $0.canSelect && ($0.group == "The app" || $0.safe) }.map(\.id))
  }

  private func key(_ name: String, _ color: Color) -> some View {
    HStack(spacing: 7) {
      Swatch(color: color)
      Text(name)
    }.font(.note)
  }

  private func used(_ row: Finding) -> String {
    row.date.map { ago($0).prefix(1).uppercased() + ago($0).dropFirst() } ?? ""
  }

  private func note(_ row: Finding) -> String {
    guard row.group == "App" else { return "Removed " + used(row).lowercased() }
    // Two copies of one app look the same without their folders. When each was
    // used is in its details.
    if twin(row) { return "In " + short((row.path as NSString).deletingLastPathComponent) }
    return row.date == nil ? "" : "Last used " + used(row).lowercased()
  }

  private func twin(_ row: Finding) -> Bool {
    list.rows.filter { $0.group == "App" && $0.name == row.name }.count > 1
  }

  private static func face(_ row: Finding) -> String {
    row.group == "App" ? row.path : "/System/Library/CoreServices/Installer.app"
  }

  private func row(_ row: Finding, peak: Double) -> some View {
    let old = (row.date ?? Date()) < Date().addingTimeInterval(-120 * 86400)
    let style = RowStyle(
      title: { $0.name }, note: note, warns: { old && $0.group == "App" && !twin($0) },
      icon: Self.face)
    return Row(row: row, list: list, style: style, ticks: false) { bar(row, peak) }
  }

  private func bar(_ row: Finding, _ peak: Double) -> some View {
    let caches = total(pieces(row, Self.caches).filter(\.canSelect))
    let parts: [(Int64, Color)] = [
      (row.part, Kind.apps.color), (row.size - row.part - caches, Kind.documents.color),
      (caches, Color.safe),
    ].filter { $0.0 > 0 }
    let all = Double(max(row.size, 1))
    return GeometryReader { geo in
      let whole = geo.size.width * Double(row.size) / max(peak, 1)
      HStack(spacing: 2) {
        ForEach(Array(parts.enumerated()), id: \.offset) { _, part in
          Rectangle().fill(part.1).frame(width: max(3, whole * Double(part.0) / all - 2))
        }
      }.clipShape(RoundedRectangle(cornerRadius: 3)).frame(maxHeight: .infinity)
    }.frame(width: min(300, (room.width - (current == nil ? 0 : 304)) * 0.28)).frame(height: 9)
  }

  private func pane(_ row: Finding) -> some View {
    let all = pieces(row)
    let able = all.filter { ticked.contains($0.id) }
    let caches = all.filter { $0.group == Self.caches && $0.canSelect }
    return Pane(close: { list.focus = nil }) {
      VStack(spacing: 4) {
        FileIcon(path: Self.face(row), side: 72).padding(.bottom, 4)
        Text(row.name).font(.title3.weight(.semibold)).multilineTextAlignment(.center)
        if row.date != nil {
          Text((row.group == "App" ? "Last used " : "Removed ") + used(row).lowercased())
            .foregroundStyle(.secondary)
        }
        if !row.detail.isEmpty {
          Text("Version \(row.detail)").font(.note).foregroundStyle(.secondary)
        }
      }.frame(maxWidth: .infinity)
      if !row.blocked.isEmpty {
        Text(row.blocked).foregroundStyle(Color.look).fixedSize(horizontal: false, vertical: true)
      }
      VStack(spacing: 0) {
        part("The app", "In Applications", all)
        part(Self.caches, "Made again when it needs them", all)
        part(Self.saves, "You can’t download these again", all)
        part("Stays", "macOS keeps this private to the app", all)
      }
      VStack(spacing: 8) {
        let whole = able.contains { $0.group == "The app" }
        WideButton(
          (whole || row.group != "App" ? "Remove " : "Clear ") + size(total(able)), prominent: true
        ) { confirming = able }.disabled(able.isEmpty || list.isMoving(able))
          .opacity(able.isEmpty ? 0.4 : 1)
        if !caches.isEmpty && row.group == "App" {
          WideButton("Clear Only Its Caches") { confirming = caches }.disabled(list.isMoving(caches))
        }
        if row.group == "App" { WideButton("Show in Finder") { reveal(row.path) } }
      }
      if !row.tag.isEmpty {
        Text("Installed with Homebrew. To tell it too, run brew uninstall --cask \(row.tag)")
          .font(.note).foregroundStyle(.secondary).textSelection(.enabled)
      }
    }
  }

  /// One tick for each sort of thing the app keeps.
  @ViewBuilder private func part(_ group: String, _ note: String, _ all: [Finding]) -> some View {
    let rows = all.filter { $0.group == group }
    if !rows.isEmpty {
      let able = rows.filter(\.canSelect).map(\.id)
      let on = !able.isEmpty && able.allSatisfy(ticked.contains)
      let why = able.isEmpty ? rows[0].blocked : note
      HStack(spacing: 10) {
        Toggle(
          group,
          isOn: Binding(
            get: { on }, set: { if $0 { ticked.formUnion(able) } else { ticked.subtract(able) } })
        ).labelsHidden().toggleStyle(.checkbox).disabled(able.isEmpty)
        VStack(alignment: .leading, spacing: 1) {
          Text(group == "Stays" ? "Private data" : group).fontWeight(.medium)
          Text(why).font(.note).fixedSize(horizontal: false, vertical: true)
            .foregroundStyle(
              group == Self.saves && !able.isEmpty
                ? AnyShapeStyle(Color.look) : AnyShapeStyle(.secondary))
        }
        Spacer(minLength: 4)
        if total(rows) > 0 {
          Text(size(total(rows))).fontWeight(.semibold).monospacedDigit().fixedSize()
        }
      }
      .padding(.vertical, 9)
      .contextMenu {
        ForEach(rows) { row in
          Button("Show \((row.path as NSString).lastPathComponent)") { reveal(row.path) }
        }
      }
      .help(rows.map { short($0.path) }.joined(separator: "\n"))
      Divider()
    }
  }
}
