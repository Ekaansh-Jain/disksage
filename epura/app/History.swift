import Charts
import SwiftUI

struct HistoryScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @ObservedObject var trash: ListModel
  @State private var show = Show.all
  @State private var open: Set<String> = []
  @State private var weekly = false

  enum Show: String, CaseIterable {
    case all = "All"
    case back = "Can Come Back"
    case archived = "Archived Projects"
  }

  /// What happened, in words, and the color it has in the chart.
  static let events: [String: (String, Color)] = [
    "trashed": ("Moved to Trash", Kind.apps.color),
    "deleted": ("Deleted", Kind.developer.color),
    "compressed": ("Compressed", Kind.appData.color),
    "cloned": ("Shares one copy", Kind.appData.color),
    "offloaded": ("Kept in iCloud", Kind.appData.color),
    "archived": ("Archived", Color(light: 0x9A45D0, dark: 0xB060E0)),
    "ran": ("Cleaned by the tool", Kind.documents.color),
    "expanded": ("Stored the normal way", .kept), "restored": ("Put back", .kept),
    "undone": ("Put back", .kept), "plain": ("Stored the normal way since", .kept),
  ]
  /// Neighbors in the legend and the stacks, checked for color blindness.
  private static let kinds: [(String, Set<String>, String)] = [
    ("Trashed and emptied", ["trashed"], "trashed"), ("Deleted", ["deleted"], "deleted"),
    ("Compressed or shared", ["compressed", "cloned", "offloaded"], "compressed"),
    ("Archived", ["archived"], "archived"), ("Cleaned by tools", ["ran"], "ran"),
  ]
  static let back = Past.back

  /// "Homebrew" for its command, and an app's name for its cache.
  @MainActor static func name(_ row: Finding) -> String {
    guard row.step == "ran" else { return Icons.title(row) }
    return ToolsScreen.names[row.name.split(separator: " ").first.map(String.init) ?? ""] ?? row.name
  }

  private var runs: [Past] {
    if show == .archived {
      return list.rows.filter { $0.mode == "restore" && list.matches($0) }.map {
        Past(id: $0.id, date: $0.date ?? .distantPast, rows: [$0], downloads: false)
      }
    }
    return Past.gather(
      list.rows.filter {
        $0.mode == "history" && list.matches($0) && (show == .all || $0.canSelect)
      }, home: NSHomeDirectory())
  }

  /// Archived Projects is only a choice for someone who has archived one.
  private var shows: [Show] {
    Show.allCases.filter { $0 != .archived || list.rows.contains { $0.mode == "restore" } }
  }

  var body: some View {
    let days = Dictionary(grouping: runs) { Calendar.current.startOfDay(for: $0.date) }
      .sorted { $0.key > $1.key }
    Filled(
      list: list, scanning: "Reading your history",
      empty: Nothing(
        symbol: "clock", title: "Nothing here yet",
        note: "Everything Epura cleans is listed here, with a way back.")
    ) {
      Page {
        if !list.problem.isEmpty {
          Banner(title: "That didn’t work", note: list.problem) {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
          }
        }
        if list.query.isEmpty { summary }
        if days.isEmpty {
          Nothing(
            symbol: "clock",
            title: !list.query.isEmpty
              ? "Nothing called “\(list.query)”"
              : show == .archived ? "No archived projects" : "Nothing in the Trash to put back"
          ).frame(minHeight: 260)
        }
        ForEach(days, id: \.key) { day, runs in
          VStack(alignment: .leading, spacing: 10) {
            Text(day == Calendar.current.startOfDay(for: .distantPast) ? "Earlier" : Day.name(day))
              .font(.heading).accessibilityAddTraits(.isHeader)
            Rows(runs) { run in
              PastRow(
                run: run, list: list, open: open.contains(run.id) || !list.query.isEmpty,
                archived: show == .archived
              ) {
                withAnimation(.easeOut(duration: 0.18)) {
                  if open.remove(run.id) == nil { open.insert(run.id) }
                }
              }
            }
          }
        }
      }
    }
    .overlay(alignment: .bottom) { bin }
    .toolbar {
      ToolbarItem {
        Picker("Show", selection: $show) {
          ForEach(shows, id: \.self) { Text($0.rawValue).tag($0) }
        }.pickerStyle(.segmented)
      }
    }
    .onAppear { trash.load() }
    .onChange(of: shows) { if !$0.contains(show) { show = .all } }
  }

  // MARK: What was saved

  private struct Slab: Identifiable {
    let week: Date
    let kind: String
    let bytes: Int64
    var id: String { "\(week)\(kind)" }
  }

  private var summary: some View {
    let all = list.rows.filter { $0.mode == "history" && !Self.back.contains($0.step) }
    // What's in the Trash still takes its space: it isn't saved yet.
    let waiting = all.reduce(Int64(0)) { $0 + $1.part }
    let done = all.filter { $0.part == 0 }
    let totals = Self.kinds.map { name, steps, key in
      (name, key, done.filter { steps.contains($0.step) }.reduce(Int64(0)) { $0 + $1.size })
    }.filter { $0.2 > 0 }
    let saved = totals.reduce(Int64(0)) { $0 + $1.2 }
    let since = all.compactMap(\.date).min().map {
      "Since " + $0.formatted(.dateTime.day().month(.wide))
    }
    return Headline(
      saved > 0 ? size(saved) + " saved" : waiting > 0 ? size(waiting) + " in the Trash" : "History",
      note: saved > 0
        ? since ?? "" : waiting > 0 ? "Empty the Trash to get the space back." : "What Epura did, newest first."
    ) {
      if saved > 0 {
        Button("By Week") { weekly = true }.buttonStyle(Raised())
          .popover(isPresented: $weekly, arrowEdge: .bottom) {
            VStack(alignment: .leading, spacing: 18) {
              weeks(done).frame(height: 160)
              VStack(spacing: 7) {
                ForEach(totals, id: \.0) { name, key, bytes in
                  part(name, Self.events[key]!.1, bytes)
                }
                if waiting > 0 {
                  part("Still in the Trash", .kept, waiting)
                    .help("Not counted above: it takes up space until you empty the Trash")
                }
              }
            }.font(.words).padding(22).frame(width: 520)
          }
      }
    }
  }

  private func part(_ name: String, _ color: Color, _ bytes: Int64) -> some View {
    HStack(spacing: 8) {
      Swatch(color: color)
      Text(name)
      Spacer()
      Text(size(bytes)).foregroundStyle(.secondary).monospacedDigit()
    }
  }

  private func weeks(_ done: [Finding]) -> some View {
    let calendar = Calendar.current
    func week(_ date: Date) -> Date { calendar.dateInterval(of: .weekOfYear, for: date)?.start ?? date }
    let last = week(Date())
    let shown = (0..<8).reversed().compactMap {
      calendar.date(byAdding: .weekOfYear, value: -$0, to: last)
    }
    let slabs = Self.kinds.flatMap { name, steps, _ in
      Dictionary(
        grouping: done.filter { steps.contains($0.step) && $0.when > 0 }
      ) { week($0.date ?? last) }
        .filter { shown.contains($0.key) }
        .map { Slab(week: $0.key, kind: name, bytes: $0.value.reduce(0) { $0 + $1.size }) }
    }
    let sums = Dictionary(grouping: slabs, by: \.week).mapValues { $0.reduce(Int64(0)) { $0 + $1.bytes } }
    let words = Dictionary(
      uniqueKeysWithValues: shown.map { ($0, $0.formatted(.dateTime.day().month(.abbreviated))) })
    return Chart {
      ForEach(shown, id: \.self) { week in
        // Keeps an empty week's place on the axis.
        BarMark(x: .value("Week", words[week]!), y: .value("GB", 0))
      }
      ForEach(slabs) { slab in
        BarMark(
          x: .value("Week", words[slab.week]!), y: .value("GB", Double(slab.bytes) / 1e9),
          width: .fixed(30)
        ).foregroundStyle(by: .value("Kind", slab.kind)).cornerRadius(2)
      }
      ForEach(shown.filter { sums[$0] ?? 0 > 50_000_000 }, id: \.self) { week in
        PointMark(x: .value("Week", words[week]!), y: .value("GB", Double(sums[week]!) / 1e9))
          .symbolSize(0)
          .annotation(position: .top, spacing: 3) {
            Text(size(sums[week]!))
              .font(.caption.weight(.semibold)).monospacedDigit()
          }
      }
    }
    .chartForegroundStyleScale(
      domain: Self.kinds.map(\.0), range: Self.kinds.map { Self.events[$0.2]!.1 }
    )
    .chartLegend(.hidden).chartYAxis(.hidden)
    .chartXAxis { AxisMarks { _ in AxisValueLabel() } }
    .accessibilityLabel("Gigabytes saved each week")
  }

  // MARK: The Trash

  private var bin: some View {
    ZStack {
      if list.applying || list.outcome != nil {
        ActionBar(list: list, items: [], verb: "") { _ in }
      } else if trash.applying || trash.outcome != nil {
        ActionBar(list: trash, items: [], verb: "") { _ in }
      } else if let bin = trash.rows.first, bin.size > 0 {
        FloatingBar {
          Image(systemName: "trash").foregroundStyle(.secondary)
          HStack(spacing: 0) {
            Text(size(bin.size)).fontWeight(.semibold).monospacedDigit()
            Text(" in the Trash")
          }
          Button("Empty Trash") { app.askToEmpty() }.buttonStyle(Raised())
        }.padding(.bottom, 18)
      }
    }
  }
}

