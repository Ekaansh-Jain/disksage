import QuickLookThumbnailing
import SwiftUI

struct DownloadsScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @ObservedObject var sorting: ListModel
  @ObservedObject var moves: ListModel
  var body: some View {
    let info = SortingInfo.read(sorting.summaries["sorting"])
    let spare = list.rows.filter { $0.safe && $0.canSelect }.reduce(Int64(0)) { $0 + $1.size }
    VStack(spacing: 0) {
      HStack(spacing: 12) {
        door(
          true, "Sort Into Folders", "folder.fill",
          info.map { $0.waiting > 0 ? "\(plural($0.waiting, "file")) to sort" : "All sorted" }
            ?? "Looking")
        door(
          false, "Clear Out", "trash.fill",
          spare > 0 ? "\(size(spare)) you don’t need" : "Move files to the Trash")
      }
      .frame(maxWidth: 1240).padding(.horizontal, Room.edge).padding(.top, 14)
      .padding(.bottom, 12)
      if app.sortingShown {
        SortingView(list: sorting, moves: moves)
      } else {
        FilesView(list: list)
      }
    }
  }

  private func door(_ sorts: Bool, _ title: String, _ symbol: String, _ note: String) -> some View {
    let chosen = app.sortingShown == sorts
    return Button {
      withAnimation(.settle) { app.sortingShown = sorts }
    } label: {
      HStack(spacing: 14) {
        Image(systemName: symbol).font(.title2).frame(width: 30)
          .foregroundStyle(chosen ? AnyShapeStyle(Color.accentColor) : AnyShapeStyle(.secondary))
        VStack(alignment: .leading, spacing: 2) {
          Text(title).font(.title3.weight(.semibold))
          Text(note).foregroundStyle(.secondary).monospacedDigit()
        }.lineLimit(1)
        Spacer(minLength: 0)
      }
      .padding(.horizontal, 18).padding(.vertical, 14)
      .background(
        chosen ? Color.accentColor.opacity(0.24) : .card,
        in: RoundedRectangle(cornerRadius: 14, style: .continuous)
      )
      .overlay(
        RoundedRectangle(cornerRadius: 14, style: .continuous)
          .strokeBorder(chosen ? Color.accentColor : .edge, lineWidth: chosen ? 1.5 : 1)
      ).contentShape(Rectangle())
    }.buttonStyle(.plain).accessibilityAddTraits(chosen ? .isSelected : [])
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

  private static let older = "Older downloads"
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
    let past = plain.filter { ($0.date ?? Date()) < old }
    let first = [
      pile("Extra copies", true, rows.filter { $0.tag == "copy" }),
      pile("Used installers", true, rows.filter { $0.tag == "installed" }),
      pile("Unfinished", true, rows.filter { $0.tag == "partial" }),
      pile("Not opened", true, past.filter { $0.step == "opened" }),
      // macOS has no record of opening these, which isn't the same as never.
      pile(Self.older, false, past.filter { $0.step != "opened" }),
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
        tiles("From before", .look, piles.filter { $0.id == Self.older }, open)
        tiles(
          "From the last 3 months", .secondary,
          piles.filter { !$0.spare && $0.id != Self.older }, open)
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
      Title(
        pile.id == "Not opened"
          ? "Not opened in 3 months"
          : pile.id == Self.older ? "Downloaded over 3 months ago" : pile.id,
        note: pile.id == Self.older ? "macOS didn’t note if you’ve opened them" : ""
      ) {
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
      if row.canSelect {
        // On a base of its own: over a white page the box alone can't be seen.
        Check(ids: [row.id], list: list, label: row.name).padding(3)
          .background(Color.page, in: RoundedRectangle(cornerRadius: 7, style: .continuous))
          .overlay(
            RoundedRectangle(cornerRadius: 7, style: .continuous)
              .strokeBorder(Color.primary.opacity(0.4))
          ).padding(7)
      }
    }
    .opacity(list.moving.contains(row.id) ? 0.45 : 1).contentShape(Rectangle())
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
    let next: Int  // files that would go there now
    let names: [String]
    var id: String { folder }
  }
  let spots: [Spot]
  let site: String
  let count, loose, waiting, arriving, folders: Int
  let settings: Care.Settings
  let problems: [String: String]

  static func read(_ text: String?) -> SortingInfo? {
    text.flatMap { try? JSONDecoder().decode(SortingInfo.self, from: Data($0.utf8)) }
  }
}

