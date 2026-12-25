import SwiftUI

// MARK: - Overview

struct OverviewScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var map: MapModel
  @ObservedObject var cleanup: ListModel
  @ObservedObject var history: ListModel
  @State private var hover: Kind?
  @Environment(\.room) private var room

  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 36) {
        drive.padding(24).card()
        if room.wide {
          HStack(alignment: .top, spacing: 32) {
            tasks
            VStack(spacing: 32) {
              if points.count > 1 { trend }
              changes
            }.frame(width: 440)
          }
        } else {
          tasks
          HStack(alignment: .top, spacing: 24) {
            if points.count > 1 { trend }
            changes
          }
        }
      }
      .padding(.horizontal, room.wide ? room.gutter : Room.edge).padding(.vertical, 28)
      .frame(maxWidth: room.wide ? .infinity : 960).frame(maxWidth: .infinity)
    }
  }

  private var drive: some View {
    VStack(alignment: .leading, spacing: 22) {
      HStack(spacing: 16) {
        Image(nsImage: NSWorkspace.shared.icon(forFile: "/")).resizable().frame(
          width: 60, height: 60)
        VStack(alignment: .leading, spacing: 2) {
          Text(FileManager.default.displayName(atPath: "/")).font(.title2.weight(.semibold))
          HStack(spacing: 4) {
            Rolling(text: size(app.disk.free), value: Double(app.disk.free))
              .foregroundStyle(.primary)
            Text("available of \(size(app.disk.total))")
          }.foregroundStyle(.secondary)
        }
        Spacer()
        if map.scanning {
          HStack(spacing: 8) {
            Rolling(text: "\(map.files.formatted()) files", value: Double(map.files))
              .font(.callout).foregroundStyle(.secondary)
            SwiftUI.ProgressView(value: map.fraction).frame(width: 90)
          }.transition(.opacity)
        }
      }
      if map.sizes.isEmpty {
        RoundedRectangle(cornerRadius: 7).fill(.quaternary.opacity(0.6)).frame(height: 26)
      } else {
        StorageBar(sizes: map.sizes, disk: app.disk, hover: $hover) { kind in
          app.place = .map
          if let node = map.map?.kinds[kind] { map.enter(node) }
        }
      }
    }
  }

  /// Every way to make room, biggest bar first in each screen's own words.
  private var tasks: some View {
    func able(_ list: ListModel, _ mode: String? = nil) -> Int64 {
      list.rows.filter { $0.canSelect && (mode == nil || $0.mode == mode) }
        .reduce(0) { $0 + $1.size }
    }
    let safe = cleanup.rows.filter { $0.safe && $0.canSelect }.reduce(Int64(0)) { $0 + $1.size }
    // Only what can go: not models that belong to another app or a project, and
    // not build files in iCloud.
    let models = app.models.rows.filter {
      $0.mode == "library" && $0.group != "Other apps" && $0.group != "Your folders"
    }.reduce(Int64(0)) { $0 + $1.size }
    let extra = app.downloads.rows.filter { $0.safe && $0.canSelect }
      .reduce(Int64(0)) { $0 + $1.size }
    let builds = app.projects.rows.filter { $0.group == "Build files" && $0.canSelect }
      .reduce(Int64(0)) { $0 + $1.size }
    let ways: [Way] = [
      Way(
        place: .cleanup, title: "Clean up caches", note: "Safe: apps make these again",
        bytes: safe, color: .safe),
      Way(
        place: .compress, title: "Compress apps and tools", note: "Safe: nothing is deleted",
        bytes: able(app.compress), color: .safe),
      Way(
        place: .downloads, title: "Tidy Downloads", note: "Extra copies and used installers",
        bytes: extra, color: .safe),
      Way(
        place: .models, title: "Review AI models", note: "Ollama, LM Studio, Hugging Face",
        bytes: models, color: .look),
      Way(
        place: .environments, title: "Review venvs and packages",
        note: "Python, node_modules, build output", bytes: builds, color: .look),
    ]
    let peak = ways.map(\.bytes).max() ?? 1
    return Panel(title: "Make room") {
      HStack(spacing: 14) {
        Label {
          Text("Safe")
        } icon: {
          Swatch(color: .safe)
        }
        Label {
          Text("Look first")
        } icon: {
          Swatch(color: .look)
        }
      }.font(.callout).foregroundStyle(.secondary)
    } content: {
      ForEach(ways) { way in
        if way.id != ways.first?.id { Divider().padding(.leading, 20) }
        WayRow(way: way, peak: peak) { app.go(way.place) }
      }
    }
  }

  private var changes: some View {
    let rows = Array((app.growth?.rows ?? []).filter { $0.group == "Grew" }.prefix(5))
    let peak = Double(rows.map(\.size).max() ?? 1)
    let since = rows.first?.date
    return Panel(
      "Grew" + (since.map { " since " + $0.formatted(.dateTime.day().month(.wide)) } ?? " lately")
    ) {
      VStack(spacing: 14) {
        if rows.isEmpty {
          Text(
            app.growth == nil
              ? "Epura compares each scan with the last ones." : "No folder grew much."
          ).foregroundStyle(.secondary).multilineTextAlignment(.center)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        ForEach(rows) { row in
          VStack(spacing: 6) {
            HStack {
              Text((row.path as NSString).lastPathComponent).lineLimit(1).truncationMode(.middle)
              Spacer()
              Text("+" + size(row.size)).monospacedDigit().foregroundStyle(.secondary)
            }
            Meter(value: Double(row.size), of: peak, color: .grew)
          }
          .contentShape(Rectangle()).help(short(row.path) + "\n" + row.detail)
          .onTapGesture { reveal(row.path) }
        }
        if !rows.isEmpty { Spacer(minLength: 0) }
      }.padding(20).frame(height: Self.tall)
    }
  }

  private static let tall: CGFloat = 250

  private var points: [FreePoint] {
    (app.growth?.series ?? []).filter { $0.count == 2 }.map {
      FreePoint(date: Date(timeIntervalSince1970: $0[0]), free: $0[1])
    }
  }

  private var trend: some View {
    let marks = Dictionary(
      grouping: history.rows.filter {
        $0.mode == "history" && !["restored", "undone", "expanded"].contains($0.step)
      }, by: \.tag
    ).compactMap { run, rows -> Marker? in
      guard let date = rows.compactMap(\.date).min() else { return nil }
      let bytes = rows.reduce(Int64(0)) { $0 + $1.size }
      return bytes > 50_000_000 ? Marker(id: run, date: date, bytes: bytes) : nil
    }
    return Panel("Free space over time") {
      FreeSpaceChart(points: points, marks: marks).padding(20).frame(height: Self.tall)
    }
  }
}

