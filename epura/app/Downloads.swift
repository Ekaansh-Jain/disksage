import QuickLookThumbnailing
import SwiftUI

struct DownloadsScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @ObservedObject var sorting: ListModel
  @State private var organizing = false
  var body: some View {
    Group {
      if app.sortingShown { SortingView(list: sorting) } else { FilesView(list: list) }
    }
    .toolbar {
      ToolbarItem {
        if !app.sortingShown { Button("Sort Into Folders") { organizing = true } }
      }
      ToolbarItem {
        Picker("Show", selection: $app.sortingShown) {
          Text("Files").tag(false)
          Text("Sorting").tag(true)
        }.pickerStyle(.segmented)
      }
    }
    .sheet(isPresented: $organizing) { OrganizeSheet(downloads: list, sorting: sorting) }
  }
}

// MARK: - Files

private struct FilesView: View {
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []
  @State private var pile = ""

  struct Pile: Identifiable {
    let id: String
    let note: String
    let spare: Bool
    let rows: [Finding]
    var size: Int64 { rows.reduce(0) { $0 + $1.size } }
  }

  private static let families: [(String, Set<String>)] = [
    ("Documents", ["PDF", "Document", "Slides", "Spreadsheet"]),
    ("Photos, media", ["Image", "Video", "Audio"]), ("Archives", ["Archive", "Installer"]),
    ("Other files", []),
  ]

  private var piles: [Pile] {
    let old = Date().addingTimeInterval(-92 * 86400)
    let rows = list.rows.filter(list.matches)
    func pile(_ name: String, _ spare: Bool, _ rows: [Finding]) -> Pile {
      Pile(
        id: name, note: plural(rows.count, "file"), spare: spare,
        rows: rows.sorted { $0.size > $1.size })
    }
    let plain = rows.filter { !["copy", "installed", "partial"].contains($0.tag) }
    let recent = plain.filter { ($0.date ?? Date()) >= old }
    let first = [
      pile("Extra copies", true, rows.filter { $0.tag == "copy" }),
      pile("Used installers", true, rows.filter { $0.tag == "installed" }),
      pile("Unfinished", true, rows.filter { $0.tag == "partial" }),
      pile("Not opened", true, plain.filter { ($0.date ?? Date()) < old }),
    ]
    let rest = Self.families.map { name, kinds in
      pile(
        name, false,
        recent.filter { row in
          kinds.isEmpty
            ? !Self.families.contains { $0.1.contains(row.group) } : kinds.contains(row.group)
        })
    }
    return (first + rest).filter { !$0.rows.isEmpty }
  }

  var body: some View {
    let piles = piles
    let open = piles.first { $0.id == pile } ?? piles.first
    Filled(
      list: list, scanning: "Reading your Downloads",
      empty: Nothing(symbol: "checkmark.circle", title: "Downloads is empty"),
      isEmpty: piles.isEmpty
    ) {
      Page(spacing: 18) {
        tiles("Probably not needed", .safe, piles.filter(\.spare), open)
        tiles("Everything else", .secondary, piles.filter { !$0.spare }, open)
        if let open { files(open) }
      }
    }
    .overlay(alignment: .bottom) {
      ActionBar(list: list, noun: "file", verb: "Move to Trash") { confirming = $0 }
    }
    .toolbar { Checking(list: list) }
    .asks($confirming) { items in
      Confirm(
        items: items, title: "Move \(plural(items.count, "file")) to the Trash?",
        button: "Move to Trash", note: "You can put them back from History.", name: { $0.name }
      ) { items, _ in list.apply(items) }
    }
  }

