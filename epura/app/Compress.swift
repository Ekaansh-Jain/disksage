import SwiftUI

struct CompressScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var list: ListModel
  @ObservedObject var history: ListModel
  @State private var confirming: [Finding] = []
  @State private var expanding: Finding?
  @State private var all = false

  /// Compressed by Epura and not stored the normal way again since.
  private var already: [Finding] {
    var seen: Set<String> = []
    return history.rows.filter { $0.mode == "history" && ["compressed", "expanded"].contains($0.step) }
      .sorted { $0.when > $1.when }
      .filter { seen.insert($0.path).inserted && $0.step == "compressed" }
      // A tool that's gone since can't be stored any other way.
      .filter { FileManager.default.fileExists(atPath: $0.path) }
  }

  var body: some View {
    let rows = list.rows.filter(list.matches)
    let places = rows.filter { $0.mode == "compress" && $0.canSelect }.sorted { $0.size > $1.size }
    let copies = rows.filter { $0.mode == "packages" }
    let small = rows.filter { $0.mode == "compress" && !$0.canSelect }
    let peak = Double(places.map(\.part).max() ?? 1)
    let names = Dictionary(grouping: rows, by: \.name)
    Filled(
      list: list, scanning: "Testing how small things can get",
      empty: Nothing(
        symbol: "checkmark.circle", title: "Nothing to compress",
        note: "Your tools and apps already take as little space as they can.")
    ) {
      Page {
        if !list.problem.isEmpty {
          Banner(title: "That didn’t work", note: list.problem) {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
          }
        }
        if !list.root.isEmpty {
          Banner(title: "Only looking in " + short(list.root), button: "Show Everything") {
            list.look(in: "")
          } icon: {
            RowIcon(path: list.root)
          }
        }
        total(places)
        if !places.isEmpty {
          VStack(spacing: 0) {
            ForEach(places) { row in
              if row.id != places.first?.id { Divider().padding(.horizontal, 14) }
              Row(
                row: row, list: list,
                style: RowStyle(
                  note: { row in
                    // "Skipping Firefox" matters; its measured size is in the bar.
                    return Self.skips(row.detail) ?? ((names[row.name]?.count ?? 0) > 1 ? short(row.path) : "")
                  }, amount: { _ in "" }, lead: 210), press: { list.toggle([row.id], !list.chosen.contains(row.id)) }
              ) {
                Shrink(before: row.part, after: row.part - row.size, peak: peak)
                  .frame(maxWidth: .infinity).frame(height: 12)
                Text("\(size(row.part)) to \(size(row.part - row.size))")
                  .foregroundStyle(.secondary).monospacedDigit().lineLimit(1)
                  .frame(width: 140, alignment: .trailing)
                Text("−" + size(row.size)).fontWeight(.semibold).foregroundStyle(Color.safe)
                  .monospacedDigit().frame(width: 78, alignment: .trailing)
              }
            }
          }.card()
        }
        if !copies.isEmpty { packages(copies) }
        if !already.isEmpty { done }
        if !small.isEmpty {
          DisclosureGroup("Already as small as they get", isExpanded: $all) {
            VStack(spacing: 0) {
              ForEach(small) { row in
                Row(row: row, list: list, style: RowStyle(amount: { size($0.part) }), ticks: false)
              }
            }.padding(.top, 6)
          }.foregroundStyle(.secondary)
        }
      }
    }
    .overlay(alignment: .bottom) {
      ActionBar(list: list, noun: "place", verb: "Compress", suffix: " back") { confirming = $0 }
    }
    .toolbar {
      Checking(list: list)
      ToolbarItem { Button("Choose Folder") { choose() } }
    }
    .asks($confirming) { items in
      Confirm(
        items: items,
        title: "Make \(size(items.reduce(Int64(0)) { $0 + $1.size })) of room?",
        button: "Compress",
        note: "Every file stays and opens the same way. Time Machine backs these up again."
      ) { items, _ in list.apply(items) }
    }
    .sheet(item: $expanding) { row in
      Confirm(
        items: [row], title: "Store \(row.name) the normal way again?", button: "Make Normal Again",
        note: "It takes up its full size again."
      ) { _, _ in app.expand(row.path) }
    }
    .onAppear { history.appear() }
  }

  /// One or two open apps by name. More don't fit, and it's their number that counts.
  static func skips(_ detail: String) -> String? {
    guard let start = detail.range(of: "Skipping ")?.upperBound else { return nil }
    let names = detail[start...].replacingOccurrences(of: " (open now)", with: "")
      .components(separatedBy: ", ")
    return names.count > 1 ? "Skips \(names.count) open apps" : "Skips \(names[0]): open now"
  }

  private func choose() {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = true
    panel.canChooseFiles = false
    panel.message = "Choose a tool’s or an app’s folder to compress"
    guard panel.runModal() == .OK, let url = panel.url else { return }
    list.look(in: url.path)
  }

  private func total(_ places: [Finding]) -> some View {
    let before = places.reduce(Int64(0)) { $0 + max($1.part, $1.size) }
    let saved = places.reduce(Int64(0)) { $0 + $1.size }
    return VStack(alignment: .leading, spacing: 12) {
      HStack(alignment: .lastTextBaseline) {
        VStack(alignment: .leading, spacing: 2) {
          Text(
            saved > 0
              ? "\(size(before)) becomes \(size(before - saved))" : "Everything is already small"
          ).font(.system(size: 26, weight: .bold)).monospacedDigit()
          Text("Every file stays and opens the same way.").foregroundStyle(.secondary)
        }
        Spacer()
        if saved > 0 {
          Text(size(saved) + " back").font(.title2.weight(.bold)).foregroundStyle(Color.safe)
        }
      }
      if saved > 0 {
        Shrink(before: before, after: before - saved, peak: Double(before)).frame(height: 32)
      }
    }
  }

  private func packages(_ copies: [Finding]) -> some View {
    let able = copies.filter(\.canSelect)
    let homes = Set(copies.map { ($0.path as NSString).deletingLastPathComponent })
    return VStack(alignment: .leading, spacing: 10) {
      Title("Packages stored more than once")
      HStack(spacing: 12) {
        Check(ids: able.map(\.id), list: list, label: "All packages stored more than once")
        RowIcon(path: "/usr", side: 26)
        VStack(alignment: .leading, spacing: 2) {
          Text("\(plural(copies.count, "file")) in \(plural(homes.count, "folder"))")
          Text("They share one copy, and each project still works").font(.callout)
            .foregroundStyle(.secondary)
        }
        Spacer()
        Text("−" + size(able.reduce(0) { $0 + $1.size })).fontWeight(.semibold)
          .foregroundStyle(Color.safe).monospacedDigit()
      }.padding(14).card()
    }
  }

  private var done: some View {
    VStack(alignment: .leading, spacing: 10) {
      Title("Compressed already")
      VStack(spacing: 0) {
        ForEach(already) { row in
          if row.id != already.first?.id { Divider().padding(.horizontal, 14) }
          Row(
            row: row, list: history,
            style: RowStyle(
              title: { row in
                // Before the two Applications folders had names of their own.
                already.filter { $0.name == row.name }.count > 1
                  ? "\(row.name) in \(short(row.path))" : row.name
              },
              note: { "Saves \(size($0.size)) since " + ($0.date?.formatted(.dateTime.day().month(.wide)) ?? "") },
              amount: { _ in "" }), ticks: false, press: {}
          ) {
            Button("Make Normal Again") { expanding = row }.buttonStyle(Raised())
              .disabled(app.expanding.contains(row.path) || list.applying)
          }
        }
      }.card()
    }
  }
}

/// How much is left after compressing, and the room it gives back, hatched.
struct Shrink: View {
  let before, after: Int64
  let peak: Double
  var body: some View {
    GeometryReader { geo in
      let whole = max(6, geo.size.width * Double(before) / max(peak, 1))
      let radius = min(geo.size.height / 3, 8)
      ZStack(alignment: .leading) {
        Canvas { context, size in
          var line = Path()
          for x in stride(from: -size.height, to: size.width, by: 7) {
            line.move(to: CGPoint(x: x, y: size.height))
            line.addLine(to: CGPoint(x: x + size.height, y: 0))
          }
          context.stroke(line, with: .color(.safe.opacity(0.55)), lineWidth: 1.5)
        }
        Rectangle().fill(Color.safe).frame(width: whole * Double(after) / Double(max(before, 1)))
      }
      .frame(width: whole).clipShape(RoundedRectangle(cornerRadius: radius))
      .overlay(RoundedRectangle(cornerRadius: radius).strokeBorder(Color.safe.opacity(0.7)))
    }
    .accessibilityLabel("\(size(before)) becomes \(size(after))")
  }
}