struct Way: Identifiable {
  let place: Place
  let title: String
  let note: String
  let bytes: Int64
  let color: Color
  var id: Place { place }
}

/// One bar of a chart that is also the way there.
struct WayRow: View {
  let way: Way
  let peak: Int64
  let go: () -> Void
  @State private var over = false
  @Environment(\.room) private var room
  var body: some View {
    Button(action: go) {
      HStack(spacing: 18) {
        VStack(alignment: .leading, spacing: 4) {
          Text(way.title).font(.body.weight(.semibold))
          Text(way.note).font(.callout).foregroundStyle(.secondary)
        }.frame(width: 220, alignment: .leading).lineLimit(1)
        Meter(
          value: Double(way.bytes), of: Double(max(peak, 1)), color: way.color, height: 10)
        Text(way.bytes > 0 ? size(way.bytes) : "Open").font(.title3.weight(.semibold))
          .monospacedDigit().foregroundStyle(way.bytes > 0 ? .primary : .secondary)
          .frame(width: 84, alignment: .trailing)
        Image(systemName: "chevron.right").font(.caption.weight(.bold)).foregroundStyle(.secondary)
      }
      .padding(.horizontal, 20).padding(.vertical, room.wide ? 38 : 16)
      .background(over ? Color.primary.opacity(0.05) : .clear).contentShape(Rectangle())
    }.buttonStyle(.plain).onHover { over = $0 }
  }
}

// MARK: - Disk map

struct MapScreen: View {
  @ObservedObject var model: MapModel
  @Environment(\.room) private var room
  @EnvironmentObject var app: AppModel

  var body: some View {
    if let map = model.map {
      let focus = model.focus ?? map.top
      let (slices, items) = map.scanner.locked {
        (Rings.slices(focus), focus.kids.filter { $0.total > 0 }.sorted { $0.total > $1.total })
      }
      VStack(spacing: 0) {
        HStack(spacing: 0) {
          VStack(spacing: 14) {
            Sunburst(model: model, version: model.version, slices: slices, focus: focus)
            if model.scanning {
              HStack(spacing: 10) {
                SwiftUI.ProgressView(value: model.fraction).frame(width: 160)
                Rolling(text: "\(model.files.formatted()) files", value: Double(model.files))
                  .foregroundStyle(.secondary)
              }
            }
          }
          .padding(24).frame(minWidth: 340, maxWidth: .infinity, maxHeight: .infinity)
          Divider()
          contents(items, of: focus).frame(width: room.wide ? 420 : 300)
        }
        Divider()
        path(focus)
      }
      .onExitCommand { model.up() }
    }
  }

  private func contents(_ items: [Node], of focus: Node) -> some View {
    ScrollView {
      LazyVStack(spacing: 0) {
        let peak = Double(items.first?.total ?? 1)
        ForEach(items.prefix(200), id: \.self.identity) { node in
          let kind = Rings.kind(of: node)
          let lit = model.hover == node.identity
          Button {
            if node.isFile, let path = node.path { reveal(path) } else { model.enter(node) }
          } label: {
            HStack(spacing: 11) {
              if let path = node.path {
                FileIcon(path: path, side: 22)
              } else {
                RoundedRectangle(cornerRadius: 4).fill(kind.color).frame(width: 14, height: 14)
                  .frame(width: 22)
              }
              VStack(alignment: .leading, spacing: 6) {
                HStack {
                  Text(node.name).lineLimit(1).truncationMode(.middle)
                  Spacer(minLength: 6)
                  Text(size(node.total)).monospacedDigit().foregroundStyle(.secondary)
                }
                Meter(value: Double(node.total), of: peak, color: kind.color)
              }
              Image(systemName: "chevron.right").font(.caption2.weight(.bold))
                .foregroundStyle(.tertiary).opacity(node.kids.isEmpty ? 0 : 1)
            }
            .padding(.horizontal, 12).padding(.vertical, 9).contentShape(Rectangle())
            .background(.quaternary.opacity(lit ? 0.7 : 0), in: RoundedRectangle(cornerRadius: 7))
          }
          .buttonStyle(.plain).help(node.kind?.note ?? node.path.map(short) ?? node.name)
          .onHover { inside in
            guard !model.scanning else { return }
            model.hover = inside ? node.identity : lit ? nil : model.hover
          }
          .contextMenu {
            if let path = node.path {
              Button("Show in Finder") { reveal(path) }
              Button("Copy Path") { copy(path) }
            }
          }
        }
        if let kind = focus.kind, items.isEmpty {
          Text(kind.note).foregroundStyle(.secondary).padding()
        }
      }.padding(8)
    }
  }

  /// Where you are, like Finder's path bar.
  private func path(_ focus: Node) -> some View {
    var trail: [Node] = [focus]
    while let above = trail[0].parent {
      // "Applications › Applications" is the kind and the only folder in it.
      if above.parent != nil && above.kids.count == 1 && above.name == trail[0].name {
        trail[0] = above
      } else {
        trail.insert(above, at: 0)
      }
    }
    return ScrollView(.horizontal, showsIndicators: false) {
      HStack(spacing: 5) {
        ForEach(trail, id: \.self.identity) { node in
          if node.parent != nil {
            Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.tertiary)
          }
          Button(node.name) { model.enter(node) }.buttonStyle(.plain)
            .foregroundStyle(node === trail.last ? .primary : .secondary)
        }
      }.font(.callout).padding(.horizontal, 14)
    }.frame(height: 28)
  }
}

