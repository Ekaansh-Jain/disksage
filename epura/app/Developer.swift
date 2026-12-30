import SwiftUI

// MARK: - AI models

struct ModelsScreen: View {
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []
  @State private var sharing: [Finding] = []

  private static let stores: [(String, String, String)] = [
    ("LM Studio", "LM Studio", "Several here share files: remove those in LM Studio"),
    ("Hugging Face", "Hugging Face", "These share files: remove them all in Clean Up"),
    ("Ollama", "Ollama", "Remove these in Ollama, or run ollama rm"),
    ("Other apps", "Kept by other apps", "Remove these inside each app"),
    ("Your folders", "In your folders", "Open a folder to decide"),
  ]

  var body: some View {
    let shelves = Self.stores.compactMap { group, title, note -> (String, String, [Finding])? in
      let rows = list.rows.filter {
        $0.mode == "library" && $0.group == group && $0.tag != "store" && list.matches($0)
      }
      .sorted { $0.size > $1.size }
      return rows.isEmpty ? nil : (title, rows.contains(where: \.canSelect) ? "" : note, rows)
    }
    let copies = list.rows.filter { $0.mode == "dedupe" }
    let models = shelves.flatMap(\.2)
    // A copy shows on its own block. One without a block, or that can't be
    // shared, gets a line that says so.
    let apart = copies.filter { copy in
      list.matches(copy) && (!copy.canSelect || !models.contains { Self.holds($0, copy.path) })
    }
    let able = copies.filter(\.canSelect)
    Filled(
      list: list, scanning: "Looking for AI models",
      empty: Nothing(
        symbol: "cube", title: "No AI models found",
        note: "Models from Ollama, LM Studio, Hugging Face, other apps and your folders show here."),
      isEmpty: shelves.isEmpty && apart.isEmpty
    ) {
      WithPane(shows: list.focused != nil) {
        Page(spacing: 14) {
          if list.query.isEmpty { headline(able) }
          ForEach(apart) { row in
            Banner(
              title: "\(row.name) is stored twice",
              note: row.canSelect ? sentence(row.detail) : row.blocked, amount: size(row.size),
              button: row.canSelect ? "Share One Copy" : "", color: Color.safe
            ) {
              sharing = [row]
            } icon: {
              Image(systemName: "square.on.square").font(.title2).foregroundStyle(Color.safe)
            }
          }
          ForEach(shelves, id: \.0) { title, note, rows in shelf(title, note, rows) }
        }
      } side: {
        if let row = list.focused {
          Details(
            row: row, list: list,
            style: RowStyle(title: { $0.name }, icon: { Icons.app($0.group) ?? $0.path }))
        }
      }
    }
    .overlay(alignment: .bottom) {
      ActionBar(
        list: list, items: list.selected.filter { $0.mode == "library" }, noun: "model",
        verb: "Move to Trash"
      ) { confirming = $0 }
    }
    .asks($confirming) { items in
      Confirm(
        items: items,
        title: items[0].tag == "store"
          ? "Move \(items[0].name.prefix(1).lowercased() + items[0].name.dropFirst()) to the Trash?"
          : "Move \(plural(items.count, "model")) to the Trash?",
        button: "Move to Trash",
        note: "Quit apps that are using them first. You can put them back from History.",
        name: { $0.name }, icon: { Icons.app($0.group) ?? $0.path }
      ) { items, _ in list.apply(items) }
    }
    .asks($sharing) { items in
      Confirm(
        items: items,
        title: items.count == 1 ? "Store this model once?" : "Store these models once?",
        button: "Share One Copy",
        note: "Each app keeps a working file in the same place. macOS stores the data once."
      ) { items, _ in list.apply(items) }
    }
  }

  /// Whether this model's file, or folder, holds that file.
  private static func holds(_ model: Finding, _ path: String) -> Bool {
    path == model.path || path.hasPrefix(model.path + "/")
  }

