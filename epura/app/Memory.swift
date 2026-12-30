import AppKit
import SwiftUI

/// Memory is counted in units of 1,024, so a 16 GB Mac says 16 GB, as in
/// Activity Monitor. Disk sizes, everywhere else, aren't.
func ram(_ bytes: Int64) -> String {
  let gigabytes = Double(bytes) / 1_073_741_824
  if gigabytes >= 0.9995 {
    return gigabytes.formatted(.number.precision(.fractionLength(0...1))) + " GB"
  }
  return (Double(bytes) / 1_048_576).formatted(.number.precision(.fractionLength(0))) + " MB"
}

/// The whole Mac's memory, as the engine measured it.
struct MemoryInfo: Decodable {
  let total, used, swap: Int64
  let pressure: Int  // 1 normal, 2 tight, 4 very tight
  var available: Int64 { max(0, total - used) }

  static func read(_ text: String?) -> MemoryInfo? {
    text.flatMap { try? JSONDecoder().decode(MemoryInfo.self, from: Data($0.utf8)) }
  }
}

/// Which apps hold your memory, and a way to quit one and get it back later.
struct MemoryScreen: View {
  @ObservedObject var list: ListModel
  @State private var asking: [Finding] = []

  /// Smaller apps that can't be parked aren't worth a line.
  private static let small: Int64 = 150 * 1_048_576

  var body: some View {
    let rows = list.rows.filter(list.matches).sorted { $0.size > $1.size }
    Filled(
      list: list, scanning: "Seeing what uses your memory",
      empty: Nothing(symbol: "memorychip", title: "No apps are open")
    ) {
      Page {
        if !list.problem.isEmpty {
          Banner(title: "That didn’t work", note: list.problem) {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
          }
        }
        if let info = MemoryInfo.read(list.summaries["memory"]) {
          VStack(alignment: .leading, spacing: 24) {
            header(info)
            MemoryBar(apps: list.rows.filter { $0.group == "App" }, info: info)
          }
        }
        section(
          "Ready to park", "Quits now, comes back as you left it", rows.filter { $0.step == "returns" })
        section(
          "Parked", "", rows.filter { $0.step == "parked" }.sorted { $0.when > $1.when })
        section(
          "Save your work first", "These reopen, but maybe not where you left off",
          rows.filter { $0.step == "fresh" })
        section(
          "Left open", "Epura won’t quit these",
          rows.filter { $0.step == "left" && $0.part >= Self.small })
      }
    }
    .overlay(alignment: .bottom) { ActionBar(list: list, items: [], verb: "") { _ in } }
    .parks($asking, with: list)
    .keepsLooking(at: list, unless: !asking.isEmpty)
  }

  private func header(_ info: MemoryInfo) -> some View {
    let best = list.rows.filter { $0.tag == "suggested" && $0.canSelect }.max { $0.size < $1.size }
    let tight = info.pressure >= 2
    return HStack(spacing: 16) {
      Chip().frame(width: 60, height: 60).accessibilityHidden(true)
      VStack(alignment: .leading, spacing: 1) {
        Rolling(text: ram(info.available) + " available", value: Double(info.available))
          .font(.system(size: 28, weight: .bold))
        HStack(spacing: 4) {
          Text(
            ram(info.total) + " of memory"
              + (info.swap > 0 ? " · \(ram(info.swap)) pushed out to disk" : "")
          ).foregroundStyle(.secondary).monospacedDigit()
          if tight { Text("· Running low").foregroundStyle(Color.look) }
        }
      }
      Spacer()
      if let best, !list.applying {
        Button {
          asking = [best]
        } label: {
          Text("Park \(best.name) to Get \(ram(best.size))")
        }.buttonStyle(Prominent())
      }
    }
  }

  @ViewBuilder private func section(_ title: String, _ note: String, _ rows: [Finding]) -> some View
  {
    if !rows.isEmpty {
      VStack(alignment: .leading, spacing: 10) {
        Title(title, note: note)
        Rows(rows) { MemoryLine(list: list, row: $0, asking: $asking) }
      }
    }
  }
}