extension Node {
  var identity: ObjectIdentifier { ObjectIdentifier(self) }
}

// MARK: - Clean up

struct CleanUpScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []
  @State private var goal: Double?
  @State private var choosing = false
  @State private var asking = false
  @AppStorage(Defaults.ai) private var ai = false

  static let left = "Left alone"
  private static let unknown = "not in knowledge base"
  private static let order = [
    "Caches", "Project build files", "Duplicate files", "Old tool versions",
    "AI models", "Leftovers from removed apps", "App data", "Large files", "Other folders",
  ]
  private static let easy = "Safe to remove"
  private static let look = "Check first"
  private static let kept = "Not touched"
  /// What each group is, and how careful to be with it.
  private static let about: [String: (note: String, part: String)] = [
    "Caches": ("Apps make these again on their own", easy),
    "Project build files": ("Come back with your next install or build", easy),
    "Duplicate files": ("One copy always stays", easy),
    "Old tool versions": ("You can reinstall them any time", easy),
    "AI models": ("You’d have to download them again", look),
    "Leftovers from removed apps": ("May hold saves or settings", look),
    "App data": ("May hold things you made in the app", look),
    "Large files": ("Your own files", look),
    "Other folders": ("Epura doesn’t know what these are", look),
    left: ("In use, synced or protected by Epura", kept),
  ]

  private static func color(_ part: String) -> Color {
    part == easy ? .safe : part == look ? .look : .kept
  }

  static func headings(_ list: ListModel) -> [Heading] {
    // Build files Epura leaves alone are explained in Venvs & Packages.
    let rows = list.rows.filter {
      list.matches($0) && ($0.canSelect || $0.group != "Project build files")
    }
    let groups = Dictionary(grouping: rows) { $0.canSelect ? $0.group : left }
    return (order + [left]).compactMap { name in
      groups[name].map { rows in
        let about = about[name] ?? ("", look)
        return Heading(
          name, note: about.note, part: about.part, color: color(about.part),
          rows: rows.sorted { $0.size > $1.size })
      }
    }
    .sorted { rank($0.part) < rank($1.part) }
  }
  private static func rank(_ part: String) -> Int { part == easy ? 0 : part == look ? 1 : 2 }

  var body: some View {
    ListScreen(
      list: list, headings: Self.headings(list),
      style: RowStyle(
        note: {
          // Caches and build files need no explaining one by one.
          if $0.canSelect {
            return Self.about[$0.group]?.part == Self.easy
              ? "" : sentence($0.detail, after: $0.name)
          }
          return sentence($0.blocked == "Protected by epura" ? $0.detail : $0.blocked)
        },
        actions: { row in
          row.group == "AI models"
            ? [RowAction(id: "See Each Model") { app.go(.models) }] : []
        }),
      verb: "Clean Up…", scanning: "Looking for things to clean up",
      empty: Nothing(
        symbol: "checkmark.circle", title: "Nothing to clean up",
        note: "Caches and build files will show up here as your apps make them."),
      act: { confirming = $0 }
    ) {
      header
    }
    .sheet(isPresented: Binding(get: { !confirming.isEmpty }, set: { if !$0 { confirming = [] } }))
    {
      let lost = confirming.filter(\.permanent).count
      Confirm(
        items: confirming, title: "Clean up \(plural(confirming.count, "item"))?",
        button: lost == confirming.count ? "Delete" : "Clean Up",
        note: lost > 0
          ? "\(plural(lost, "item")) can’t be put back. The rest goes to the Trash."
          : "They go to the Trash. You can put them back from History until you empty it.",
        allowsDirect: true
      ) { items, direct in list.apply(items, direct: direct) }
    }
  }

  @ViewBuilder private var header: some View {
    let picked = list.selectedBytes
    let groups = Self.headings(list)
    // "Other folders" also holds ones Epura knows but has no better place for.
    let unknown = list.rows.filter { $0.canSelect && $0.detail == Self.unknown }.count
    let goals = !Ladder.items(list.rows).isEmpty
    Summary(
      amount: size(picked), title: "ready to clean up",
      note: "Ticked for you: only what your apps make again. You confirm before anything goes.",
      value: Double(picked), busy: list.busy,
      parts: [Self.easy, Self.look, Self.kept].map { part in
        Part(
          name: part, bytes: groups.filter { $0.part == part }.reduce(0) { $0 + $1.size },
          color: Self.color(part))
      })
    VStack(spacing: 0) {
      if goals {
        Feature(
          title: "Need a certain amount?",
          note: "Say how much, and Epura ticks what you’d miss least.", button: "Choose Amount…"
        ) { choosing = true }
        .popover(isPresented: $choosing, arrowEdge: .bottom) { amount }
        if ai || unknown > 0 { Divider().padding(.leading, 20) }
      }
      if ai || unknown > 0 {
        Feature(
          title: "Ask AI about unknown folders",
          note: ai
            ? "On. AI names the folders Epura doesn’t know. It sees their paths and sizes only."
            : "Epura doesn’t know \(plural(unknown, "folder")) here. AI can say what \(unknown == 1 ? "it is, from its path and size" : "they are, from their paths and sizes") only.",
          button: ai ? "Change…" : "Set Up…"
        ) { asking = true }
      }
    }.card()
      .sheet(isPresented: $asking) {
        VStack(spacing: 0) {
          VStack(alignment: .leading, spacing: 4) {
            Text("Ask AI about unknown folders").font(.headline)
            Text("It suggests what a folder is for. It never removes anything.")
              .foregroundStyle(.secondary)
          }.frame(maxWidth: .infinity, alignment: .leading).padding([.horizontal, .top], 20)
          AISettings().scrollDisabled(true)
          HStack {
            Spacer()
            Button("Done") {
              asking = false
              if ai { list.load() }
            }.keyboardShortcut(.defaultAction).controlSize(.large)
          }.padding([.horizontal, .bottom], 20)
        }.frame(width: 480)
      }
    if !list.root.isEmpty {
      HStack {
        Label("Only in " + short(list.root), systemImage: "folder").lineLimit(1)
          .truncationMode(.middle)
        Button("Show Whole Disk") {
          list.root = ""
          list.load()
        }
      }
    }
  }

  private var amount: some View {
    let most = Ladder.items(list.rows).reduce(Int64(0)) { $0 + $1.size }
    let picked = list.selectedBytes
    let wanted = goal ?? min(Double(most), Double(picked))
    return VStack(alignment: .leading, spacing: 12) {
      HStack(alignment: .firstTextBaseline) {
        Text("Make room for")
        Spacer()
        Text(size(Int64(wanted))).font(.title3.weight(.semibold)).monospacedDigit()
      }
      Slider(
        value: Binding(
          get: { wanted },
          set: { value in
            goal = value
            list.choose(value < 1e8 ? [] : Ladder.pick(Int64(value), from: list.rows))
          }), in: 0...Double(max(1, most)), onEditingChanged: { if !$0 { goal = nil } }
      ).accessibilityLabel("Make room for")
      Text(
        "\(plural(list.selected.count, "item")) ticked. You’d have \(size(app.disk.free + picked)) free."
      ).font(.callout).foregroundStyle(.secondary).monospacedDigit()
      Button("Done") { choosing = false }.keyboardShortcut(.defaultAction)
        .frame(maxWidth: .infinity, alignment: .trailing)
    }.padding(18).frame(width: 330)
  }
}

