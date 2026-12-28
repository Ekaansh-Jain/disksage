import SwiftUI

struct CleanUpScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @State private var confirming: [Finding] = []
  @State private var goal: Double?
  @State private var asking = false
  @State private var group = "Caches"
  @AppStorage(Defaults.ai) private var ai = false
  @AppStorage(Defaults.minimum) private var minimum = 20
  @AppStorage(Defaults.large) private var large = 200
  @AppStorage(Defaults.duplicate) private var duplicate = 50

  static let left = "Left alone"
  private static let unknown = "not in knowledge base"
  private static let others = "Other folders"
  private static let easy = "Safe to remove"
  private static let look = "Check first"
  private static let kept = "Not touched"

  struct About {
    let title, note, part: String
  }
  /// What each group is, in the order they're listed.
  private static let about: KeyValuePairs<String, About> = [
    "Caches": About(title: "Caches", note: "Apps make these again", part: easy),
    "Project build files": About(
      title: "Project build files", note: "Your next build makes them", part: easy),
    "Duplicate files": About(title: "Duplicate files", note: "One copy always stays", part: easy),
    "Old tool versions": About(
      title: "Old tool versions", note: "You can reinstall them", part: easy),
    "App data": About(title: "App data", note: "May hold things you made", part: look),
    "AI models": About(title: "AI models", note: "You’d download them again", part: look),
    "Leftovers from removed apps": About(
      title: "Left by removed apps", note: "May hold saves or settings", part: look),
    others: About(title: "Unknown folders", note: "Epura doesn’t know these", part: look),
    "Also in iCloud": About(title: "Also in iCloud", note: "They stay in iCloud", part: look),
    "Large files": About(title: "Large files", note: "Your own files", part: look),
    left: About(title: left, note: "In use, synced or protected", part: kept),
  ]

  private static func color(_ part: String) -> Color {
    part == easy ? .safe : part == look ? .look : .secondary
  }

  private func headings() -> [Heading] {
    // Build files Epura leaves alone are explained in Venvs & Packages.
    let rows = list.rows.filter {
      list.matches($0) && ($0.canSelect || $0.group != "Project build files")
    }
    let groups = Dictionary(grouping: rows) { $0.canSelect ? $0.group : Self.left }
    return Self.about.compactMap { name, about in
      groups[name].map { rows in
        Heading(
          about.title, id: name, note: about.note, part: about.part,
          rows: rows.sorted { $0.size > $1.size })
      }
    }
  }

  private var style: RowStyle {
    RowStyle(
      note: {
        if !$0.canSelect {
          return sentence($0.blocked == "Protected by epura" ? $0.detail : $0.blocked)
        }
        return $0.mode == "icloud"
          ? "Not used for " + ago($0.date ?? Date()).replacingOccurrences(of: " ago", with: "")
          : sentence($0.detail, after: $0.name)
      },
      actions: { row in
        row.group == "AI models"
          ? [RowAction(id: "See Each Model") { app.go(.models) }] : []
      })
  }

  var body: some View {
    let headings = headings()
    Filled(
      list: list, scanning: "Looking for things to clean up",
      empty: Nothing(symbol: "checkmark.circle", title: "Nothing to clean up"),
      isEmpty: headings.isEmpty
    ) {
      VStack(spacing: 0) {
        if list.query.isEmpty { amount }
        if !list.root.isEmpty { only }
        if !list.problem.isEmpty { trouble }
        if !list.notice.isEmpty { notice }
        Divider()
        WithPane(shows: list.focused != nil) {
          if list.query.isEmpty {
            HStack(spacing: 0) {
              sidebar(headings).frame(width: 268)
              Divider()
              items(headings.first { $0.id == group } ?? headings.first)
            }
          } else {
            found(headings)
          }
        } side: {
          if let row = list.focused { Details(row: row, list: list, style: style) }
        }
      }
    }
    .overlay(alignment: .bottom) {
      ActionBar(list: list, verb: "Clean Up") { confirming = $0 }
    }
    .toolbar { Checking(list: list) }
    .asks($confirming) { items in
      let bytes = items.reduce(Int64(0)) { $0 + $1.size }
      let cloud = items.contains { $0.mode == "icloud" }
      Confirm(
        items: items, title: "Clean up \(size(bytes))?", button: "Clean Up",
        note: "They go to the Trash, so you can put them back."
          + (cloud ? " Files in iCloud only leave this Mac, and download when you open them." : ""),
        allowsDirect: true
      ) { items, direct in list.apply(items, direct: direct) }
    }
    .sheet(isPresented: $asking) { AskSheet { list.load() } }
    .onChange(of: [minimum, large, duplicate]) { _ in list.load() }
  }

  // MARK: The amount

  private var amount: some View {
    let most = Ladder.items(list.rows).reduce(Int64(0)) { $0 + $1.size }
    let picked = list.selectedBytes
    let wanted = goal ?? min(Double(most), Double(picked))
    return HStack(spacing: 16) {
      Text("Make room for").fontWeight(.semibold)
      Slider(
        value: Binding(
          get: { wanted },
          set: { value in
            goal = value
            list.choose(value < 1e8 ? [] : Ladder.pick(Int64(value), from: list.rows))
          }), in: 0...Double(max(1, most)), onEditingChanged: { if !$0 { goal = nil } }
      ).accessibilityLabel("Make room for")
        .help("Ticks what you’d miss least first")
      Rolling(text: size(goal.map { Int64($0) } ?? picked), value: goal ?? Double(picked),
        rolls: goal == nil)
        .font(.title2.weight(.bold)).frame(minWidth: 96, alignment: .trailing)
    }.padding(.horizontal, Room.edge).padding(.top, 6).padding(.bottom, 14)
  }

  private var only: some View {
    HStack(spacing: 10) {
      Image(systemName: "folder").foregroundStyle(Color.accentColor)
      Text("Only looking in " + short(list.root)).lineLimit(1).truncationMode(.middle)
      Spacer()
      Button("Show Whole Disk") {
        list.look(in: "")
      }.buttonStyle(Raised())
    }.padding(.horizontal, Room.edge).padding(.bottom, 12)
  }

  private var trouble: some View {
    Banner(title: "Epura couldn’t finish looking", note: list.problem, button: "Try Again") {
      list.load()
    } icon: {
      Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
    }.padding(.horizontal, Room.edge).padding(.bottom, 12)
  }

  private var notice: some View {
    Banner(title: "AI didn’t answer", note: list.notice, button: "AI Settings") {
      asking = true
    } icon: {
      Image(systemName: "sparkle.magnifyingglass").foregroundStyle(Color.look)
    }.padding(.horizontal, Room.edge).padding(.bottom, 12)
  }

  // MARK: Groups and items

  private func sidebar(_ headings: [Heading]) -> some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 2) {
        ForEach([Self.easy, Self.look, Self.kept], id: \.self) { part in
          let groups = headings.filter { $0.part == part }
          if !groups.isEmpty {
            Text(part).font(.callout.weight(.medium)).foregroundStyle(Self.color(part))
              .padding(.horizontal, 12).padding(.top, 14).padding(.bottom, 4)
            ForEach(groups) { heading in
              GroupRow(
                heading: heading, list: list, chosen: (current(headings)?.id == heading.id),
                asks: heading.id == Self.others && !ai && unknown > 0
              ) {
                group = heading.id
                list.focus = nil
              }
            }
          }
        }
      }.padding(.horizontal, 12).padding(.bottom, 96)
    }
  }

  private func current(_ headings: [Heading]) -> Heading? {
    headings.first { $0.id == group } ?? headings.first
  }

  // "Other folders" also holds ones Epura knows but has no better place for.
  private var unknown: Int {
    list.rows.filter { $0.canSelect && $0.detail == Self.unknown }.count
  }

  @ViewBuilder private func items(_ heading: Heading?) -> some View {
    if let heading {
      ScrollView {
        LazyVStack(alignment: .leading, spacing: 0) {
          Title(heading.title) {
            if heading.id == Self.others {
              Button(ai ? "AI Settings" : "Ask AI What These Are") { asking = true }
                .buttonStyle(Raised())
            } else if heading.id == "AI models" {
              Button("See Each Model") { app.go(.models) }.buttonStyle(Raised())
            } else if heading.id == "Project build files" {
              // The same folders, so nobody counts them twice.
              Button("See by Project") { app.go(.environments) }.buttonStyle(Raised())
            }
          }.padding(.horizontal, 14).padding(.top, 16).padding(.bottom, 8)
          ForEach(heading.rows) { row in
            Divider().padding(.horizontal, 14)
            Row(row: row, list: list, style: style)
          }
        }.padding(.horizontal, 10).padding(.bottom, 96)
      }.id(heading.id)
    }
  }

  private func found(_ headings: [Heading]) -> some View {
    Page {
      ForEach([Self.easy, Self.look, Self.kept], id: \.self) { part in
        let rows = headings.filter { $0.part == part }.flatMap(\.rows)
        if !rows.isEmpty {
          VStack(alignment: .leading, spacing: 10) {
            Title(part)
            VStack(spacing: 0) {
              ForEach(rows) { row in
                if row.id != rows.first?.id { Divider().padding(.horizontal, 14) }
                Row(row: row, list: list, style: style)
              }
            }.card()
          }
        }
      }
    }
  }
}