/// One clean-up in a line. A click opens what was in it, right below.
private struct PastRow: View {
  let run: Past
  @ObservedObject var list: ListModel
  let open: Bool
  let archived: Bool
  let toggle: () -> Void
  @State private var over = false
  @State private var whole = false
  @State private var preview: URL?
  private static let few = 8

  private var single: Bool { run.rows.count == 1 }

  private var note: String {
    let first = run.rows[0]
    if archived { return "Comes back from the Trash or from Git" }
    let done = HistoryScreen.events[run.step]?.0 ?? run.step
    return done + " at " + run.date.formatted(date: .omitted, time: .shortened)
      + (single && first.step == "ran" ? ", with " + first.name : "")
  }

  var body: some View {
    VStack(spacing: 0) {
      HStack(spacing: 12) {
        // A real button, so the keyboard opens it too.
        if single {
          label
        } else {
          Button(action: toggle) { label.contentShape(Rectangle()) }.buttonStyle(.plain)
            .accessibilityHint(open ? "Closes what was in it" : "Shows what was in it")
        }
        let able = run.able
        if !able.isEmpty {
          Button(
            archived ? "Restore" : single ? "Put Back" : able.count == run.rows.count
              ? "Put Back All" : "Put Back \(able.count.formatted())"
          ) { list.apply(able) }.buttonStyle(Raised()).disabled(list.isMoving(able))
        }
        Text(run.saved > 0 ? size(run.saved) : "").fontWeight(.semibold).monospacedDigit()
          .frame(minWidth: 66, alignment: .trailing)
      }
      .inRow().lit(over: over)
      .onHover { over = $0 }
      .onTapGesture { if !single { toggle() } }
      .help(single ? short(run.rows[0].path) : "")
      .contextMenu {
        if single { RowMenu(row: run.rows[0], list: list, ticks: false, preview: $preview) }
      }
      .quickLookPreview($preview)
      .accessibilityElement(children: .contain)
      if open && !single { items }
    }
  }