// MARK: - Downloads

struct DownloadsScreen: View {
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []
  @State private var organizing = false

  private static let families: [(String, String, Set<String>, Color)] = [
    (
      "Documents", " · PDFs, slides, spreadsheets",
      ["PDF", "Document", "Slides", "Spreadsheet"], Kind.apps.color
    ),
    ("Pictures and media", "", ["Image", "Video", "Audio"], Kind.media.color),
    (
      "Archives and installers", " · zip, dmg, pkg", ["Archive", "Installer"], Kind.developer.color
    ),
    ("Other files", "", [], Color.kept),
  ]

  private var headings: [Heading] {
    let old = Date().addingTimeInterval(-92 * 86400)
    let rows = list.rows.filter(list.matches)
    let special = ["copy", "installed", "partial"]
    let plain = rows.filter { !special.contains($0.tag) }
    let forgotten = plain.filter { ($0.date ?? Date()) < old }
    let part = "Probably not needed"
    func count(_ rows: [Finding]) -> String { plural(rows.count, "file") }
    func tagged(_ tag: String) -> [Finding] { rows.filter { $0.tag == tag } }
    let first: [Heading] = [
      Heading(
        "Extra copies", note: "The same file is in Downloads twice",
        part: part, color: .safe, rows: tagged("copy")),
      Heading(
        "Used installers", note: "The app is already installed",
        part: part, color: .safe, rows: tagged("installed")),
      Heading(
        "Unfinished downloads", note: "Stopped more than a day ago", part: part, color: .safe,
        rows: tagged("partial")),
      Heading(
        "Not opened in 3 months", note: "Do you still need these?", part: part, color: .safe,
        rows: forgotten.sorted { $0.size > $1.size }),
    ].filter { !$0.rows.isEmpty }
    let left = plain.filter { ($0.date ?? Date()) >= old }
    let rest = Self.families.compactMap { name, note, kinds, color -> Heading? in
      let rows = left.filter { row in
        kinds.isEmpty
          ? !Self.families.contains { $0.2.contains(row.group) } : kinds.contains(row.group)
      }
      return rows.isEmpty
        ? nil
        : Heading(
          name, note: count(rows) + note, part: "Everything else", color: color,
          rows: rows.sorted { $0.size > $1.size })
    }
    return first + rest
  }

  var body: some View {
    let total = list.rows.reduce(Int64(0)) { $0 + $1.size }
    ListScreen(
      list: list, headings: headings,
      style: RowStyle(note: { $0.tag == "copy" ? sentence($0.detail) : "" }),
      verb: "Move to Trash…",
      scanning: "Reading your Downloads",
      empty: Nothing(
        symbol: "arrow.down.circle", title: "Downloads is empty", note: "Nothing to sort out here."),
      act: { confirming = $0 }
    ) {
      let groups = headings
      let spare = groups.filter { $0.color == .safe }.reduce(Int64(0)) { $0 + $1.size }
      Summary(
        amount: size(total), title: "in Downloads",
        note: "Tick files to move them to the Trash. Click one to see more about it.",
        value: Double(total), busy: list.busy,
        parts: [Part(name: "Probably not needed", bytes: spare, color: .safe)]
          + groups.compactMap { group in
            group.color == .safe
              ? nil : Part(name: group.title, bytes: group.size, color: group.color ?? .kept)
          })
      VStack(spacing: 0) {
        Feature(
          title: "Sort files into folders",
          note:
            "Moves loose files into folders like Images and PDFs. You see the plan first.",
          button: "Show Plan…"
        ) { organizing = true }
      }.card()
    }
    .sheet(isPresented: Binding(get: { !confirming.isEmpty }, set: { if !$0 { confirming = [] } }))
    {
      Confirm(
        items: confirming, title: "Move \(plural(confirming.count, "file")) to the Trash?",
        button: "Move to Trash",
        note: "You can put them back from History until you empty the Trash."
      ) { items, _ in list.apply(items) }
    }
    .sheet(isPresented: $organizing) { OrganizeSheet(downloads: list) }
  }
}