  private func headline(_ able: [Finding]) -> some View {
    let groups = Dictionary(
      grouping: list.rows.filter { $0.mode == "library" }, by: \.group
    ).values
    // One that goes whole already holds the others.
    let all = groups.reduce(Int64(0)) { sum, rows in
      sum + (rows.first { $0.tag == "store" }?.size ?? rows.reduce(0) { $0 + $1.size })
    }
    let kept = Dictionary(grouping: able, by: \.original)
    let back = size(able.reduce(0) { $0 + $1.size })
    let note: String
    if able.isEmpty {
      note = "Each one is stored once."
    } else if kept.count == 1 {
      let times = able.count == 1 ? "twice" : "\(able.count + 1) times"
      note = "One of them is stored \(times). Sharing one copy frees \(back)."
    } else {
      note =
        "\(kept.count) of them are stored more than once. Sharing one copy of each frees \(back)."
    }
    return Headline("\(size(all)) of AI models", note: note) {
      if !able.isEmpty {
        Button("Share One Copy") { sharing = able }.buttonStyle(Prominent())
          .disabled(list.isMoving(able))
      }
    }.padding(.bottom, 6)
  }

  private func shelf(_ title: String, _ note: String, _ rows: [Finding]) -> some View {
    VStack(alignment: .leading, spacing: 12) {
      HStack(spacing: 10) {
        RowIcon(path: Icons.app(rows[0].group) ?? (rows[0].group == "Ollama" ? "" : rows[0].path))
        let store = list.rows.first {
          $0.tag == "store" && $0.group == rows[0].group && $0.canSelect
        }
        Title(title, note: store == nil ? note : "These share files, so they go together") {
          if let store {
            Button("Remove All") { confirming = [store] }.buttonStyle(Raised())
              .disabled(list.isMoving([store]))
          }
          Text(size(store?.size ?? rows.reduce(0) { $0 + $1.size })).font(.heading)
            .monospacedDigit()
        }
      }
      Shelf {
        ForEach(rows) { row in
          let copies = list.rows.filter { $0.mode == "dedupe" }
          let extra = copies.filter { $0.canSelect && Self.holds(row, $0.path) }
          let stays = copies.contains { $0.canSelect && Self.holds(row, $0.original) }
          ModelTile(
            row: row, list: list,
            copy: !extra.isEmpty ? "An extra copy" : stays ? "The copy that stays" : "",
            share: extra.isEmpty ? nil : { sharing = extra })
        }
      }
    }.padding(16).card()
  }
}

private struct ModelTile: View {
  let row: Finding
  @ObservedObject var list: ListModel
  var copy = ""  // which copy this is of one stored more than once
  var share: (() -> Void)?
  @State private var preview: URL?

  /// The same model in another place has the same colors, so you see it's one.
  private static let same = LinearGradient(
    colors: [
      Color(light: 0x5A55EE, dark: 0x4643A8), Color(light: 0x9A52EA, dark: 0x6D3F9A),
      Color(light: 0xD65A9C, dark: 0x8A4566),
    ], startPoint: .leading, endPoint: .trailing)

  /// What the file's name adds to the model's: "Q4_K_M" after the same words again.
  static func extra(_ name: String, _ file: String) -> String {
    let marks: Set<Character> = ["-", "_", ".", " "]
    var words = name.lowercased().filter { !marks.contains($0) }
    if words.hasSuffix("gguf") { words.removeLast(4) }
    var rest = Substring(file)
    for letter in words {
      rest = rest.drop { marks.contains($0) }
      guard rest.first?.lowercased() == String(letter) else { return file }
      rest = rest.dropFirst()
    }
    let left = (String(rest) as NSString).deletingPathExtension.drop { marks.contains($0) }
    return ["", "gguf", "safetensors"].contains(left.lowercased()) ? "" : String(left)
  }