  @ViewBuilder private func tiles(_ title: String, _ color: Color, _ piles: [Pile], _ open: Pile?)
    -> some View
  {
    if !piles.isEmpty {
      VStack(alignment: .leading, spacing: 8) {
        Text(title).font(.callout.weight(.medium)).foregroundStyle(color)
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 178), spacing: 10)], spacing: 10) {
          ForEach(piles) { item in
            let chosen = item.id == open?.id
            Button {
              withAnimation(.settle) { pile = item.id }
            } label: {
              HStack(spacing: 10) {
                RowIcon(path: item.rows[0].path, side: 26)
                VStack(alignment: .leading, spacing: 1) {
                  Text(item.id).fontWeight(.medium)
                  Text(item.note).font(.callout)
                    .foregroundStyle(chosen ? AnyShapeStyle(.white.opacity(0.8)) : AnyShapeStyle(.secondary))
                }
                Spacer(minLength: 4)
                Text(size(item.size)).fontWeight(.semibold).monospacedDigit().fixedSize()
              }
              .lineLimit(1).padding(.horizontal, 12).padding(.vertical, 10)
              .foregroundStyle(chosen ? .white : .primary)
              .background(
                chosen ? Color.accentColor : .card,
                in: RoundedRectangle(cornerRadius: 11, style: .continuous)
              ).contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityAddTraits(chosen ? .isSelected : [])
          }
        }
      }
    }
  }

  private func files(_ pile: Pile) -> some View {
    let ids = pile.rows.filter(\.canSelect).map(\.id)
    let all = !ids.isEmpty && ids.allSatisfy(list.chosen.contains)
    return VStack(alignment: .leading, spacing: 10) {
      Title(pile.id == "Not opened" ? "Not opened in 3 months" : pile.id) {
        if !ids.isEmpty {
          Button(all ? "Untick All" : "Tick All") { list.toggle(ids, !all) }.buttonStyle(Raised())
        }
      }
      LazyVGrid(
        columns: [GridItem(.adaptive(minimum: 128, maximum: 180), spacing: 10)], spacing: 10
      ) {
        ForEach(pile.rows) { FileTile(row: $0, list: list) }
      }
    }
  }
}

/// A file as you'd recognize it: by what it looks like.
private struct FileTile: View {
  let row: Finding
  @ObservedObject var list: ListModel
  @State private var over = false
  @State private var preview: URL?
  var body: some View {
    let on = list.chosen.contains(row.id)
    VStack(spacing: 5) {
      Preview(path: row.path).frame(height: 82).padding(.top, 14)
      Text(row.name).lineLimit(1).truncationMode(.middle).padding(.top, 5)
      Text(size(row.size)).font(.callout).foregroundStyle(.secondary).monospacedDigit()
    }
    .padding(.horizontal, 8).padding(.bottom, 10).frame(maxWidth: .infinity)
    .background(
      on ? Color.accentColor.opacity(0.24) : over ? Color.primary.opacity(0.06) : .clear,
      in: RoundedRectangle(cornerRadius: 11, style: .continuous)
    )
    .overlay(
      RoundedRectangle(cornerRadius: 11, style: .continuous)
        .strokeBorder(on ? Color.accentColor : .clear, lineWidth: 1.5)
    )
    .overlay(alignment: .topLeading) {
      if row.canSelect { Check(ids: [row.id], list: list, label: row.name).padding(9) }
    }
    .contentShape(Rectangle())
    .onHover { over = $0 }
    .onTapGesture(count: 2) { preview = URL(fileURLWithPath: row.path) }
    .simultaneousGesture(
      TapGesture().onEnded { if row.canSelect { list.toggle([row.id], !on) } })
    .contextMenu { RowMenu(row: row, list: list, preview: $preview) }
    .quickLookPreview($preview)
    .help([row.name, sentence(row.blocked.isEmpty ? row.detail : row.blocked)].joined(separator: "\n"))
    .accessibilityElement(children: .contain)
  }
}

/// The file's own picture from Quick Look, or its icon until that's ready.
private struct Preview: View {
  let path: String
  @State private var image: NSImage?
  @MainActor private static let seen = NSCache<NSString, NSImage>()
  var body: some View {
    Image(nsImage: image ?? Icons.icon(path)).resizable().aspectRatio(contentMode: .fit)
      .clipShape(RoundedRectangle(cornerRadius: image == nil ? 0 : 4))
      .shadow(color: .black.opacity(image == nil ? 0 : 0.3), radius: 3, y: 1)
      .task(id: path) {
        if let known = Self.seen.object(forKey: path as NSString) {
          image = known
          return
        }
        let request = QLThumbnailGenerator.Request(
          fileAt: URL(fileURLWithPath: path), size: CGSize(width: 130, height: 82), scale: 2,
          representationTypes: .thumbnail)
        guard
          let made = try? await QLThumbnailGenerator.shared.generateBestRepresentation(for: request)
        else { return }
        Self.seen.setObject(made.nsImage, forKey: path as NSString)
        image = made.nsImage
      }
  }
}