struct OrganizeSheet: View {
  @ObservedObject var downloads: ListModel
  @StateObject private var moves = ListModel("sort", ["sort"])
  @StateObject private var back = ListModel("unsort", ["unsort"])
  @Environment(\.dismiss) private var dismiss
  var body: some View {
    let groups = Dictionary(grouping: moves.rows, by: \.group).map { ($0.key, $0.value.count) }
      .sorted { $0.1 > $1.1 }
    VStack(alignment: .leading, spacing: 14) {
      Text("Sort files into folders").font(.headline)
      Text(
        moves.rows.isEmpty
          ? (moves.busy ? "Looking at your files…" : "Everything is already in its place.")
          : "\(plural(moves.rows.count, "file")) will move into \(plural(groups.count, "folder")) inside Downloads. Nothing is deleted."
      ).foregroundStyle(.secondary)
      VStack(spacing: 7) {
        ForEach(groups, id: \.0) { name, count in
          HStack(spacing: 10) {
            Image(nsImage: NSWorkspace.shared.icon(for: .folder)).resizable()
              .frame(width: 18, height: 18)
            Text(name).frame(width: 110, alignment: .leading)
            Meter(value: Double(count), of: Double(groups.first?.1 ?? 1), color: Kind.apps.color)
            Text(count.formatted()).monospacedDigit().foregroundStyle(.secondary)
              .frame(width: 40, alignment: .trailing)
          }
        }
      }
      if moves.applying || back.applying { SwiftUI.ProgressView().frame(maxWidth: .infinity) }
      let problem = [moves.problem, back.problem].first { !$0.isEmpty }
      if let problem { Text(problem).foregroundStyle(.red) }
      HStack {
        if !back.rows.isEmpty { Button("Undo Last Time") { back.apply(back.rows) } }
        Spacer()
        Button("Cancel", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
        Button("Sort Files") { moves.apply(moves.rows) }.keyboardShortcut(.defaultAction)
          .disabled(moves.rows.isEmpty || moves.applying)
      }
    }
    .padding(20).frame(width: 420)
    .onAppear {
      moves.load()
      back.load()
    }
    .onChange(of: moves.outcome?.result) { finish($0, moves, "sorted into folders") }
    .onChange(of: back.outcome?.result) { finish($0, back, "") }
  }

  private func finish(_ result: String?, _ list: ListModel, _ what: String) {
    guard let result, let count = Int(result) else { return }
    // Nothing moved: stay, and say why.
    if count == 0 {
      list.problem = list.outcome?.problems.first ?? "Nothing was moved."
      return
    }
    downloads.finished(
      what.isEmpty ? "Files are back where they were" : "\(plural(count, "file")) \(what)")
    dismiss()
  }
}

// MARK: - Projects

struct ProjectsScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @AppStorage(Defaults.hidden) private var hidden = false
  @AppStorage(Defaults.apps) private var apps = false
  @AppStorage(Defaults.drives) private var drives = false
  @State private var confirming: [Finding] = []

  private func parts(_ row: Finding, _ group: String) -> [Finding] {
    list.rows.filter { $0.parent == row.path && $0.group == group && $0.canSelect }
  }

  var body: some View {
    let everything = list.rows.filter { $0.group == "Project" && list.matches($0) }
      .sorted { $0.size > $1.size }
    let projects = everything.filter(\.blocked.isEmpty)
    let elsewhere = everything.filter { !$0.blocked.isEmpty }
    let month = Date().addingTimeInterval(-30 * 86400)
    let recent = projects.filter { ($0.date ?? .distantPast) > month }
    let idle = projects.filter { ($0.date ?? .distantPast) <= month }
    let archives = list.rows.filter { $0.group == "Archive" && $0.canSelect }
    let total = everything.reduce(Int64(0)) { $0 + $1.size }
    let builds = list.rows.filter { $0.group == "Build files" }.reduce(Int64(0)) { $0 + $1.size }
    let groups = [
      Heading("Worked on this month", color: Kind.apps.color, rows: recent),
      Heading("Not touched in a month", color: .look, rows: idle),
      Heading("In other places", note: "Only shown", color: .kept, rows: elsewhere),
    ].filter { !$0.rows.isEmpty }
    ListScreen(
      list: list, headings: groups,
      style: RowStyle(
        note: { row in
          (row.date.map { "Changed " + ago($0) + " · " } ?? "") + row.detail
        },
        facts: { row in
          (row.part > 0 ? [("Venvs, packages and build output", size(row.part))] : [])
            + list.rows.filter { $0.group == "App data" && $0.parent == row.path }
            .map { ("Kept outside this folder, in \($0.name)", size($0.size)) }
        },
        actions: { row in
          let files = parts(row, "Build files")
          let archive = parts(row, "Archive")
          return
            (files.isEmpty
            ? [] : [RowAction(id: "Remove Build Files…") { confirming = files }])
            + (archive.isEmpty ? [] : [RowAction(id: "Archive Project…") { confirming = archive }])
        }),
      scanning: "Measuring your projects",
      empty: Nothing(
        symbol: "folder", title: "No projects found",
        note: "Epura looked in every folder in your home folder."),
      ticks: false, few: 25
    ) {
      Summary(
        amount: size(total), title: "in \(plural(everything.count, "project"))",
        note: "Click a project to see its Git status and what you can do with it.",
        value: Double(total), busy: list.busy,
        parts: groups.map { Part(name: $0.title, bytes: $0.size, color: $0.color ?? .kept) })
      let closed = list.rows.filter { $0.group == "Closed" }.map(\.name)
      if !closed.isEmpty {
        Feature(
          title: "Epura can’t look in \(closed.formatted(.list(type: .and)))",
          note: "Projects there are missing from this list. Allow Epura in Files & Folders.",
          button: "Open Settings"
        ) {
          NSWorkspace.shared.open(
            URL(
              string:
                "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders")!)
        }.card()
      }
      VStack(spacing: 0) {
        Feature(
          title: "Venvs, packages and build output",
          note: "\(size(builds)) in these projects can be made again.", button: "Open"
        ) { app.go(.environments) }
        Divider().padding(.leading, 20)
        Feature(
          title: "Archive old projects",
          note: archives.isEmpty
            ? "Nothing to archive. Projects show up here after 90 idle days, once Git has all of their files."
            : "Moves \(plural(archives.count, "idle project")) to the Trash. Git has all of their files, so you can get them back.",
          button: archives.isEmpty ? "" : "Review…"
        ) { confirming = archives }
      }.card()
    }
    .modifier(ProjectSheet(list: list, items: $confirming))
    .onChange(of: [hidden, apps, drives]) { _ in list.load() }
  }
}