/// An app: what it holds, and Park or Bring Back.
struct MemoryLine: View {
  @ObservedObject var list: ListModel
  let row: Finding
  @Binding var asking: [Finding]
  var alone = false  // without a section's title above it

  var body: some View {
    let left = row.step == "left"
    let words = words(row)
    return HStack(spacing: 12) {
      FileIcon(path: row.path, side: 26)
      VStack(alignment: .leading, spacing: 2) {
        Text(row.name).lineLimit(1)
        if !words.isEmpty {
          Text(words).font(.note).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
        }
      }
      Spacer(minLength: 12)
      if row.step != "parked" {
        Text(ram(row.size)).monospacedDigit().fontWeight(left ? .regular : .semibold)
          .foregroundStyle(left ? AnyShapeStyle(.secondary) : AnyShapeStyle(Color.safe))
          .help("Holds \(ram(row.part)), some of it compressed. Quitting gives back about \(ram(row.size)).")
      }
      if list.isMoving([row]) {
        SwiftUI.ProgressView().controlSize(.small).frame(width: 96)
      } else if row.canSelect {
        Button(row.step == "parked" ? "Bring Back" : "Park") {
          if row.step == "parked" { list.apply([row]) } else { asking = [row] }
        }.buttonStyle(Raised()).frame(width: 96, alignment: .trailing)
          .accessibilityLabel(row.step == "parked" ? "Bring back \(row.name)" : "Park \(row.name)")
      }
    }
    .inRow().hovers()
    .contextMenu { Button("Show in Finder") { reveal(row.path) } }
  }

  private func words(_ row: Finding) -> String {
    switch row.step {
    case "left": return sentence(row.blocked).replacingOccurrences(of: "'", with: "’")
    case "returns": return row.detail.replacingOccurrences(of: "'", with: "’")
    case "parked": return row.date.map { "Parked " + ago($0) } ?? ""
    default: return alone ? "Save your work first. It may not reopen where you left off." : ""
    }
  }
}

extension View {
  /// Asks before parking, whether it's one app or several.
  func parks(_ asking: Binding<[Finding]>, with list: ListModel) -> some View {
    asks(asking) { items in
      Confirm(
        items: items,
        title: items.count == 1 ? "Park \(items[0].name)?" : "Park \(items.count) apps?",
        button: "Park", note: parkingNote(items), amount: { "about " + ram($0) }
      ) { items, _ in list.apply(items) }
    }
  }

  /// Memory changes by the minute, so keep looking while someone is.
  func keepsLooking(at list: ListModel, unless busy: Bool) -> some View {
    task(id: busy) {
      while !busy, !Task.isCancelled {
        try? await Task.sleep(nanoseconds: 20_000_000_000)
        if NSApp.isActive, !Task.isCancelled, !list.busy, !list.applying { list.load() }
      }
    }
  }
}

func parkingNote(_ items: [Finding]) -> String {
  let returns = items.allSatisfy { $0.step == "returns" }
  if items.count > 1 {
    return returns
      ? "Epura asks each one to quit, one after the other. Bring them back from here and their tabs return. Private windows close for good."
      : "Epura asks each one to quit, one after the other. One with unsaved work may ask you about it."
  }
  let name = items.first?.name ?? "it"
  return returns
    ? "Epura asks \(name) to quit. Bring it back from here and its tabs return. Private windows close for good."
    : "Epura asks \(name) to quit. If it has unsaved work, it may ask you about it. It reopens, but maybe not where you left off."
}

/// Memory, end to end: the biggest apps, everything else, then what's available.
struct MemoryBar: View {
  let apps: [Finding]
  let info: MemoryInfo
  @State private var hover: String?

  private static let colors: [Kind] = [.developer, .appData, .apps, .documents, .media]