/// Sort what's loose right now: where everything goes, before it goes.
struct OrganizeSheet: View {
  let downloads: ListModel
  @ObservedObject var sorting: ListModel
  @StateObject private var moves = ListModel("sort", ["sort"])
  @EnvironmentObject var app: AppModel
  @Environment(\.dismiss) private var dismiss

  /// The files sorted by hand together last time.
  private var last: [Finding] {
    let hand = sorting.rows.filter { $0.step == "hand" && $0.canSelect && !$0.tag.isEmpty }
    return hand.first.map { first in hand.filter { $0.tag == first.tag } } ?? []
  }

  var body: some View {
    let groups = Dictionary(grouping: moves.rows, by: \.group).map { ($0.key, $0.value.count) }
      .sorted { ($0.1, $1.0) > ($1.1, $0.0) }
    let working = moves.applying || sorting.applying
    VStack(alignment: .leading, spacing: 14) {
      Text(
        moves.first
          ? "Looking at your files"
          : moves.rows.isEmpty
            ? "Everything is in its place"
            : "Sort \(plural(moves.rows.count, "file")) into \(plural(groups.count, "folder"))?"
      ).font(.title3.weight(.semibold))
      if moves.first || working {
        SwiftUI.ProgressView(
          value: working ? Double(moves.progress.done ?? 0) : nil,
          total: Double(max(1, moves.progress.of ?? 1))
        ).progressViewStyle(.linear)
      } else if moves.rows.isEmpty {
        Text("Files that just arrived, or are still downloading, wait their turn.")
          .foregroundStyle(.secondary)
      }
      ScrollView {
        VStack(spacing: 0) {
          ForEach(groups, id: \.0) { name, count in
            HStack(spacing: 10) {
              Image(nsImage: NSWorkspace.shared.icon(for: .folder)).resizable()
                .frame(width: 20, height: 20)
              Text(name).lineLimit(1)
              Spacer()
              Text(count.formatted()).monospacedDigit().foregroundStyle(.secondary)
            }.padding(.vertical, 7)
            Divider()
          }
        }
      }.frame(height: min(280, CGFloat(groups.count) * 35))
      let problem = moves.problem.isEmpty ? moves.stayed.first?.why ?? "" : moves.problem
      if !problem.isEmpty { Text(sentence(problem)).foregroundStyle(.red) }
      HStack(spacing: 10) {
        if !last.isEmpty && !working {
          Button("Undo Last Time") {
            sorting.apply(last)
            app.sortingShown = true
            dismiss()
          }
        }
        Spacer()
        Button(moves.rows.isEmpty ? "Done" : "Cancel", role: .cancel) { dismiss() }
          .keyboardShortcut(.cancelAction)
        if !moves.rows.isEmpty {
          Button("Sort Files") { moves.apply(moves.rows) }.keyboardShortcut(.defaultAction)
            .disabled(working)
        }
      }.controlSize(.large)
    }
    .padding(22).frame(width: 420)
    .onAppear { moves.load() }
    .onChange(of: moves.outcome?.result) { result in
      // Nothing moved: stay, and say why.
      guard let count = result.flatMap(Int.init), count > 0 else { return }
      sorting.load()
      downloads.finished("\(plural(count, "file")) sorted into folders")
      dismiss()
    }
  }
}

// MARK: - Sorting

/// What the engine says about sorting, beside the list of moved files.
struct SortingInfo: Decodable {
  struct Rule: Decodable, Identifiable, Equatable {
    let id, by, value, folder: String
  }
  struct Spot: Decodable, Identifiable {
    let folder, kind, path: String
    let rules: [Rule]
    let files: Int
    let bytes: Int64
    let off: Bool
    var id: String { folder }
  }
  let spots: [Spot]
  let site: String
  let count, loose, waiting: Int
  let settings: Care.Settings
  let problems: [String: String]

  static func read(_ text: String?) -> SortingInfo? {
    text.flatMap { try? JSONDecoder().decode(SortingInfo.self, from: Data($0.utf8)) }
  }
}