/// The same last look for a project's build files, from either screen.
struct ProjectSheet: ViewModifier {
  let list: ListModel
  @Binding var items: [Finding]
  func body(content: Content) -> some View {
    content.sheet(isPresented: Binding(get: { !items.isEmpty }, set: { if !$0 { items = [] } })) {
      let archive = items.first?.group == "Archive"
      Confirm(
        items: items,
        title: archive
          ? "Archive \(plural(items.count, "project"))?"
          : "Move \(plural(items.count, "folder")) to the Trash?",
        button: archive ? "Archive" : "Move to Trash",
        note: archive
          ? "Epura checks that the Git remote has the latest commit, then moves the folder to the Trash. Restore it from History."
          : items.contains { $0.detail.hasPrefix("nothing here lists") }
            ? "At least one virtual environment has no requirements file, so you couldn’t reinstall exactly what’s in it. You can put it back from History until you empty the Trash."
            : "Your next install or build makes them again. You can also put them back from History."
      ) { items, _ in list.apply(items) }
    }
  }
}

// MARK: - Venvs and packages

struct EnvironmentsScreen: View {
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []

  private static let kinds: [(String, String, String, Color)] = [
    ("python", "Python venvs", "Virtual environments", Kind.apps.color),
    ("node", "Node packages", "node_modules", Kind.downloads.color),
    ("build", "Build output", "build, dist, target and caches", Kind.documents.color),
  ]

  var body: some View {
    let all = list.rows.filter { $0.group == "Build files" }
    let rows = all.filter(list.matches).sorted { $0.size > $1.size }
    let groups = Self.kinds.map { tag, name, note, color in
      Heading(name, note: note, color: color, rows: rows.filter { $0.tag == tag })
    }.filter { !$0.rows.isEmpty }
    let total = all.reduce(Int64(0)) { $0 + $1.size }
    let synced = all.filter { $0.blocked == "Synced across devices" }
    ListScreen(
      list: list, headings: groups,
      style: RowStyle(
        title: { ($0.parent as NSString).lastPathComponent },
        note: { row in
          // A virtualenv that no project owns: say where it's kept instead.
          let alone = row.parent == row.path
          return
            (alone
            ? "in " + short((row.path as NSString).deletingLastPathComponent)
            : (row.path as NSString).lastPathComponent)
            + (row.date.map { (alone ? " · changed " : " · project changed ") + ago($0) } ?? "")
            + (row.blocked.isEmpty
              ? "" : row.blocked == "Synced across devices" ? " · in iCloud" : " · " + row.blocked)
            + (row.detail.hasPrefix("nothing here lists") ? " · no requirements file" : "")
        }, tint: { $0.canSelect ? .primary : .secondary }),
      verb: "Move to Trash…", scanning: "Looking through your projects",
      empty: Nothing(
        symbol: "shippingbox", title: "No venvs or packages",
        note: "Virtual environments, node_modules and build folders in your projects show up here."),
      act: { confirming = $0 }
    ) {
      Summary(
        amount: size(total), title: "your projects can make again",
        note:
          "Remove these from projects you’re done with. An install or build brings them back, unless it says “no requirements file”.",
        value: Double(total), busy: list.busy,
        parts: groups.map { Part(name: $0.title, bytes: $0.size, color: $0.color ?? .kept) })
      if !synced.isEmpty {
        Feature(
          title: "\(plural(synced.count, "folder")) can’t be ticked: they’re in iCloud Drive",
          note:
            "Deleting a synced folder deletes it on your other devices too, so Epura leaves these alone. Move projects out of Desktop and Documents to manage them here."
        ).card()
      }
    }
    .modifier(ProjectSheet(list: list, items: $confirming))
  }
}

// MARK: - AI models

struct ModelsScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []
  @State private var sharing: [Finding] = []

  private static let stores: [(String, Color)] = [
    ("Ollama", Kind.developer.color), ("LM Studio", Kind.apps.color),
    ("Hugging Face", Kind.documents.color), ("Other apps", Kind.downloads.color),
    ("Your folders", Kind.media.color),
  ]

  var body: some View {
    let models = list.rows.filter { $0.mode == "library" }
    let rows = models.filter(list.matches).sorted { $0.size > $1.size }
    let copies = list.rows.filter { $0.mode == "dedupe" && list.matches($0) }
    let groups = Self.stores.map { name, color in
      let rows = rows.filter { $0.group == name }
      let shared = !rows.isEmpty && !rows.contains(where: \.canSelect)
      return Heading(
        name,
        note: name == "Other apps"
          ? "Remove these from inside each app"
          : name == "Your folders"
            ? "In projects and folders of yours"
            : !shared
              ? ""
              : name == "Ollama"
                ? "Remove these in Ollama" : "Share files: remove all at once in Clean Up",
        color: color, rows: rows)
    }.filter { !$0.rows.isEmpty }
    let total = models.reduce(Int64(0)) { $0 + $1.size }
    ListScreen(
      list: list,
      headings: (copies.isEmpty
        ? []
        : [
          Heading(
            "Stored twice", note: "Apps can share one copy", color: .safe, rows: copies)
        ]) + groups,
      style: RowStyle(
        note: { $0.mode == "dedupe" ? sentence($0.detail) : $0.detail },
        icon: { Icons.app($0.group) ?? $0.path },
        button: { row in
          row.mode == "dedupe" && row.canSelect
            ? RowAction(id: "Share One Copy…") { sharing = [row] } : nil
        }),
      verb: "Move to Trash…", scanning: "Looking for AI models",
      empty: Nothing(
        symbol: "brain", title: "No AI models found",
        note:
          "Models from Ollama, LM Studio, Hugging Face, other apps and your projects show up here."),
      act: { confirming = $0 }
    ) {
      Summary(
        amount: size(total), title: "of AI models",
        note: "Tick the ones you don’t use. To use one again, you’d have to download it again.",
        value: Double(total), busy: list.busy,
        parts: groups.map { Part(name: $0.title, bytes: $0.size, color: $0.color ?? .kept) })
    }
    .sheet(isPresented: Binding(get: { !confirming.isEmpty }, set: { if !$0 { confirming = [] } }))
    {
      Confirm(
        items: confirming, title: "Move \(plural(confirming.count, "model")) to the Trash?",
        button: "Move to Trash",
        note:
          "Quit apps that are using them first. Put them back from History until you empty the Trash."
      ) { items, _ in list.apply(items) }
    }
    .sheet(isPresented: Binding(get: { !sharing.isEmpty }, set: { if !$0 { sharing = [] } })) {
      Confirm(
        items: sharing, title: "Store this model once?", button: "Share One Copy",
        note: "Both apps keep a working file in the same place. macOS stores the data once."
      ) { items, _ in list.apply(items) }
    }
  }
}