  var body: some View {
    let on = list.chosen.contains(row.id)
    VStack(alignment: .leading, spacing: 0) {
      HStack(alignment: .top, spacing: 8) {
        if row.canSelect {
          Check(ids: [row.id], list: list, label: row.name)
            .overlay(
              RoundedRectangle(cornerRadius: 4, style: .continuous)
                .strokeBorder(.white.opacity(copy.isEmpty ? 0 : 0.7)).allowsHitTesting(false))
        }
        Text(row.name).fontWeight(.medium).lineLimit(2).truncationMode(.middle)
      }
      Spacer(minLength: 8)
      HStack {
        Text(copy.isEmpty ? row.date.map { ago($0) } ?? Self.extra(row.name, row.detail) : copy)
          .foregroundStyle(
            copy.isEmpty ? AnyShapeStyle(.secondary) : AnyShapeStyle(.white.opacity(0.8))
          )
          .lineLimit(1)
        Spacer(minLength: 6)
        Text(size(row.size)).fontWeight(.semibold).monospacedDigit().fixedSize()
      }.font(.note)
    }
    .padding(13).frame(maxWidth: .infinity, minHeight: 84, alignment: .leading)
    .foregroundStyle(copy.isEmpty ? .primary : Color.white)
    .background(
      !copy.isEmpty
        ? AnyShapeStyle(Self.same)
        : AnyShapeStyle(on ? Color.accentColor.opacity(0.26) : Color.raised),
      in: RoundedRectangle(cornerRadius: 12, style: .continuous)
    )
    .overlay(
      RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(
        on
          ? (copy.isEmpty ? Color.accentColor : .white)
          : list.focus == row.id ? Color.primary.opacity(0.4) : .clear,
        lineWidth: 1.5)
    )
    .hovers(radius: 12, inset: 0)
    .onTapGesture { list.focus = list.focus == row.id ? nil : row.id }
    .contextMenu {
      if let share { Button("Share One Copy…", action: share) }
      RowMenu(row: row, list: list, preview: $preview)
    }
    .quickLookPreview($preview).help(row.name)
    .accessibilityElement(children: .contain)
  }
}

/// Blocks of one size, the same on every shelf: a wider one would look bigger
/// on disk. A row is as tall as its tallest block.
struct Shelf: Layout {
  var least: CGFloat = 232
  var gap: CGFloat = 8

  private func fit(_ width: CGFloat) -> (count: Int, each: CGFloat) {
    let width = min(width, 10_000)  // a layout may ask what it would do with endless room
    let count = max(1, Int((width + gap) / (least + gap)))
    return (count, (width - gap * CGFloat(count - 1)) / CGFloat(count))
  }

  private func rows(_ width: CGFloat, _ subviews: Subviews) -> [(Range<Int>, CGFloat)] {
    let (fit, each) = fit(width)
    return stride(from: 0, to: subviews.count, by: fit).map { start in
      let line = start..<min(start + fit, subviews.count)
      let tall = line.map { subviews[$0].sizeThatFits(.init(width: each, height: nil)).height }
        .max()
      return (line, tall ?? 0)
    }
  }

  func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
    let width = min(max(least, proposal.width ?? 600), 10_000)
    let lines = rows(width, subviews)
    let tall = lines.reduce(0) { $0 + $1.1 }
    return CGSize(width: width, height: tall + CGFloat(max(0, lines.count - 1)) * gap)
  }

  func placeSubviews(
    in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
  ) {
    let each = fit(bounds.width).each
    var y = bounds.minY
    for (line, tall) in rows(bounds.width, subviews) {
      var x = bounds.minX
      for index in line {
        subviews[index].place(at: CGPoint(x: x, y: y), proposal: .init(width: each, height: tall))
        x += each + gap
      }
      y += tall + gap
    }
  }
}

// MARK: - Venvs and packages

struct EnvironmentsScreen: View {
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []
  @State private var kind = "python"

  private static let kinds = [
    ("python", "Python", "Python environments"), ("node", "Node", "Node packages"),
    ("build", "Build output", "Build output"),
  ]

  private var style: RowStyle {
    RowStyle(
      title: { row in
        let name = (row.parent as NSString).lastPathComponent
        let folder = (row.path as NSString).deletingLastPathComponent
        return row.parent == row.path
          ? (folder == NSHomeDirectory() ? "Home folder" : short(folder)) : name
      },
      note: { ($0.path as NSString).lastPathComponent },
      amount: { size($0.size) },  // a missing one would move the rest of its row
      icon: { ($0.path as NSString).deletingLastPathComponent })
  }