private struct SortingView: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @ObservedObject var moves: ListModel
  @State private var editing: Draft?
  @State private var peek = ""  // the folder whose files are shown
  @State private var everyFolder = false
  @State private var rolling = false
  @State private var problem = ""
  @State private var few = true

  private static let kinds = [
    "PDF": "PDF files", "Document": "Word and text", "Slides": "Presentations",
    "Spreadsheet": "Excel and CSV", "Image": "JPG and PNG", "Video": "MP4 and MOV",
    "Audio": "MP3 and WAV", "Archive": "ZIP and RAR", "Installer": "DMG and PKG",
    "Web page": "HTML and links", "Code": "Scripts, LaTeX", "Book": "EPUB, Kindle",
    "Font": "TTF and OTF", "File": "Everything else",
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
          let trouble = [problem, list.problem, moves.problem, info.problems["sort"] ?? "", info.problems["run"] ?? ""]
            .first { !$0.isEmpty }
          if let trouble {
            Banner(title: "Sorting needs your help", note: trouble, button: "Open Settings") {
              openPrivacy("FilesAndFolders")
            } icon: {
              Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
            }
          }
          VStack(spacing: 0) {
            now(info)
            Divider().padding(.horizontal, 20)
            automatic(info.settings)
          }.card()
          if !info.site.isEmpty { suggestion(info) }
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
    .overlay(alignment: .bottom) {
      if moves.outcome != nil && !list.applying {
        Done(list: moves, undo: last.isEmpty ? nil : { undo() }).padding(.bottom, 18)
      } else {
        ActionBar(list: list, items: [], verb: "") { _ in }
      }
    }
    .toolbar { Checking(list: list) }
    .sheet(item: $editing) { draft in
      RuleSheet(draft: draft) {
        list.load()
        moves.load()
      }
    }
    .sheet(isPresented: $rolling) { RollbackSheet(list: list) }
    .onAppear {
      list.appear()
      moves.appear()
    }
  }

  /// The files sorted by hand together last time.
  private var last: [Finding] {
    let hand = list.rows.filter { $0.step == "hand" && $0.canSelect && !$0.tag.isEmpty }
    return hand.first.map { first in hand.filter { $0.tag == first.tag } } ?? []
  }

  private func undo() {
    let last = last
    moves.outcome = nil
    list.apply(last)
  }

  /// What's loose, and the one button that deals with it.
  @ViewBuilder private func now(_ info: SortingInfo) -> some View {
    let ready = moves.rows.count
    let into = Set(moves.rows.map(\.group)).count
    HStack(spacing: 16) {
      if moves.applying {
        VStack(alignment: .leading, spacing: 8) {
          Text("Sorting your files").font(.title2.weight(.bold))
          SwiftUI.ProgressView(
            value: Double(moves.progress.done ?? 0), total: Double(max(1, moves.progress.of ?? 1))
          ).progressViewStyle(.linear)
        }
      } else if moves.first {
        VStack(alignment: .leading, spacing: 8) {
          Text(info.waiting > 0 ? "\(plural(info.waiting, "file")) to sort" : "Looking at your files")
            .font(.title.weight(.bold)).monospacedDigit()
          SwiftUI.ProgressView().progressViewStyle(.linear).frame(maxWidth: 260)
        }
        Spacer()
      } else if ready > 0 {
        VStack(alignment: .leading, spacing: 4) {
          Text("\(plural(ready, "file")) to sort").font(.title.weight(.bold)).monospacedDigit()
          Text("Into \(plural(into, "folder")) in Downloads. Nothing is deleted.")
            .foregroundStyle(.secondary)
        }
        Spacer()
        Button {
          moves.apply(moves.rows)
        } label: {
          Text("Sort \(plural(ready, "File"))").font(.title3.weight(.semibold)).monospacedDigit()
            .padding(.horizontal, 22).padding(.vertical, 11)
            .foregroundStyle(.white).background(Color.accentColor, in: Capsule())
        }.buttonStyle(.plain).keyboardShortcut(.return, modifiers: .command)
      } else {
        Image(systemName: "checkmark.circle.fill").font(.largeTitle).foregroundStyle(Color.safe)
        VStack(alignment: .leading, spacing: 4) {
          Text(info.loose > 0 ? "Nothing to sort right now" : "Everything is sorted")
            .font(.title2.weight(.bold))
          Text(waiting(info)).foregroundStyle(.secondary)
        }
        Spacer()
      }
    }.padding(20)
  }

  /// Why something is still loose: it never says "all done" over files you can see.
  private func waiting(_ info: SortingInfo) -> String {
    let kept = info.loose - info.arriving - info.waiting
    return [
      info.arriving > 0 ? "\(plural(info.arriving, "file")) still arriving" : "",
      kept > 0 ? "\(plural(kept, "file")) you turned off" : "",
      info.folders > 0 ? "\(plural(info.folders, "folder")) of your own stay as they are" : "",
    ].filter { !$0.isEmpty }.joined(separator: ", ")
  }

  private func suggestion(_ info: SortingInfo) -> some View {
    HStack(spacing: 12) {
      Image(nsImage: NSWorkspace.shared.icon(for: .folder)).resizable().frame(width: 28, height: 28)
      Text("\(plural(info.count, "file")) came from \(info.site)").fontWeight(.medium)
      Spacer()
      Button("No Thanks") { rule(["op": "no thanks", "value": info.site]) }.buttonStyle(.link)
      Button("Give Them a Folder") { editing = Draft(site: info.site) }.buttonStyle(Raised())
    }.padding(.horizontal, 20).padding(.vertical, 12).card()
  }

  private func automatic(_ settings: Care.Settings) -> some View {
    HStack(spacing: 14) {
      VStack(alignment: .leading, spacing: 2) {
        Text("Keep it sorted for me").fontWeight(.semibold)
        Text("New downloads go to their folder by themselves").font(.callout)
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
    }.padding(.horizontal, 20).padding(.vertical, 14)
  }

  private func change(_ values: [String: Any]) {
    Task {
      do {
        try await Engine.change(Request("automatic", ["set": values]))
        problem = ""
      } catch { problem = error.localizedDescription }
      list.load()
      moves.load()
    }
  }

  private func rule(_ values: [String: Any]) {
    Task {
      do {
        try await Engine.change(Request("rule", values))
        problem = ""
      } catch { problem = error.localizedDescription }
      list.load()
      moves.load()
    }
  }

  private func places(_ info: SortingInfo) -> some View {
    let spots = info.spots.sorted {
      (-$0.next, $0.rules.isEmpty ? 1 : 0, -$0.files, $0.folder)
        < (-$1.next, $1.rules.isEmpty ? 1 : 0, -$1.files, $1.folder)
    }
    let used = spots.filter { $0.next > 0 || $0.files > 0 || $0.off || !$0.rules.isEmpty }
    let shown = everyFolder || used.isEmpty ? spots : used
    return VStack(alignment: .leading, spacing: 10) {
      Title("Where things go") {
        if !used.isEmpty && used.count < spots.count {
          Button(everyFolder ? "Show Fewer" : "Show All \(spots.count)") {
            withAnimation(.settle) { everyFolder.toggle() }
          }.buttonStyle(Raised())
        }
        Button("Add Rule") { editing = Draft() }.buttonStyle(Raised())
      }
      LazyVGrid(columns: [GridItem(.adaptive(minimum: 230), spacing: 10)], spacing: 10) {
        ForEach(shown) { place($0, of: spots.reduce(0) { $0 + $1.rules.count }) }
      }
    }
  }

  private func words(_ spot: SortingInfo.Spot) -> String {
    if spot.off { return "Off: not sorted" }
    return spot.rules.isEmpty
      ? Self.kinds[spot.kind] ?? spot.kind : spot.rules.map(Self.words).joined(separator: ", ")
  }

  /// One folder: click it to see what's about to go in.
  private func place(_ spot: SortingInfo.Spot, of rules: Int) -> some View {
    Button {
      if spot.next > 0 {
        peek = spot.id
      } else if let rule = spot.rules.first {
        editing = Draft(rule)
      } else if spot.files > 0 {
        reveal(spot.path)
      }
    } label: {
      HStack(spacing: 11) {
        Image(nsImage: NSWorkspace.shared.icon(for: .folder)).resizable()
          .frame(width: 34, height: 34).opacity(spot.off ? 0.4 : 1)
        VStack(alignment: .leading, spacing: 1) {
          Text((spot.folder as NSString).lastPathComponent).fontWeight(.medium)
          Text(words(spot)).font(.callout).foregroundStyle(.secondary)
        }
        Spacer(minLength: 4)
        if spot.next > 0 {
          Text("+\(spot.next.formatted())").font(.callout.weight(.semibold)).monospacedDigit()
            .padding(.horizontal, 8).padding(.vertical, 2.5).foregroundStyle(.white)
            .background(Color.accentColor, in: Capsule())
        } else if spot.files > 0 {
          Text(spot.files.formatted()).foregroundStyle(.secondary).monospacedDigit()
        }
      }.lineLimit(1).padding(.horizontal, 13).padding(.vertical, 12).card()
        .contentShape(Rectangle())
    }
    .buttonStyle(.plain).help(spot.folder + "\n" + words(spot))
    .popover(
      isPresented: Binding(get: { peek == spot.id }, set: { if !$0 { peek = "" } }),
      arrowEdge: .bottom
    ) { coming(spot) }
    .contextMenu {
      ForEach(spot.rules) { rule in
        Button("Edit “\(Self.words(rule))”…") { editing = Draft(rule) }
        // Where two rules fit a file, the first one decides.
        if rules > 1 {
          Button("Check “\(Self.words(rule))” First") { self.rule(["op": "first", "id": rule.id]) }
        }
      }
      if !spot.kind.isEmpty {
        Button(spot.off ? "Sort These Again" : "Don’t Sort These") {
          rule(["op": spot.off ? "on" : "off", "value": spot.kind])
        }
      }
      Button("Show in Finder") { reveal(spot.path) }.disabled(spot.files == 0)
    }
  }

  private func coming(_ spot: SortingInfo.Spot) -> some View {
    let root = NSHomeDirectory() + "/Downloads/"
    return VStack(alignment: .leading, spacing: 0) {
      Text("Going to \((spot.folder as NSString).lastPathComponent)").font(.headline)
        .padding(.horizontal, 16).padding(.vertical, 12)
      Divider()
      ScrollView {
        LazyVStack(alignment: .leading, spacing: 0) {
          ForEach(spot.names, id: \.self) { name in
            HStack(spacing: 10) {
              FileIcon(path: root + name, side: 20)
              Text(name).lineLimit(1).truncationMode(.middle)
            }.padding(.vertical, 5)
          }
          if spot.next > spot.names.count {
            Text("and \((spot.next - spot.names.count).formatted()) more")
              .foregroundStyle(.secondary).padding(.vertical, 5)
          }
        }.padding(.horizontal, 16).padding(.vertical, 8).frame(maxWidth: .infinity, alignment: .leading)
      }.frame(height: min(320, CGFloat(spot.names.count) * 30 + 18))
      if !spot.kind.isEmpty {
        Divider()
        Button("Don’t Sort These") {
          peek = ""
          rule(["op": "off", "value": spot.kind])
        }.buttonStyle(Raised()).padding(12)
      }
    }.frame(width: 320)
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
            ? "Every file that’s sorted is listed here, with a way back."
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
                .disabled(list.isMoving(able))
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
                .disabled(!row.canSelect || list.isMoving([row])).opacity(row.canSelect ? 1 : 0)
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
  private static let words: DateFormatter = {
    let words = DateFormatter()
    words.doesRelativeDateFormatting = true
    words.dateStyle = .long
    return words
  }()
  static func name(_ day: Date) -> String { words.string(from: day) }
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
                    ("Web page", "Web pages"), ("Code", "Code"), ("Book", "Books"),
                    ("Font", "Fonts"),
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