// MARK: - Docker and tools

struct ToolsScreen: View {
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []

  private static let names = [
    "brew": "Homebrew", "uv": "uv", "conda": "Conda", "pnpm": "pnpm", "go": "Go", "bun": "Bun",
    "pod": "CocoaPods", "hf": "Hugging Face", "xcrun": "Xcode simulators", "docker": "Docker",
  ]

  private func title(_ row: Finding) -> String {
    row.mode == "tools" ? Self.names[row.group] ?? row.group : Icons.title(row)
  }

  var body: some View {
    let rows = list.rows.filter(list.matches)
    let docker = rows.filter { $0.mode == "docker" }
    let xcode = rows.filter { $0.mode == "xcode" }
    let groups = [
      Heading(
        "Clean up with the tool itself", note: "Each uses its own command",
        color: Kind.apps.color, rows: rows.filter { $0.mode == "tools" }),
      Heading("Docker", note: "Volumes can hold data", color: .look, rows: docker),
      Heading("Xcode", color: Kind.developer.color, rows: xcode),
    ].filter { !$0.rows.isEmpty }
    ListScreen(
      list: list, headings: groups,
      style: RowStyle(
        title: title,
        note: { $0.mode == "tools" ? "Removes " + $0.detail : sentence($0.detail) },
        mark: { row in
          row.path.isEmpty
            ? (row.mode == "docker" ? "shippingbox.fill" : "terminal.fill", Kind.apps.color) : nil
        },
        facts: { $0.mode == "tools" ? [("Command", $0.name)] : [] },
        button: { row in
          row.canSelect
            ? RowAction(id: row.mode == "tools" ? "Run…" : "Remove…") { confirming = [row] } : nil
        }),
      scanning: "Checking your developer tools",
      empty: Nothing(
        symbol: "wrench.and.screwdriver", title: "Nothing to clean up",
        note: "Homebrew, uv, conda, Docker and Xcode show up here when they’re installed."),
      ticks: false
    ) {
      let bytes = list.rows.reduce(Int64(0)) { $0 + $1.size }
      Summary(
        amount: bytes > 0 ? size(bytes) : "",
        title: bytes > 0 ? "in Docker and Xcode" : "Docker and developer tools",
        note: "Let each tool clear out what it no longer needs. These can’t be put back.",
        value: Double(bytes), busy: list.busy)
      if docker.isEmpty || xcode.isEmpty {
        VStack(spacing: 0) {
          if docker.isEmpty {
            Feature(
              title: "Docker",
              note: (list.summaries["docker"] ?? "").isEmpty
                ? "Nothing to remove."
                : "Not running. Start it, then scan again to see its images, volumes and build cache."
            )
          }
          if docker.isEmpty && xcode.isEmpty { Divider().padding(.leading, 20) }
          if xcode.isEmpty {
            Feature(title: "Xcode", note: "No old simulators or build folders to remove.")
          }
        }.card()
      }
    }
    .sheet(isPresented: Binding(get: { !confirming.isEmpty }, set: { if !$0 { confirming = [] } }))
    {
      let row = confirming.first
      let trash = row?.permanent == false
      Confirm(
        items: confirming,
        title: row.map { $0.mode == "tools" ? "Clean up \(title($0))?" : "Remove \(title($0))?" }
          ?? "",
        button: row?.mode == "tools" ? "Run Cleanup" : trash ? "Move to Trash" : "Remove",
        note: row?.mode == "tools"
          ? "Runs “\(row?.name ?? "")”. It can’t be undone."
          : trash
            ? "You can put it back from History until you empty the Trash." : "It can’t be undone.",
        name: title
      ) { items, _ in list.apply(items) }
    }
  }
}

// MARK: - Compress

struct CompressScreen: View {
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []

  var body: some View {
    let rows = list.rows.filter(list.matches)
    let names = Dictionary(grouping: rows, by: \.name)
    let able = list.rows.filter(\.canSelect)
    let saving = able.reduce(Int64(0)) { $0 + $1.size }
    let whole = able.reduce(Int64(0)) { $0 + max($1.part, $1.size) }
    let headings = [
      Heading(
        "Tools and apps", note: "The same files, stored smaller",
        rows: rows.filter { $0.mode == "compress" && $0.canSelect }.sorted { $0.size > $1.size }),
      Heading(
        "Copies of packages", note: "Several projects share one copy",
        rows: rows.filter { $0.mode == "packages" }),
      Heading(
        "Already as small as they get",
        rows: rows.filter { $0.mode == "compress" && !$0.canSelect }),
    ]
    ListScreen(
      list: list, headings: headings.filter { !$0.rows.isEmpty },
      style: RowStyle(
        note: { row in
          // Two folders can both be called "Apps".
          let place = (names[row.name]?.count ?? 0) > 1 ? short(row.path) : ""
          let change =
            row.canSelect && row.part > 0
            ? "\(size(row.part)) now, about \(size(row.part - row.size)) after" : ""
          return [place, change].filter { !$0.isEmpty }.joined(separator: " · ")
        },
        amount: { $0.canSelect && $0.size > 0 ? "−\(size($0.size))" : "" }, tint: { _ in .safe }),
      verb: "Compress…", scanning: "Testing how small things can get",
      empty: Nothing(
        symbol: "arrow.down.right.and.arrow.up.left", title: "Nothing to compress",
        note: "Your tools and apps already take as little space as they can."),
      act: { confirming = $0 }
    ) {
      Summary(
        amount: saving > 0 ? size(saving) : "",
        title: saving > 0 ? "you can save without deleting" : "Save space without deleting",
        note:
          "macOS keeps the files compressed and opens them as usual. Tick what you want to shrink.",
        value: Double(saving),
        parts: saving > 0
          ? [
            Part(name: "After compressing", bytes: whole - saving, color: Kind.apps.color),
            Part(name: "Space you get back", bytes: saving, color: .safe),
          ] : [])
      if list.busy {
        HStack(spacing: 10) {
          SwiftUI.ProgressView(
            value: Double(list.progress.done ?? 0), total: Double(max(1, list.progress.of ?? 1))
          ).frame(width: 140)
          Text(list.progress.note.map { "Testing \($0)" } ?? "Testing").foregroundStyle(.secondary)
        }.font(.callout)
      }
    }
    .sheet(isPresented: Binding(get: { !confirming.isEmpty }, set: { if !$0 { confirming = [] } }))
    {
      Confirm(
        items: confirming, title: "Compress \(plural(confirming.count, "place"))?",
        button: "Compress",
        note:
          "Every file stays where it is and opens the same. Time Machine will back these files up again."
      ) { items, _ in list.apply(items) }
    }
  }
}