  var body: some View {
    let all = list.rows.filter { $0.group == "Build files" }
    let rows = all.filter { $0.tag == kind && list.matches($0) }.sorted { $0.size > $1.size }
    let able = rows.filter(\.canSelect)
    let left = rows.filter { !$0.canSelect }
    let title = Self.kinds.first { $0.0 == kind }?.2 ?? ""
    Filled(
      list: list, scanning: "Looking through your projects",
      empty: Nothing(
        symbol: "shippingbox", title: "No venvs or packages",
        note: "Virtual environments, node_modules and build folders in your projects show here."),
      isEmpty: all.isEmpty
    ) {
      WithPane(shows: list.focused?.group == "Build files") {
        Page {
          let can = all.filter(\.canSelect).reduce(Int64(0)) { $0 + $1.size }
          Headline(
            can > 0 ? "\(size(can)) of venvs and packages" : "Venvs and packages",
            note: "From projects you’re done with. Your next install or build makes them again.")
          HStack(spacing: 10) {
            ForEach(Self.kinds, id: \.0) { id, name, _ in
              tile(id, name, all.filter { $0.tag == id })
            }
          }
          if !able.isEmpty {
            group("\(title) you can remove", "", able)
          }
          if !left.isEmpty {
            group(
              "Left alone",
              left.contains { $0.blocked == "Synced across devices" }
                ? "Deleting synced folders would delete them on your other devices too" : "", left)
          }
          if rows.isEmpty {
            Text(list.query.isEmpty ? "None in your projects." : "Nothing called “\(list.query)”.")
              .foregroundStyle(.secondary).frame(maxWidth: .infinity).padding(.top, 30)
          }
        }
      } side: {
        if let row = list.focused {
          Details(row: row, list: list, style: style, used: "Project changed")
        }
      }
    }
    .overlay(alignment: .bottom) {
      ActionBar(
        list: list, items: list.selected.filter { $0.group == "Build files" }, noun: "folder",
        verb: "Move to Trash"
      ) { confirming = $0 }
    }
    .modifier(ProjectSheet(list: list, items: $confirming))
  }

  private func tile(_ id: String, _ name: String, _ rows: [Finding]) -> some View {
    let total = rows.reduce(Int64(0)) { $0 + $1.size }
    let can = rows.filter(\.canSelect).reduce(Int64(0)) { $0 + $1.size }
    let chosen = kind == id
    return Button {
      withAnimation(.settle) { kind = id }
      list.focus = nil
    } label: {
      VStack(alignment: .leading, spacing: 10) {
        HStack {
          Text(name).fontWeight(.semibold)
          Spacer()
          Text(size(total)).font(.title3.weight(.bold)).monospacedDigit()
        }
        Meter(value: Double(can), of: Double(max(total, 1)), color: .look, height: 7)
        Text(can > 0 ? "\(size(can)) can go" : total > 0 ? "None can go" : "None found")
          .font(.note).foregroundStyle(.secondary)
      }
      .padding(14)
      .background(
        chosen ? Color.accentColor.opacity(0.24) : .card,
        in: RoundedRectangle(cornerRadius: 12, style: .continuous)
      )
      .overlay(
        RoundedRectangle(cornerRadius: 12, style: .continuous)
          .strokeBorder(chosen ? Color.accentColor : .edge, lineWidth: chosen ? 1.5 : 1)
      ).contentShape(Rectangle())
    }.buttonStyle(Lit(radius: 12)).accessibilityAddTraits(chosen ? .isSelected : [])
  }

  private func group(_ title: String, _ note: String, _ rows: [Finding]) -> some View {
    VStack(alignment: .leading, spacing: 10) {
      Title(title, note: note)
      Rows(rows) { row in
        Row(row: row, list: list, style: style) {
          if row.detail.hasPrefix("nothing here lists") {
            Label("No requirements file", systemImage: "exclamationmark.triangle").font(.note)
              .foregroundStyle(Color.look).lineLimit(1).fixedSize()
          }
          if !row.blocked.isEmpty {
            Label(
              row.blocked == "Synced across devices" ? "In iCloud" : row.blocked,
              systemImage: row.blocked == "Synced across devices" ? "cloud" : "lock"
            ).font(.note).foregroundStyle(.secondary).lineLimit(1)
          }
          if let date = row.date {
            Text(ago(date)).foregroundStyle(.secondary).frame(width: 110, alignment: .trailing)
              .lineLimit(1)
          }
        }
      }
    }
  }
}