private struct SortingView: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @State private var editing: Draft?
  @State private var rolling = false
  @State private var problem = ""
  @State private var few = true

  private static let kinds = [
    "PDF": "PDF files", "Document": "Word, Pages, text", "Slides": "Keynote, PowerPoint",
    "Spreadsheet": "Excel, Numbers, CSV", "Image": "JPG, PNG, HEIC", "Video": "MP4 and MOV",
    "Audio": "MP3 and WAV", "Archive": "ZIP and RAR", "Installer": "DMG and PKG",
  ]

  private static func words(_ rule: SortingInfo.Rule) -> String {
    switch rule.by {
    case "site": return "From " + rule.value
    case "name": return "“\(rule.value)” in the name"
    case "kind": return "Every " + rule.value.lowercased()
    default: return "Bigger than \(rule.value) MB"
    }
  }

  private var days: [(Date, [Finding])] {
    Dictionary(grouping: list.rows.filter(list.matches)) {
      Calendar.current.startOfDay(for: $0.date ?? .distantPast)
    }.sorted { $0.key > $1.key }
  }

  var body: some View {
    let info = SortingInfo.read(list.summaries["sorting"])
    ZStack {
      if let info {
        Page {
          let trouble = [problem, list.problem, info.problems["sort"] ?? "", info.problems["run"] ?? ""]
            .first { !$0.isEmpty }
          if let trouble {
            Banner(title: "Sorting needs your help", note: trouble, button: "Open Settings") {
              openPrivacy("FilesAndFolders")
            } icon: {
              Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
            }
          }
          automatic(info.settings)
          places(info)
          moved
        }
      } else if list.problem.isEmpty {
        Scanning(title: "Reading your rules", progress: list.progress)
      } else {
        Nothing(
          symbol: "exclamationmark.triangle", title: "Epura couldn’t look", note: list.problem,
          button: "Try Again"
        ) { list.load() }
      }
    }
    .overlay(alignment: .bottom) { ActionBar(list: list, items: [], verb: "") { _ in } }
    .toolbar { Checking(list: list) }
    .sheet(item: $editing) { draft in
      RuleSheet(draft: draft) { list.load() }
    }
    .sheet(isPresented: $rolling) { RollbackSheet(list: list) }
    .onAppear { list.appear() }
  }

  private func automatic(_ settings: Care.Settings) -> some View {
    HStack(spacing: 14) {
      VStack(alignment: .leading, spacing: 2) {
        Text("Sort new downloads automatically").fontWeight(.semibold)
        Text("Each file waits here first, so you can still find it").font(.callout)
          .foregroundStyle(.secondary)
      }
      Spacer()
      Picker(
        "Wait", selection: Binding(get: { settings.wait }, set: { change(["wait": $0]) })
      ) { Care.waits(settings.wait) }.labelsHidden().fixedSize()
      Toggle(
        "Sort new downloads automatically",
        isOn: Binding(
          get: { settings.sort },
          set: { on in
            if on { Notices.ask() }
            change(["sort": on])
          })
      ).toggleStyle(.switch).labelsHidden()
    }.padding(.horizontal, 16).padding(.vertical, 14).card()
  }

  private func change(_ values: [String: Any]) {
    Task {
      do {
        try await Engine.change(Request("automatic", ["set": values]))
        problem = ""
      } catch { problem = error.localizedDescription }
      list.load()
    }
  }

  private func rule(_ values: [String: Any]) {
    Task {
      do {
        try await Engine.change(Request("rule", values))
        problem = ""
      } catch { problem = error.localizedDescription }
      list.load()
    }
  }

  private func places(_ info: SortingInfo) -> some View {
    let spots = info.spots.sorted {
      ($0.rules.isEmpty ? 1 : 0, -$0.files, $0.folder) < ($1.rules.isEmpty ? 1 : 0, -$1.files, $1.folder)
    }
    return VStack(alignment: .leading, spacing: 10) {
      Title("Where things go") { Button("Add Rule") { editing = Draft() }.buttonStyle(Raised()) }
      LazyVGrid(columns: [GridItem(.adaptive(minimum: 190), spacing: 10)], spacing: 10) {
        ForEach(spots) { spot in
          let words =
            spot.off
            ? "Off: these stay loose"
            : spot.rules.isEmpty
              ? Self.kinds[spot.kind] ?? spot.kind
              : spot.rules.map(Self.words).joined(separator: ", ")
          Button {
            if let rule = spot.rules.first { editing = Draft(rule) } else { reveal(spot.path) }
          } label: {
            HStack(spacing: 10) {
              Image(nsImage: NSWorkspace.shared.icon(for: .folder)).resizable()
                .frame(width: 28, height: 28).opacity(spot.off ? 0.4 : 1)
              VStack(alignment: .leading, spacing: 1) {
                Text((spot.folder as NSString).lastPathComponent).fontWeight(.medium)
                Text(words).font(.callout).foregroundStyle(.secondary)
              }
              Spacer(minLength: 4)
              if spot.files > 0 {
                Text(spot.files.formatted()).foregroundStyle(.secondary).monospacedDigit()
              }
            }.lineLimit(1).padding(.horizontal, 12).padding(.vertical, 11).card()
              .contentShape(Rectangle())
          }
          .buttonStyle(.plain).help(spot.folder + "\n" + words)
          .contextMenu {
            ForEach(spot.rules) { rule in
              Button("Edit “\(Self.words(rule))”…") { editing = Draft(rule) }
            }
            if !spot.kind.isEmpty {
              Button(spot.off ? "Sort These Again" : "Leave These Loose") {
                rule(["op": spot.off ? "on" : "off", "value": spot.kind])
              }
            }
            Button("Show in Finder") { reveal(spot.path) }.disabled(spot.files == 0)
          }
        }
      }
      if !info.site.isEmpty {
        HStack(spacing: 10) {
          Image(systemName: "folder.badge.plus").foregroundStyle(Color.accentColor)
          Text("\(plural(info.count, "file")) came from \(info.site)")
          Spacer()
          Button("No Thanks") { rule(["op": "no thanks", "value": info.site]) }.buttonStyle(.link)
          Button("Give Them a Folder") { editing = Draft(site: info.site) }.buttonStyle(Raised())
        }.padding(.horizontal, 12).padding(.top, 6)
      }
    }
  }

  @ViewBuilder private var moved: some View {
    let days = days
    let shown = few ? Array(days.prefix(7)) : days
    VStack(alignment: .leading, spacing: 10) {
      Title("What moved") {
        if list.rows.contains(where: \.canSelect) {
          Button("Go Back to a Day") { rolling = true }.buttonStyle(Raised())
        }
      }
      if days.isEmpty {
        Text(
          list.query.isEmpty
            ? "Nothing yet. Every file sorted from now on is listed here, with a way back."
            : "Nothing called “\(list.query)” was sorted."
        ).foregroundStyle(.secondary)
      }
      ForEach(shown, id: \.0) { day, rows in
        VStack(alignment: .leading, spacing: 0) {
          HStack {
            Text(day < Date(timeIntervalSince1970: 86400) ? "Earlier" : Day.name(day))
              .font(.callout.weight(.medium)).foregroundStyle(.secondary)
            Spacer()
            let able = rows.filter(\.canSelect)
            if able.count > 0 {
              Button("Undo This Day") { list.apply(able) }.buttonStyle(.link)
                .disabled(list.applying)
            }
          }.padding(.horizontal, 14).padding(.vertical, 6)
          ForEach(rows.prefix(few ? 12 : 1000)) { row in
            Divider().padding(.horizontal, 14)
            Row(
              row: row, list: list,
              style: RowStyle(
                title: { $0.name },
                note: { row in
                  let time = row.when > 0 ? row.date?.formatted(date: .omitted, time: .shortened) : nil
                  let how = row.blocked.isEmpty ? (row.step == "auto" ? "Automatically" : "By you") : row.blocked
                  return [how, time].compactMap { $0 }.joined(separator: ", ")
                }, amount: { _ in "" }), ticks: false,
              press: { if row.canSelect { reveal(row.path) } }
            ) {
              Image(nsImage: NSWorkspace.shared.icon(for: .folder)).resizable()
                .frame(width: 18, height: 18)
              Text(row.group).lineLimit(1).frame(width: 120, alignment: .leading)
              Button("Put Back") { list.apply([row]) }.buttonStyle(Raised())
                .disabled(!row.canSelect || list.applying).opacity(row.canSelect ? 1 : 0)
            }
          }
        }
      }
      if few && (days.count > 7 || shown.contains { $0.1.count > 12 }) {
        Button("Show Everything") { few = false }.buttonStyle(Raised())
          .frame(maxWidth: .infinity)
      }
    }
  }
}