  private var label: some View {
    HStack(spacing: 12) {
      RowIcon(path: run.downloads && !single ? NSHomeDirectory() + "/Downloads" : run.rows[0].path, side: 26)
      VStack(alignment: .leading, spacing: 2) {
        HStack(spacing: 7) {
          Text(run.title { HistoryScreen.name($0) }).truncationMode(.middle)
          if !single {
            Image(systemName: "chevron.right").font(.caption.weight(.bold))
              .foregroundStyle(.secondary).rotationEffect(.degrees(open ? 90 : 0))
          }
        }
        Text(note).font(.note).foregroundStyle(.secondary)
      }.lineLimit(1)
      Spacer(minLength: 12)
    }
  }

  /// Every item, with its own way back.
  private var items: some View {
    let folders = Set(run.rows.map { ($0.path as NSString).deletingLastPathComponent })
    return LazyVStack(spacing: 0) {
      ForEach(whole ? run.rows : Array(run.rows.prefix(Self.few))) { row in
        Row(
          row: row, list: list,
          style: RowStyle(
            title: { HistoryScreen.name($0) },
            note: { row in
              if row.step == "ran" { return row.name }
              // Said once above, unless this one is different.
              if row.step != run.step { return HistoryScreen.events[row.step]?.0 ?? "" }
              return folders.count > 1 && row.path.hasPrefix("/")
                ? short((row.path as NSString).deletingLastPathComponent) : ""
            }), ticks: false, press: {}
        ) {
          if row.canSelect {
            Button("Put Back") { list.apply([row]) }.buttonStyle(Raised())
              .disabled(list.isMoving([row]))
          }
        }
      }
      if !whole && run.rows.count > Self.few {
        Button("Show All \(run.rows.count.formatted())") { whole = true }.buttonStyle(Raised())
          .padding(.vertical, 10).frame(maxWidth: .infinity, alignment: .leading)
          .padding(.leading, 52)
      }
    }.padding(.leading, 38).padding(.bottom, 8)
  }
}