/// The same last look for a project's build files, from either screen.
struct ProjectSheet: ViewModifier {
  let list: ListModel
  @Binding var items: [Finding]
  func body(content: Content) -> some View {
    content.asks($items) { items in
      let archive = items.first?.group == "Archive"
      Confirm(
        items: items,
        title: archive
          ? "Archive \(plural(items.count, "project"))?"
          : "Move \(plural(items.count, "folder")) to the Trash?",
        button: archive ? "Archive" : "Move to Trash",
        note: archive
          ? "Epura checks that Git has the latest work, then moves the folder to the Trash. Restore it from History."
          : items.contains { $0.detail.hasPrefix("nothing here lists") }
            ? "One of these has no requirements file, so you couldn’t reinstall exactly what’s in it."
            : "Your next install or build makes them again."
      ) { items, _ in list.apply(items) }
    }
  }
}

// MARK: - Projects

struct ProjectsScreen: View {
  @ObservedObject var list: ListModel
  @AppStorage(Defaults.hidden) private var hidden = false
  @AppStorage(Defaults.apps) private var apps = false
  @AppStorage(Defaults.drives) private var drives = false
  @State private var confirming: [Finding] = []

  private func parts(_ row: Finding, _ group: String) -> [Finding] {
    list.rows.filter { $0.parent == row.path && $0.group == group }
  }

  private static func fine(_ git: String) -> Bool {
    // What would be lost with the folder. In iCloud isn't lost, and neither is pushed.
    let risks = ["uncommitted", "not in git", "not a git", "not pushed", "unpushed", "no remote"]
    return !risks.contains { git.lowercased().contains($0) }
  }

  private var style: RowStyle {
    RowStyle(
      title: { $0.name }, note: { sentence($0.detail) }, warns: { !Self.fine($0.detail) },
      amount: { size($0.size) })
  }

  var body: some View {
    let all = list.rows.filter { $0.group == "Project" && list.matches($0) }
      .sorted { $0.size > $1.size }
    let month = Date().addingTimeInterval(-30 * 86400)
    let mine = all.filter(\.blocked.isEmpty)
    let recent = mine.filter { ($0.date ?? .distantPast) > month }
    let idle = mine.filter { ($0.date ?? .distantPast) <= month }
    let archives = list.rows.filter { $0.group == "Archive" && $0.canSelect }
    let closed = list.rows.filter { $0.group == "Closed" }.map(\.name)
    Filled(
      list: list, scanning: "Measuring your projects",
      empty: Nothing(
        symbol: "folder", title: "No projects found",
        note: "Epura looked in every folder in your home folder."),
      isEmpty: all.isEmpty && closed.isEmpty
    ) {
      WithPane(shows: current != nil) {
        Page {
          if !mine.isEmpty && list.query.isEmpty {
            Headline(
              "\(size(mine.reduce(0) { $0 + $1.size })) in \(plural(mine.count, "project"))",
              note: "Pick one to see its Git status and remove only its build files.")
          }
          if !closed.isEmpty {
            Banner(
              title: "Epura can’t look in \(closed.formatted(.list(type: .and)))",
              note: "Projects there are missing from this list.", button: "Open Settings",
              color: .look.opacity(0.6)
            ) {
              openPrivacy("FilesAndFolders")
            } icon: {
              Image(systemName: "lock").font(.title2).foregroundStyle(Color.look)
            }
          }
          group("Worked on this month", "", recent)
          group("Not touched in a month", "", idle) {
            if !archives.isEmpty {
              Button("Archive \(plural(archives.count, "Project"))") { confirming = archives }
                .buttonStyle(Raised())
            }
          }
          group("In other places", "Only shown", all.filter { !$0.blocked.isEmpty })
        }
      } side: {
        if let row = current { pane(row) }
      }
    }
    .overlay(alignment: .bottom) { ActionBar(list: list, items: [], verb: "") { _ in } }
    .modifier(ProjectSheet(list: list, items: $confirming))
    .onChange(of: [hidden, apps, drives]) { _ in list.load() }
  }

  private var current: Finding? { list.focused.flatMap { $0.group == "Project" ? $0 : nil } }