enum Day {
  static func name(_ day: Date) -> String {
    let words = DateFormatter()
    words.doesRelativeDateFormatting = true
    words.dateStyle = .long
    return words.string(from: day)
  }
}

func openPrivacy(_ pane: String) {
  NSWorkspace.shared.open(
    URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_\(pane)")!)
}

struct Draft: Identifiable {
  let id = UUID()
  var rule = ""
  var by = "site"
  var value = ""
  var folder = ""

  init() {}
  init(_ rule: SortingInfo.Rule) {
    self.rule = rule.id
    by = rule.by
    value = rule.value
    folder = rule.folder
  }
  init(site: String) {
    value = site
    let name = site.split(separator: ".").dropLast().last.map(String.init) ?? site
    folder = name.prefix(1).uppercased() + name.dropFirst()
  }
}

/// One rule, as a sentence, with the files it fits right now.
private struct RuleSheet: View {
  @State var draft: Draft
  let saved: () -> Void
  @State private var fits: [Finding] = []
  @State private var problem = ""
  @State private var working = false
  @Environment(\.dismiss) private var dismiss

  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      Text(
        draft.folder.isEmpty
          ? "New rule" : "Files that go to \((draft.folder as NSString).lastPathComponent)"
      ).font(.title3.weight(.semibold)).lineLimit(1)
      Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 12) {
        GridRow {
          Text("Files that").foregroundStyle(.secondary)
          HStack(spacing: 8) {
            Picker("Files that", selection: $draft.by) {
              Text("came from").tag("site")
              Text("have in the name").tag("name")
              Text("are").tag("kind")
              Text("are bigger than").tag("size")
            }.labelsHidden().fixedSize()
            switch draft.by {
            case "kind":
              Picker("Kind", selection: $draft.value) {
                ForEach(
                  [
                    ("PDF", "PDFs"), ("Document", "Documents"), ("Slides", "Slides"),
                    ("Spreadsheet", "Spreadsheets"), ("Image", "Images"), ("Video", "Videos"),
                    ("Audio", "Audio"), ("Archive", "Archives"), ("Installer", "Installers"),
                  ], id: \.0
                ) { Text($0.1).tag($0.0) }
              }.labelsHidden()
            case "size":
              TextField("100", text: $draft.value).frame(width: 80)
              Text("MB")
            default:
              TextField(draft.by == "site" ? "figma.com" : "invoice", text: $draft.value)
            }
          }
        }
        GridRow {
          Text("go to").foregroundStyle(.secondary)
          HStack(spacing: 8) {
            Image(nsImage: NSWorkspace.shared.icon(for: .folder)).resizable()
              .frame(width: 20, height: 20)
            TextField("Folder in Downloads", text: $draft.folder)
            Button("Choose") { choose() }.buttonStyle(Raised())
          }
        }
      }.textFieldStyle(.roundedBorder)
      if !draft.value.isEmpty {
        Text(fits.isEmpty ? "No files fit right now" : "\(plural(fits.count, "file")) fit right now")
          .font(.callout.weight(.medium)).foregroundStyle(.secondary)
        VStack(spacing: 0) {
          ForEach(fits.prefix(4)) { row in
            Divider()
            HStack(spacing: 10) {
              FileIcon(path: row.path, side: 20)
              Text(row.name).lineLimit(1).truncationMode(.middle)
              Spacer()
              if let date = row.date {
                Text(date.formatted(.dateTime.day().month(.wide))).foregroundStyle(.secondary)
              }
            }.padding(.vertical, 7)
          }
        }
      }
      if !problem.isEmpty { Text(problem).foregroundStyle(.red) }
      HStack(spacing: 10) {
        if !draft.rule.isEmpty {
          Button("Delete Rule") { change(["op": "remove", "id": draft.rule]) }
        }
        Spacer()
        Button("Cancel", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
        Button("Save") {
          change([
            "op": "add", "id": draft.rule, "by": draft.by, "value": draft.value,
            "folder": draft.folder,
          ])
        }.keyboardShortcut(.defaultAction)
          .disabled(draft.value.isEmpty || draft.folder.isEmpty || working)
      }.controlSize(.large)
    }
    .padding(22).frame(width: 440)
    .onChange(of: draft.by) { by in draft.value = by == "kind" ? "PDF" : by == "size" ? "100" : "" }
    .task(id: draft.by + "\n" + draft.value) {
      // Wait until you stop typing.
      try? await Task.sleep(nanoseconds: 350_000_000)
      guard !Task.isCancelled else { return }
      let request = Request("rule", ["op": "try", "by": draft.by, "value": draft.value])
      let found = (try? await Engine.report(request).rows) ?? []
      if !Task.isCancelled { fits = found }
    }
  }

  private func choose() {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = true
    panel.canChooseFiles = false
    panel.canCreateDirectories = true
    let downloads = NSHomeDirectory() + "/Downloads"
    panel.directoryURL = URL(fileURLWithPath: downloads)
    guard panel.runModal() == .OK, let path = panel.url?.path else { return }
    draft.folder =
      path.hasPrefix(downloads + "/") ? String(path.dropFirst(downloads.count + 1)) : path
  }

  private func change(_ values: [String: Any]) {
    working = true
    Task {
      do {
        try await Engine.change(Request("rule", values))
        saved()
        dismiss()
      } catch { problem = error.localizedDescription }
      working = false
    }
  }
}

