import Charts
import SwiftUI

struct HistoryScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @ObservedObject var trash: ListModel
  @State private var show = Show.all
  @State private var chosen = ""
  @Environment(\.room) private var room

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
  static let back: Set<String> = ["restored", "undone", "expanded", "plain"]

  /// "Homebrew" for its command, and an app's name for its cache.
  @MainActor static func name(_ row: Finding) -> String {
    guard row.step == "ran" else { return Icons.title(row) }
    return ToolsScreen.names[row.name.split(separator: " ").first.map(String.init) ?? ""] ?? row.name
  }

  /// One clean-up: everything done with one click.
  struct Run: Identifiable {
    let id: String
    let date: Date
    let rows: [Finding]
    var saved: Int64 { rows.reduce(0) { HistoryScreen.back.contains($1.step) ? $0 : $0 + $1.size } }
    /// What most of it was, by size.
    var step: String {
      var weight: [String: Int64] = [:]
      for row in rows { weight[row.step, default: 0] += row.size + 1 }
      return weight.max { $0.value < $1.value }?.key ?? ""
    }
    var able: [Finding] { rows.filter(\.canSelect) }
    @MainActor var title: String {
      let big = rows.max { $0.size < $1.size } ?? rows[0]
      let name = HistoryScreen.name(big)
      return rows.count == 1 ? name : "\(name) and \((rows.count - 1).formatted()) more"
    }
  }

  private var runs: [Run] {
    if show == .archived {
      return list.rows.filter { $0.mode == "restore" && list.matches($0) }.map {
        Run(id: $0.id, date: $0.date ?? .distantPast, rows: [$0])
      }
    }
    let rows = list.rows.filter {
      $0.mode == "history" && list.matches($0) && (show == .all || $0.canSelect)
    }
    return Dictionary(grouping: rows, by: \.tag).map { id, rows in
      Run(
        id: id, date: rows.compactMap(\.date).min() ?? .distantPast,
        rows: rows.sorted { $0.size > $1.size })
    }.sorted { $0.date > $1.date }
  }

  var body: some View {
    let runs = runs
    let current = runs.first { $0.id == chosen } ?? runs.first
    Filled(
      list: list, scanning: "Reading your history",
      empty: Nothing(
        symbol: "clock", title: "Nothing here yet",
        note: "Everything Epura cleans is listed here, with a way back.")
    ) {
      VStack(spacing: 0) {
        if !list.problem.isEmpty {
          Banner(title: "That didn’t work", note: list.problem) {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
          }.padding(.horizontal, Room.edge).padding(.bottom, 10)
        }
        if show != .archived && list.query.isEmpty { summary }
        Divider()
        if runs.isEmpty {
          Nothing(
            symbol: "clock",
            title: !list.query.isEmpty
              ? "Nothing called “\(list.query)”"
              : show == .archived ? "No archived projects" : "Nothing in the Trash to put back")
        } else {
          HStack(spacing: 0) {
            past(runs, current).frame(width: min(400, max(282, room.width * 0.4)))
            Divider()
            if let current { contents(current).id(current.id) }
          }
        }
      }
    }
    .overlay(alignment: .bottom) { bin }
    .toolbar {
      Checking(list: list)
      ToolbarItem {
        Picker("Show", selection: $show) {
          ForEach(Show.allCases, id: \.self) { Text($0.rawValue).tag($0) }
        }.pickerStyle(.segmented)
      }
    }
    .onAppear { trash.load() }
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
    return HStack(alignment: .bottom, spacing: 32) {
      VStack(alignment: .leading, spacing: 12) {
        VStack(alignment: .leading, spacing: 1) {
          Rolling(text: size(saved), value: Double(saved)).font(.system(size: 28, weight: .bold))
          if let first = all.compactMap(\.date).min() {
            Text("saved since \(first.formatted(.dateTime.day().month(.wide)))")
              .foregroundStyle(.secondary)
          }
        }
        VStack(spacing: 5) {
          ForEach(totals, id: \.0) { name, key, bytes in
            HStack(spacing: 8) {
              Swatch(color: Self.events[key]!.1)
              Text(name)
              Spacer()
              Text(size(bytes)).foregroundStyle(.secondary).monospacedDigit()
            }
          }
          if waiting > 0 {
            HStack(spacing: 8) {
              Swatch(color: .kept)
              Text("Still in the Trash")
              Spacer()
              Text(size(waiting)).foregroundStyle(.secondary).monospacedDigit()
            }.help("Not counted above: it takes up space until you empty the Trash")
          }
        }.font(.callout)
      }.frame(width: 236)
      // Without anything saved there's nothing to draw but the dates.
      if saved > 0 { weeks(done).frame(height: 150) } else { Spacer() }
    }.padding(.horizontal, Room.edge).padding(.top, 8).padding(.bottom, 16)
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

  // MARK: Each clean-up

  private func past(_ runs: [Run], _ current: Run?) -> some View {
    let days = Dictionary(grouping: runs) { Calendar.current.startOfDay(for: $0.date) }
      .sorted { $0.key > $1.key }
    return ScrollView {
      LazyVStack(alignment: .leading, spacing: 2) {
        ForEach(days, id: \.key) { day, runs in
          if show != .archived {
            Text(Day.name(day)).font(.callout.weight(.medium)).foregroundStyle(.secondary)
              .padding(.horizontal, 12).padding(.top, 12).padding(.bottom, 3)
          }
          ForEach(runs) { run in
            RunRow(run: run, chosen: run.id == current?.id, archived: show == .archived) {
              chosen = run.id
            }
          }
        }
      }.padding(.horizontal, 12).padding(.top, 4).padding(.bottom, 96)
    }
  }

  private func contents(_ run: Run) -> some View {
    let able = run.able
    return ScrollView {
      LazyVStack(alignment: .leading, spacing: 0) {
        HStack(spacing: 14) {
          RowIcon(path: run.rows[0].path, side: 44)
          VStack(alignment: .leading, spacing: 2) {
            Text(run.title).font(.title3.weight(.semibold)).lineLimit(2)
            Text(
              show == .archived
                ? "Restores it from the Trash, or from Git"
                : able.isEmpty ? Self.events[run.step]?.0 ?? "" : "Still in the Trash"
            ).foregroundStyle(.secondary)
          }
          Spacer()
          if able.count > 1 {
            Button("Put Back All \(able.count)") { list.apply(able) }.buttonStyle(Raised())
              .disabled(list.isMoving(able))
          }
        }.padding(.horizontal, 14).padding(.vertical, 18)
        ForEach(run.rows) { row in
          Divider().padding(.horizontal, 14)
          Row(
            row: row, list: list,
            style: RowStyle(
              title: { Self.name($0) },
              note: { row in
                if row.step == "ran" { return row.name }
                let done = Self.events[row.step]?.0 ?? ""
                let place = row.path.hasPrefix("/")
                  ? "From " + short((row.path as NSString).deletingLastPathComponent) : ""
                return Self.back.contains(row.step) || place.isEmpty ? done : place
              }), ticks: false, press: {}
          ) {
            if row.canSelect {
              Button(row.mode == "restore" ? "Restore" : "Put Back") { list.apply([row]) }
                .buttonStyle(Raised()).disabled(list.isMoving([row]))
            }
          }
        }
      }.padding(.horizontal, 10).padding(.bottom, 96)
    }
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

private struct RunRow: View {
  let run: HistoryScreen.Run
  let chosen: Bool
  let archived: Bool
  let open: () -> Void
  @State private var over = false
  var body: some View {
    let event = HistoryScreen.events[run.step]
    HStack(spacing: 10) {
      RowIcon(path: run.rows[0].path, side: 26)
      VStack(alignment: .leading, spacing: 2) {
        // How many more there were is in the line below.
        Text(HistoryScreen.name(run.rows.max { $0.size < $1.size } ?? run.rows[0]))
          .fontWeight(.medium).truncationMode(.middle)
        if archived {
          Text(short(run.rows[0].path)).foregroundStyle(.secondary).font(.callout)
        } else {
          HStack(spacing: 6) {
            RoundedRectangle(cornerRadius: 2).fill(event?.1 ?? .kept).frame(width: 8, height: 8)
            // Where both don't fit, the color still says what happened.
            let items = run.rows.count > 1 ? plural(run.rows.count, "item") : ""
            let done = event?.0 ?? run.step
            ViewThatFits(in: .horizontal) {
              Text(items.isEmpty ? done : done + ", " + items)
              Text(items.isEmpty ? done : items)
            }.foregroundStyle(.secondary)
          }.font(.callout)
        }
      }.lineLimit(1)
      Spacer(minLength: 6)
      VStack(alignment: .trailing, spacing: 2) {
        Text(run.saved > 0 ? size(run.saved) : " ").fontWeight(.semibold)
        if !archived {
          Text(run.date.formatted(date: .omitted, time: .shortened)).font(.callout)
            .foregroundStyle(.secondary)
        }
      }.monospacedDigit().fixedSize()
    }
    .padding(.horizontal, 12).padding(.vertical, 8)
    .background(
      chosen ? Color.primary.opacity(0.13) : over ? Color.primary.opacity(0.05) : .clear,
      in: RoundedRectangle(cornerRadius: 9)
    )
    .contentShape(Rectangle()).onHover { over = $0 }.onTapGesture(perform: open)
    .accessibilityElement(children: .combine).accessibilityAddTraits(chosen ? .isSelected : [])
    .accessibilityAction(named: "Open", open)
  }
}