  @ViewBuilder private func group(
    _ title: String, _ note: String, _ rows: [Finding],
    @ViewBuilder trailing: () -> some View = { EmptyView() }
  ) -> some View {
    if !rows.isEmpty {
      VStack(alignment: .leading, spacing: 10) {
        Title(title, note: note, trailing: trailing)
        Rows(rows) { row in
          Row(row: row, list: list, style: style, ticks: false) {
            if row.tag == "icloud" {
              Image(systemName: "cloud").foregroundStyle(.secondary).help("In iCloud")
            }
            if !row.blocked.isEmpty {
              Image(systemName: "lock").foregroundStyle(.secondary).help(row.blocked)
            }
            if let date = row.date {
              Text(ago(date)).foregroundStyle(.secondary).lineLimit(1)
                .frame(width: 110, alignment: .trailing)
            }
          }
        }
      }
    }
  }

  private func pane(_ row: Finding) -> some View {
    let builds = parts(row, "Build files").sorted { $0.size > $1.size }
    let able = builds.filter(\.canSelect)
    let archive = parts(row, "Archive").filter(\.canSelect)
    let other = parts(row, "App data")
    let made = Dictionary(grouping: builds) { ($0.path as NSString).lastPathComponent }
      .map { ($0.key, $0.value.reduce(Int64(0)) { $0 + $1.size }) }.sorted { $0.1 > $1.1 }
    let colors = [Kind.documents.color, .grew, Kind.appData.color, Kind.media.color]
    let slices =
      [Part(name: "Your files", bytes: max(0, row.size - row.part), color: Kind.apps.color)]
      + made.prefix(4).enumerated().map {
        Part(name: $1.0, bytes: $1.1, color: colors[$0])
      }
      + (made.count > 4
        ? [
          Part(
            name: "Other build files", bytes: made.dropFirst(4).reduce(0) { $0 + $1.1 },
            color: .kept)
        ] : [])
    let can = able.reduce(Int64(0)) { $0 + $1.size }
    return Pane(close: { list.focus = nil }) {
      VStack(spacing: 4) {
        FileIcon(path: row.path, side: 64)
        Text(row.name).font(.title3.weight(.semibold)).multilineTextAlignment(.center)
        Text(
          short((row.path as NSString).deletingLastPathComponent)
            + (row.date.map { ", changed " + ago($0) } ?? "")
        ).font(.note).foregroundStyle(.secondary).multilineTextAlignment(.center)
      }.frame(maxWidth: .infinity)
      VStack(alignment: .leading, spacing: 10) {
        HStack {
          Text(size(row.size)).fontWeight(.semibold)
          Spacer()
          if can > 0 { Text("\(size(can)) can go").foregroundStyle(Color.look) }
        }.monospacedDigit()
        SplitBar(parts: slices)
      }
      VStack(alignment: .leading, spacing: 10) {
        Label(
          sentence(row.detail),
          systemImage: Self.fine(row.detail) ? "checkmark" : "exclamationmark.triangle"
        ).foregroundStyle(
          Self.fine(row.detail) ? AnyShapeStyle(.primary) : AnyShapeStyle(Color.look)
        )
        .fixedSize(horizontal: false, vertical: true)
        ForEach(other) { data in
          HStack(alignment: .firstTextBaseline) {
            Label("Also in \(data.name)", systemImage: "folder").lineLimit(2)
            Spacer()
            Text(size(data.size)).foregroundStyle(.secondary).monospacedDigit()
          }.hovers(radius: 7, inset: 6).onTapGesture { reveal(data.path) }.help("Show in Finder")
        }
        if !row.blocked.isEmpty {
          Label(row.blocked, systemImage: "lock").foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
        }
      }
      VStack(spacing: 8) {
        if !able.isEmpty {
          WideButton("Remove Build Files", prominent: true) { confirming = able }
        }
        if !archive.isEmpty { WideButton("Archive Project") { confirming = archive } }
        WideButton("Show in Finder") { reveal(row.path) }
      }.disabled(list.isMoving(able + archive))
    }
  }
}

// MARK: - Docker and tools

struct ToolsScreen: View {
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []
  @State private var tab = Tab.all

  enum Tab: String, CaseIterable {
    case all = "All"
    case docker = "Docker"
    case xcode = "Xcode"
  }

  static let names = [
    "brew": "Homebrew", "uv": "uv", "conda": "Conda", "pnpm": "pnpm", "go": "Go", "bun": "Bun",
    "pod": "CocoaPods", "hf": "Hugging Face", "xcrun": "Xcode simulators", "docker": "Docker",
  ]
  private static let sorts: [(String, String, String, Color)] = [
    ("Image", "Images", "Not in use", Kind.apps.color),
    ("Build", "Build cache", "From old builds", Kind.appData.color),
    ("Container", "Containers", "Stopped", Kind.media.color),
    ("Volume", "Volumes", "May hold your data", Kind.documents.color),
  ]