  private var parts: [Part] {
    let sorted = apps.filter { $0.size > 0 }.sorted { $0.size > $1.size }
    // A sliver has no room for a color of its own.
    let named = sorted.prefix(Self.colors.count).filter { Double($0.size) >= Double(info.total) * 0.02 }
    var parts = zip(named, Self.colors).map { Part(name: $0.name, bytes: $0.size, color: $1.color) }
    let others = sorted.dropFirst(named.count).reduce(Int64(0)) { $0 + $1.size }
    if others > 0 { parts.append(Part(name: "Other apps", bytes: others, color: Kind.hidden.color)) }
    // An app's share is an estimate; what's in use altogether is measured.
    let rest = info.used - parts.reduce(0) { $0 + $1.bytes }
    if rest > 0 { parts.append(Part(name: "macOS and the rest", bytes: rest, color: Kind.system.color)) }
    return parts
  }

  var body: some View {
    let parts = parts
    let all = Double(max(info.total, parts.reduce(0) { $0 + $1.bytes } + info.available, 1))
    VStack(alignment: .leading, spacing: 12) {
      GeometryReader { geo in
        HStack(spacing: 2) {
          ForEach(parts) { part in
            Rectangle().fill(part.color).opacity(hover == nil || hover == part.name ? 1 : 0.35)
              .frame(width: max(3, geo.size.width * Double(part.bytes) / all - 2))
              .onHover { hover = $0 ? part.name : nil }
              .help("\(part.name): \(ram(part.bytes))")
          }
          Rectangle().fill(.quaternary.opacity(0.6)).help("\(ram(info.available)) available")
        }
      }.frame(height: 26).clipShape(RoundedRectangle(cornerRadius: 7, style: .continuous))
      LazyVGrid(
        columns: [GridItem(.adaptive(minimum: 190), spacing: 14, alignment: .leading)],
        alignment: .leading, spacing: 9
      ) {
        ForEach(parts) { part in
          HStack(spacing: 6) {
            RoundedRectangle(cornerRadius: 2.5).fill(part.color).frame(width: 9, height: 9)
            Text(part.name).lineLimit(1)
            Text(ram(part.bytes)).foregroundStyle(.secondary).monospacedDigit().fixedSize()
          }.font(.callout).opacity(hover == nil || hover == part.name ? 1 : 0.45)
            .onHover { hover = $0 ? part.name : nil }
        }
      }
    }
    .animation(.easeOut(duration: 0.15), value: hover)
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(
      "Memory. " + parts.map { "\($0.name) \(ram($0.bytes))" }.joined(separator: ", ")
        + ", \(ram(info.available)) available")
  }
}

/// A memory chip, to sit where Overview shows the disk's own icon.
private struct Chip: View {
  var body: some View {
    Canvas { context, size in
      let unit = size.width / 56
      func box(_ inset: CGFloat, _ radius: CGFloat) -> Path {
        Path(
          roundedRect: CGRect(origin: .zero, size: size).insetBy(dx: inset * unit, dy: inset * unit),
          cornerRadius: radius * unit)
      }
      var pins = Path()
      for at in [17.0, 28, 39] {
        pins.move(to: CGPoint(x: at * unit, y: 4 * unit))
        pins.addLine(to: CGPoint(x: at * unit, y: 52 * unit))
        pins.move(to: CGPoint(x: 4 * unit, y: at * unit))
        pins.addLine(to: CGPoint(x: 52 * unit, y: at * unit))
      }
      context.stroke(
        pins, with: .color(Color(white: 0.56)),
        style: StrokeStyle(lineWidth: 3 * unit, lineCap: .round))
      context.fill(
        box(9, 7),
        with: .linearGradient(
          Gradient(colors: [Color(white: 0.85), Color(white: 0.58)]), startPoint: .zero,
          endPoint: CGPoint(x: 0, y: size.height)))
      context.fill(box(18, 3), with: .color(Color(white: 0.38)))
    }
  }
}