private struct GroupRow: View {
  let heading: Heading
  @ObservedObject var list: ListModel
  let chosen: Bool
  let asks: Bool
  let open: () -> Void
  @State private var over = false
  var body: some View {
    let able = heading.rows.filter(\.canSelect).map(\.id)
    HStack(spacing: 10) {
      if able.isEmpty {
        Color.clear.frame(width: 16, height: 16)
      } else {
        Check(ids: able, list: list, label: "All of \(heading.title)")
      }
      VStack(alignment: .leading, spacing: 1) {
        HStack(spacing: 6) {
          Text(heading.title).fontWeight(.medium)
          Spacer(minLength: 0)
          Text(size(heading.size)).fontWeight(.semibold).monospacedDigit().fixedSize()
        }
        Text(asks ? "Ask AI what these are" : heading.note).font(.callout)
          .foregroundStyle(asks ? AnyShapeStyle(Color.accentColor) : AnyShapeStyle(.secondary))
      }.lineLimit(1)
    }
    .padding(.horizontal, 12).padding(.vertical, 7)
    .background(
      chosen ? Color.primary.opacity(0.13) : over ? Color.primary.opacity(0.05) : .clear,
      in: RoundedRectangle(cornerRadius: 9)
    )
    .contentShape(Rectangle()).onHover { over = $0 }.onTapGesture(perform: open)
    .accessibilityElement(children: .contain).accessibilityAction(named: "Open", open)
  }
}

/// Setting up the AI from where it's wanted.
struct AskSheet: View {
  let done: () -> Void
  @Environment(\.dismiss) private var dismiss
  @AppStorage(Defaults.ai) private var ai = false
  @State private var before = false
  var body: some View {
    VStack(spacing: 0) {
      VStack(alignment: .leading, spacing: 4) {
        Text("Ask AI what these are").font(.title3.weight(.semibold))
        Text("It says what a folder is for. It never removes anything.")
          .foregroundStyle(.secondary)
      }.frame(maxWidth: .infinity, alignment: .leading).padding([.horizontal, .top], 22)
      AISettings().scrollDisabled(true)
      HStack {
        Spacer()
        Button("Done") {
          dismiss()
          if ai || before { done() }
        }.keyboardShortcut(.defaultAction).controlSize(.large)
      }.padding([.horizontal, .bottom], 22)
    }.frame(width: 480).onAppear { before = ai }
  }
}