  private func title(_ row: Finding) -> String {
    row.mode == "tools" ? Self.names[row.group] ?? row.group : Icons.title(row)
  }

  private static func sort(_ row: Finding) -> Int {
    let word = row.group.lowercased()
    return sorts.firstIndex { word.hasPrefix($0.0.lowercased()) } ?? 0
  }

  var body: some View {
    let rows = list.rows.filter(list.matches)
    let docker = rows.filter { $0.mode == "docker" }.sorted { $0.size > $1.size }
    let xcode = rows.filter { $0.mode == "xcode" }.sorted { $0.size > $1.size }
    let tools = rows.filter { $0.mode == "tools" }
    Filled(
      list: list, scanning: "Checking your developer tools",
      empty: Nothing(symbol: "terminal", title: "Nothing to clean up"), isEmpty: false
    ) {
      WithPane(shows: list.focused != nil && tab != .all) {
        Page {
          let can = (docker + xcode).filter(\.canSelect).reduce(Int64(0)) { $0 + $1.size }
          Headline(
            can > 0 ? "\(size(can)) in Docker and Xcode" : "Docker and tools",
            note: "Old images, simulators and versions. You pick what goes.")
          if tab != .xcode { dockerCard(docker) }
          if tab == .docker { items(docker) }
          if tab == .all && !tools.isEmpty { cards(tools) }
          if tab != .docker { xcodeCard(xcode) }
          if tab == .xcode { items(xcode) }
        }
      } side: {
        if let row = list.focused { Details(row: row, list: list, style: style) }
      }
    }
    .overlay(alignment: .bottom) {
      let mode = tab == .docker ? "docker" : "xcode"
      ActionBar(
        list: list, items: tab == .all ? [] : list.selected.filter { $0.mode == mode },
        verb: tab == .docker ? "Remove" : "Clean Up"
      ) { confirming = $0 }
    }
    .toolbar {
      ToolbarItem {
        Picker("Show", selection: $tab) {
          ForEach(Tab.allCases, id: \.self) { Text($0.rawValue).tag($0) }
        }.pickerStyle(.segmented)
      }
    }
    .onChange(of: tab) { _ in list.focus = nil }
    .asks($confirming) { items in
      let tool = items.first.flatMap { $0.mode == "tools" ? $0 : nil }
      Confirm(
        items: items,
        title: tool.map { "Clean up \(title($0))?" }
          ?? "Remove \(size(items.reduce(Int64(0)) { $0 + $1.size }))?",
        button: tool == nil ? "Remove" : "Run",
        note: tool.map { "Runs \($0.name). You can’t undo it." }
          ?? (items.contains(where: \.permanent)
            ? "You can’t put these back." : "They go to the Trash, so you can put them back."),
        name: title, icon: { $0.path }
      ) { items, _ in list.apply(items) }
    }
  }

  private var style: RowStyle {
    RowStyle(
      title: title, note: { sentence($0.detail.components(separatedBy: "\n")[0]) },
      warns: { $0.mode == "docker" && Self.sort($0) == 3 },
      icon: { $0.path.isEmpty ? "/Applications/Docker.app" : $0.path })
  }