// MARK: - History

struct HistoryScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @StateObject private var trash = ListModel("trash", ["trash"])
  @State private var emptying = false

  /// What happened, with a symbol and a color that always mean the same thing.
  private static let events: [String: (String, String, Color)] = [
    "trashed": ("Moved to Trash", "trash.circle.fill", Kind.apps.color),
    "archived": ("Archived", "archivebox.circle.fill", Kind.apps.color),
    "deleted": ("Deleted", "xmark.circle.fill", Kind.media.color),
    "ran": ("Cleaned by its own tool", "terminal.fill", Kind.documents.color),
    "cloned": ("Shares one copy", "square.on.square.fill", Color.safe),
    "compressed": ("Compressed", "arrow.down.right.and.arrow.up.left.circle.fill", Color.safe),
    "expanded": ("Expanded", "arrow.up.left.and.arrow.down.right.circle.fill", Color.kept),
    "restored": ("Put back", "arrow.uturn.backward.circle.fill", Color.kept),
    "undone": ("Cleaned, then put back", "arrow.uturn.backward.circle.fill", Color.kept),
  ]
  private static let back: Set<String> = ["restored", "undone", "expanded"]
  /// What was put back again saved nothing.
  private static func saved(_ rows: [Finding]) -> Int64 {
    rows.reduce(0) { back.contains($1.step) ? $0 : $0 + $1.size }
  }
  private static func name(_ day: Date) -> String {
    let words = DateFormatter()
    words.doesRelativeDateFormatting = true
    words.dateStyle = .long
    return words.string(from: day)
  }

  var body: some View {
    let done = list.rows.filter { $0.mode == "history" }
    let days = Dictionary(grouping: done.filter(list.matches)) { row in
      Calendar.current.startOfDay(for: row.date ?? .distantPast)
    }.sorted { $0.key > $1.key }
    let away = list.rows.filter { $0.mode == "restore" && list.matches($0) }
    let freed = Self.saved(done)
    let bin = trash.rows.first
    let groups =
      (away.isEmpty
        ? [] : [Heading("Archived projects", color: Kind.apps.color, rows: away)])
      + days.map { day, rows in
        Heading(
          Self.name(day), id: "\(day)", note: plural(rows.count, "change"),
          rows: rows.sorted { $0.when > $1.when }, size: Self.saved(rows))
      }
    ListScreen(
      list: list, headings: groups,
      style: RowStyle(
        note: { row in
          if row.mode == "restore" { return row.detail }
          let time = row.date?.formatted(date: .omitted, time: .shortened) ?? ""
          return (Self.events[row.step]?.0 ?? row.step) + " at " + time
        },
        tint: { Self.back.contains($0.step) ? .secondary : .primary },
        mark: { row in
          let event = Self.events[row.mode == "restore" ? "archived" : row.step]
          return (event?.1 ?? "circle.fill", event?.2 ?? .kept)
        },
        button: { row in
          row.canSelect
            ? RowAction(id: row.mode == "restore" ? "Restore" : "Put Back") { list.apply([row]) }
            : nil
        }),
      scanning: "Reading your history",
      empty: Nothing(
        symbol: "clock", title: "Nothing here yet",
        note:
          "Everything Epura cleans is listed here, and what’s still in the Trash can be put back."),
      ticks: false, few: 5
    ) {
      Summary(
        amount: freed > 0 ? size(freed) : "", title: freed > 0 ? "saved so far" : "History",
        note: "Everything Epura changed, newest first. What’s still in the Trash can be put back.",
        value: Double(freed), busy: list.busy,
        parts: ["trashed", "deleted", "compressed", "cloned", "archived", "ran"].compactMap {
          step in
          guard let (name, _, color) = Self.events[step] else { return nil }
          return Part(
            name: name, bytes: done.filter { $0.step == step }.reduce(0) { $0 + $1.size },
            color: color)
        })
      if let bin {
        Feature(
          title: "Empty the Trash",
          note: (bin.size > 0 ? "Frees \(size(bin.size)). " : "")
            + "Erases everything in it for good, including things Epura didn’t put there.",
          button: "Empty Trash…"
        ) { emptying = true }.disabled(trash.applying).card()
      }
    }
    .onAppear { trash.load() }
    .confirmationDialog("Empty the Trash?", isPresented: $emptying) {
      Button("Empty Trash", role: .destructive) { trash.apply(trash.rows) }
    } message: {
      Text(
        "This erases everything in the Trash, including things Epura didn’t put there. It can’t be undone."
      )
    }
    .onChange(of: trash.outcome?.result) { result in
      guard result != nil else { return }
      if let problem = trash.outcome?.problems.first { list.problem = problem }
      app.refresh()
    }
  }
}