/// Downloads as it was on a day: everything sorted since goes back.
private struct RollbackSheet: View {
  let list: ListModel
  @State private var back = 1.0  // days ago
  @Environment(\.dismiss) private var dismiss

  var body: some View {
    let calendar = Calendar.current
    let today = calendar.startOfDay(for: Date())
    let dated = list.rows.filter { $0.when > 0 }
    let first = dated.compactMap(\.date).min() ?? today
    let span = min(
      60, max(2, (calendar.dateComponents([.day], from: calendar.startOfDay(for: first), to: today).day ?? 0) + 1))
    let day = calendar.date(byAdding: .day, value: -Int(back), to: today) ?? today
    // "As it was on the 20th" is the end of the 20th.
    let end = calendar.date(byAdding: .day, value: 1, to: day) ?? today
    let after = dated.filter { ($0.date ?? .distantPast) >= end }
    let go = after.filter(\.canSelect)
    let counts = Dictionary(grouping: dated) { row in
      calendar.dateComponents(
        [.day], from: calendar.startOfDay(for: row.date ?? today), to: today
      ).day ?? 0
    }.mapValues(\.count)
    let peak = Double(counts.values.max() ?? 1)
    VStack(alignment: .leading, spacing: 14) {
      VStack(alignment: .leading, spacing: 3) {
        Text("Downloads as it was on \(day.formatted(.dateTime.day().month(.wide)))")
          .font(.title3.weight(.semibold)).monospacedDigit()
        Text("Drag to choose the day").foregroundStyle(.secondary)
      }
      VStack(spacing: 4) {
        HStack(alignment: .bottom, spacing: 3) {
          ForEach((0..<span).reversed(), id: \.self) { ago in
            RoundedRectangle(cornerRadius: 2.5)
              .fill(Double(ago) < back ? Color.accentColor : Color.primary.opacity(0.25))
              .frame(height: 3 + 54 * Double(counts[ago] ?? 0) / peak)
          }
        }.frame(height: 58, alignment: .bottom).padding(.horizontal, 8)
        Slider(
          value: Binding(
            get: { Double(span) - back }, set: { back = Double(span) - $0.rounded() }),
          in: 0...Double(span - 1)
        ).accessibilityLabel("Day").accessibilityValue(day.formatted(date: .long, time: .omitted))
        HStack {
          Text(
            (calendar.date(byAdding: .day, value: -span, to: today) ?? first)
              .formatted(.dateTime.day().month(.wide)))
          Spacer()
          Text("Yesterday")
        }.font(.callout).foregroundStyle(.secondary)
      }
      VStack(spacing: 0) {
        count("arrow.uturn.backward", "Go back to where they were", go.count)
        if after.count > go.count {
          Divider()
          count("checkmark", "Stay, because you’ve moved them since", after.count - go.count)
        }
      }
      HStack(spacing: 10) {
        Text("Nothing is deleted").foregroundStyle(.secondary)
        Spacer()
        Button("Cancel", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
        Button("Go Back") {
          list.apply(go)
          dismiss()
        }.keyboardShortcut(.defaultAction).disabled(go.isEmpty)
      }.controlSize(.large)
    }.padding(22).frame(width: 440)
  }

  private func count(_ symbol: String, _ title: String, _ count: Int) -> some View {
    HStack(spacing: 10) {
      Image(systemName: symbol).foregroundStyle(Color.accentColor).frame(width: 18)
      Text(title)
      Spacer()
      Text(plural(count, "file")).fontWeight(.semibold).monospacedDigit()
    }.padding(.vertical, 9)
  }
}