  private func dockerCard(_ rows: [Finding]) -> some View {
    // Empty words mean it answered. None at all: it couldn't be asked.
    let off = list.summaries["docker"] != ""
    let here = FileManager.default.fileExists(atPath: "/Applications/Docker.app")
    let sorts = Self.sorts.enumerated().map { index, sort in
      (sort, rows.filter { Self.sort($0) == index })
    }.filter { !$0.1.isEmpty }
    return VStack(alignment: .leading, spacing: 14) {
      HStack(spacing: 10) {
        Text("Docker").font(.title3.weight(.semibold))
        Spacer()
        if off {
          if here {
            Button("Open Docker") {
              NSWorkspace.shared.open(URL(fileURLWithPath: "/Applications/Docker.app"))
            }.buttonStyle(Raised())
          }
        } else {
          Circle().fill(Color.safe).frame(width: 7, height: 7)
          Text("Running").foregroundStyle(Color.safe)
          Text(size(rows.reduce(0) { $0 + $1.size })).font(.title3.weight(.semibold))
            .monospacedDigit().padding(.leading, 8)
        }
      }
      if off {
        Text(
          here
            ? "Not running. Open it, then rescan to see its images and volumes."
            : "Not running, or not installed on this Mac."
        ).foregroundStyle(.secondary)
      } else if rows.isEmpty {
        Text("Nothing to remove.").foregroundStyle(.secondary)
      } else {
        GeometryReader { geo in
          let all = Double(max(1, rows.reduce(Int64(0)) { $0 + $1.size }))
          HStack(spacing: 2) {
            ForEach(sorts, id: \.0.0) { sort, rows in
              Rectangle().fill(sort.3).frame(
                width: max(
                  4,
                  (geo.size.width - 2 * Double(sorts.count))
                    * Double(rows.reduce(Int64(0)) { $0 + $1.size }) / all))
            }
          }
        }.frame(height: 20).clipShape(RoundedRectangle(cornerRadius: 6))
        HStack(alignment: .top, spacing: 24) {
          ForEach(sorts, id: \.0.0) { sort, rows in
            VStack(alignment: .leading, spacing: 4) {
              HStack(spacing: 7) {
                Swatch(color: sort.3)
                Text(sort.1).fontWeight(.medium)
                Spacer(minLength: 4)
                Text(size(rows.reduce(0) { $0 + $1.size })).monospacedDigit()
              }
              Text(sort.2).font(.note)
                .foregroundStyle(
                  sort.0 == "Volume" ? AnyShapeStyle(Color.look) : AnyShapeStyle(.secondary))
            }.frame(maxWidth: 230, alignment: .leading)
          }
        }
        if tab == .all { Button("Choose") { tab = .docker }.buttonStyle(Raised()) }
      }
    }.padding(18).frame(maxWidth: .infinity, alignment: .leading).card()
  }

  private func cards(_ tools: [Finding]) -> some View {
    VStack(alignment: .leading, spacing: 10) {
      Title("Let each tool clean up after itself")
      LazyVGrid(columns: [GridItem(.adaptive(minimum: 250), spacing: 10)], spacing: 10) {
        ForEach(tools) { row in
          VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 4) {
              HStack {
                Text(title(row)).fontWeight(.semibold)
                Spacer(minLength: 6)
                Button("Run") { confirming = [row] }.buttonStyle(Raised())
                  .disabled(list.isMoving([row]))
              }
              Text(sentence(row.detail, after: title(row))).font(.note)
                .foregroundStyle(.secondary).lineLimit(2, reservesSpace: true)
            }
            Text(row.name).font(.system(.callout, design: .monospaced)).foregroundStyle(.secondary)
              .lineLimit(1).truncationMode(.tail).textSelection(.enabled)
              .padding(.horizontal, 9).padding(.vertical, 5)
              .frame(maxWidth: .infinity, alignment: .leading)
              .background(Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 6))
          }.padding(13).card().hovers(radius: 14, inset: 0).help(row.detail)
        }
      }
    }
  }

  private func xcodeCard(_ rows: [Finding]) -> some View {
    Button {
      if !rows.isEmpty { tab = .xcode }
    } label: {
      HStack {
        VStack(alignment: .leading, spacing: 2) {
          Text("Xcode").font(.title3.weight(.semibold))
          Text(
            rows.isEmpty
              ? "No old builds or simulators to remove"
              : "Old builds, simulators and device support"
          ).foregroundStyle(.secondary)
        }
        Spacer()
        if !rows.isEmpty {
          Text(size(rows.reduce(0) { $0 + $1.size })).font(.title3.weight(.semibold))
            .monospacedDigit()
          if tab == .all {
            Image(systemName: "chevron.right").font(.caption.weight(.bold))
              .foregroundStyle(.secondary)
          }
        }
      }.padding(18).card().contentShape(Rectangle())
    }.buttonStyle(Lit()).disabled(rows.isEmpty)
  }

  @ViewBuilder private func items(_ rows: [Finding]) -> some View {
    if !rows.isEmpty {
      Rows(rows) { row in
        Row(row: row, list: list, style: style)
      }
    }
  }
}
