import Charts
import SwiftUI

/// The disk, end to end: what each kind of thing takes, then what's free.
struct StorageBar: View {
  let sizes: [Kind: Int64]
  let disk: Disk
  @Binding var hover: Kind?
  var pick: (Kind) -> Void = { _ in }
  @State private var grown = false
  @Environment(\.accessibilityReduceMotion) private var still

  private var parts: [(Kind, Int64)] {
    Kind.allCases.compactMap { kind in sizes[kind].flatMap { $0 > 0 ? (kind, $0) : nil } }
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      GeometryReader { geo in
        let width = geo.size.width
        HStack(spacing: 2) {
          ForEach(parts, id: \.0) { kind, bytes in
            Rectangle().fill(kind.color)
              .opacity(hover == nil || hover == kind ? 1 : 0.35)
              .frame(width: max(3, share(bytes) * width * (grown ? 1 : 0.02) - 2))
              .onHover { inside in hover = inside ? kind : (hover == kind ? nil : hover) }
              .onTapGesture { pick(kind) }
              .help("\(kind.title): \(size(bytes))")
          }
          Rectangle().fill(.quaternary.opacity(0.6)).help("\(size(disk.free)) available")
        }
      }
      .frame(height: 26).clipShape(RoundedRectangle(cornerRadius: 7, style: .continuous))
      .accessibilityElement(children: .ignore)
      .accessibilityLabel(
        "Storage. " + parts.map { "\($0.0.title) \(size($0.1))" }.joined(separator: ", ")
          + ", \(size(disk.free)) available")
      LazyVGrid(
        columns: [GridItem(.adaptive(minimum: 172), spacing: 14, alignment: .leading)],
        alignment: .leading, spacing: 9
      ) {
        ForEach(named, id: \.0) { kind, bytes in
          Button {
            pick(kind)
          } label: {
            entry(kind.color, kind.title, bytes)
              .opacity(hover == nil || hover == kind ? 1 : 0.45)
          }
          .buttonStyle(Lit(radius: 6, inset: 4)).help(kind.note)
          .onHover { inside in hover = inside ? kind : (hover == kind ? nil : hover) }
        }
        let rest = parts.reduce(0) { $0 + $1.1 } - named.reduce(0) { $0 + $1.1 }
        if rest > 0 { entry(.secondary.opacity(0.35), "Other", rest) }
      }
    }
    .animation(.easeOut(duration: 0.15), value: hover)
    .onAppear {
      withAnimation(still ? nil : .spring(response: 0.8, dampingFraction: 0.9)) { grown = true }
    }
  }

  /// Slivers stay in the bar, but don't each need a line under it.
  private var named: [(Kind, Int64)] { parts.filter { share($0.1) >= 0.03 } }

  private func entry(_ color: Color, _ name: String, _ bytes: Int64) -> some View {
    HStack(spacing: 6) {
      RoundedRectangle(cornerRadius: 2.5).fill(color).frame(width: 9, height: 9)
      Text(name).lineLimit(1)
      Text(size(bytes)).foregroundStyle(.secondary).monospacedDigit().lineLimit(1)
      Spacer(minLength: 0)
    }.font(.note).contentShape(Rectangle())
  }

  private func share(_ bytes: Int64) -> Double {
    // The kinds were measured a moment ago; never let them overflow the bar.
    let all = parts.reduce(0) { $0 + $1.1 }
    return Double(bytes) / Double(max(disk.total, all + disk.free, 1))
  }
}

/// One colored part of a screen's total.
struct Part: Identifiable {
  let name: String
  let bytes: Int64
  let color: Color
  var id: String { name }
}

/// A screen's total, cut into what it's made of.
struct SplitBar: View {
  let parts: [Part]
  @State private var grown = false
  @Environment(\.accessibilityReduceMotion) private var still
  var body: some View {
    let parts = parts.filter { $0.bytes > 0 }
    let all = Double(parts.reduce(0) { $0 + $1.bytes })
    VStack(alignment: .leading, spacing: 14) {
      GeometryReader { geo in
        HStack(spacing: 2) {
          ForEach(parts) { part in
            Rectangle().fill(part.color).frame(
              width: max(4, (geo.size.width - 2 * Double(parts.count)) * Double(part.bytes) / all)
            ).help("\(part.name): \(size(part.bytes))")
          }
        }.frame(width: grown ? nil : 0, alignment: .leading).clipped()
      }
      .frame(height: 18).clipShape(
        RoundedRectangle(cornerRadius: 6, style: .continuous))
      LazyVGrid(
        columns: [GridItem(.adaptive(minimum: 225), spacing: 16, alignment: .leading)],
        alignment: .leading, spacing: 10
      ) {
        ForEach(parts) { part in
          HStack(spacing: 8) {
            Swatch(color: part.color)
            Text(part.name).lineLimit(1)
            Text(size(part.bytes)).foregroundStyle(.secondary).monospacedDigit().fixedSize()
          }
        }
      }
    }
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(parts.map { "\($0.name) \(size($0.bytes))" }.joined(separator: ", "))
    .onAppear {
      withAnimation(still ? nil : .spring(response: 0.7, dampingFraction: 0.9)) { grown = true }
    }
  }
}

struct Swatch: View {
  let color: Color
  var body: some View {
    RoundedRectangle(cornerRadius: 3).fill(color).frame(width: 11, height: 11)
  }
}

// MARK: - Disk map

struct Arc: Equatable {
  var start, end, inner, outer: Double  // turns, and rings from the center
  var alpha: Double
  var kind: Kind
  var shade: Double

  func mixed(_ to: Arc, _ t: Double) -> Arc {
    func mix(_ a: Double, _ b: Double) -> Double { a + (b - a) * t }
    return Arc(
      start: mix(start, to.start), end: mix(end, to.end), inner: mix(inner, to.inner),
      outer: mix(outer, to.outer), alpha: mix(alpha, to.alpha), kind: to.kind,
      shade: mix(shade, to.shade))
  }
}

struct ArcID: Hashable {
  let node: Int
  var rest = false
}

struct Slice: Identifiable {
  let id: ArcID
  let node: Node?  // nil for "everything smaller"
  let name: String
  let size: Int64
  let depth: Int
  let arc: Arc
}

enum Rings {
  static let depth = 5

  static func kind(of node: Node) -> Kind {
    var next: Node? = node
    while let current = next {
      if let kind = current.kind { return kind }
      next = current.parent
    }
    return .documents
  }

  /// Slices around `focus`, biggest first. Slivers fold into one quiet slice,
  /// so the picture stays readable and quick to draw.
  static func slices(_ focus: Node) -> [Slice] {
    var out: [Slice] = []
    func place(_ node: Node, _ start: Double, _ end: Double, _ depth: Int) {
      guard depth <= Rings.depth, node.total > 0 else { return }
      let kids = node.kids.filter { $0.total > 0 }.sorted { $0.total > $1.total }
      var at = start
      var shown: Int64 = 0
      for (index, kid) in kids.enumerated() {
        let turn = (end - start) * Double(kid.total) / Double(node.total)
        if turn < 0.004 || index > 60 { break }
        let arc = Arc(
          start: at, end: at + turn, inner: Double(depth), outer: Double(depth + 1), alpha: 1,
          kind: kind(of: kid), shade: Double(depth - 1) * 0.13 + (index % 2 == 0 ? 0 : 0.07))
        out.append(
          Slice(
            id: ArcID(node: kid.identity), node: kid, name: kid.name, size: kid.total,
            depth: depth, arc: arc))
        if !kid.isFile { place(kid, at, at + turn, depth + 1) }
        at += turn
        shown += kid.total
      }
      let left = node.total - shown
      let turn = (end - start) * Double(left) / Double(node.total)
      if turn > 0.004, depth == 1 || !kids.isEmpty {
        out.append(
          Slice(
            id: ArcID(node: node.identity, rest: true), node: nil,
            name: "Smaller items in \(node.name)", size: left, depth: depth,
            arc: Arc(
              start: at, end: at + turn, inner: Double(depth), outer: Double(depth) + 0.35,
              alpha: 0.55, kind: kind(of: node), shade: 0.5)))
      }
    }
    place(focus, 0, 1, 1)
    return out
  }
}

/// Draws every slice in one canvas and glides between two layouts, so opening
/// a folder unfolds from the slice you clicked.
struct RingCanvas: View, Animatable {
  var t: Double
  let from: [ArcID: Arc]
  let to: [ArcID: Arc]
  let lit: ArcID?
  var names: [ArcID: String] = [:]
  @Environment(\.colorScheme) private var scheme
  var animatableData: Double {
    get { t }
    set { t = newValue }
  }

  static func radius(_ ring: Double, _ size: CGSize) -> Double {
    let full = min(size.width, size.height) / 2 - 2
    let hole = full * 0.25
    return ring <= 1 ? hole * max(0, ring) : hole + (full - hole) * (ring - 1) / Double(Rings.depth)
  }

  var body: some View {
    Canvas { context, size in
      let center = CGPoint(x: size.width / 2, y: size.height / 2)
      func draw(_ id: ArcID, _ arc: Arc) {
        let turn = arc.end - arc.start
        guard turn > 0.0008, arc.alpha > 0.01 else { return }
        let inner = Self.radius(arc.inner, size)
        let outer = Self.radius(arc.outer, size) - 1.5
        guard outer > inner else { return }
        // A constant hairline between slices, at any distance from the center.
        let gap = turn < 0.999 ? 0.75 : 0
        func angle(_ value: Double, _ radius: Double, _ side: Double) -> Angle {
          .radians(value * 2 * .pi - .pi / 2 + side * gap / max(radius, 1))
        }
        var path = Path()
        path.addArc(
          center: center, radius: outer, startAngle: angle(arc.start, outer, 1),
          endAngle: angle(arc.end, outer, -1), clockwise: false)
        path.addArc(
          center: center, radius: max(inner, 0.5), startAngle: angle(arc.end, inner, -1),
          endAngle: angle(arc.start, inner, 1), clockwise: true)
        path.closeSubpath()
        let faded = lit == nil || lit == id ? 1 : 0.45
        context.opacity = arc.alpha * faded
        context.fill(path, with: .color(arc.kind.color))
        // Deeper folders step toward the window's own surface.
        context.opacity = arc.alpha * faded * min(0.62, arc.shade)
        context.fill(path, with: .color(scheme == .dark ? .black : .white))
      }
      for (id, target) in to {
        if let old = from[id] {
          draw(id, old.mixed(target, t))
        } else {
          var start = target
          start.alpha = 0
          start.outer = target.inner
          draw(id, start.mixed(target, t))
        }
      }
      if t < 1 {
        for (id, old) in from where to[id] == nil {
          var end = old
          end.alpha = 0
          draw(id, old.mixed(end, min(1, t * 1.8)))
        }
      }
      guard t >= 1 else { return }
      // Names on the pieces with room for one, set once the rings are still.
      for (id, arc) in to {
        guard let name = names[id], arc.outer - arc.inner > 0.9 else { continue }
        let inner = Self.radius(arc.inner, size)
        let outer = Self.radius(arc.outer, size)
        let middle = (inner + outer) / 2
        let angle: Double = (arc.start + arc.end) * .pi - .pi / 2
        let around: Double = (arc.end - arc.start) * 2 * .pi * middle
        let deep: Double = outer - inner
        let text = context.resolve(
          Text(name).font(.caption.weight(.semibold))
            // Deeper rings are pale in a light window.
            .foregroundColor(scheme == .light && arc.shade > 0.15 ? .black.opacity(0.75) : .white))
        let fits = text.measure(in: CGSize(width: 400, height: 40))
        let across = abs(cos(angle))
        let along = abs(sin(angle))
        let place = CGPoint(x: center.x + cos(angle) * middle, y: center.y + sin(angle) * middle)
        context.opacity = lit == nil || lit == id ? 1 : 0.45
        // Level, if every corner of the word stays inside its own piece.
        if fits.width * across + fits.height * along + 4 < deep,
          fits.width * along + fits.height * across + 6 < around
        {
          context.draw(text, at: place)
          continue
        }
        // Otherwise along the ring, never upside down, if the curve leaves room.
        let bend: Double = fits.width * fits.width / (8 * max(inner, 1))
        guard fits.width + 12 < around, fits.height + bend < deep else { continue }
        var turned = context
        turned.translateBy(x: place.x, y: place.y)
        turned.rotate(by: .radians(sin(angle) > 0.02 ? angle - .pi / 2 : angle + .pi / 2))
        turned.draw(text, at: .zero)
      }
    }
  }
}

/// One drawing of the map. It is what `onChange` watches, because the closure
/// itself still sees the slices from before the change.
struct Drawing: Equatable {
  let version: Int
  let arcs: [ArcID: Arc]
  static func == (a: Drawing, b: Drawing) -> Bool { a.version == b.version }
}

struct Sunburst: View {
  @ObservedObject var model: MapModel
  let version: Int
  let slices: [Slice]
  let focus: Node
  var remove: (Node) -> Void = { _ in }
  @State private var from: [ArcID: Arc] = [:]
  @State private var to: [ArcID: Arc] = [:]
  @State private var t = 1.0
  @Environment(\.accessibilityReduceMotion) private var still

  private var lit: Slice? {
    model.hover.flatMap { id in slices.first { $0.id == ArcID(node: id) } }
  }

  var body: some View {
    GeometryReader { geo in
      ZStack {
        RingCanvas(
          t: t, from: from, to: to, lit: lit?.id,
          names: Dictionary(
            slices.filter { $0.node != nil }.map { ($0.id, $0.name) }, uniquingKeysWith: { a, _ in a }))
        VStack(spacing: 2) {
          Text(size(lit?.size ?? focus.total)).font(.title2.weight(.semibold)).monospacedDigit()
            .lineLimit(1).minimumScaleFactor(0.6)
          Text(
            model.scanning
              ? "Scanning…"
              : lit?.name ?? (focus.parent == nil ? "used on " : "") + focus.name)
            .font(.caption).foregroundStyle(.secondary).lineLimit(2).multilineTextAlignment(.center)
          if focus.parent != nil && lit == nil && !model.scanning {
            Image(systemName: "chevron.up").font(.caption2.weight(.bold)).foregroundStyle(.tertiary)
          }
        }
        .frame(width: RingCanvas.radius(1, geo.size) * 1.6)
        .allowsHitTesting(false)
      }
      .contentShape(Circle())
      .onContinuousHover { phase in
        guard !model.scanning else { return }
        switch phase {
        case .active(let point):
          let hit = slice(at: point, geo.size)?.node?.identity
          if hit != model.hover { model.hover = hit }
        case .ended: model.hover = nil
        }
      }
      .onTapGesture { point in
        if let hit = slice(at: point, geo.size) {
          if let node = hit.node {
            if node.isFile || node.kids.isEmpty, let path = node.path {
              reveal(path)
            } else {
              model.enter(node)
            }
          }
        } else {
          model.up()
        }
      }
      .contextMenu {
        if let node = lit?.node, let path = node.path {
          Text(node.name)
          Button("Show in Finder") { reveal(path) }
          Button("Copy Path") { copy(path) }
          Divider()
          Button("Move to Trash…") { remove(node) }
        }
      }
    }
    .aspectRatio(1, contentMode: .fit)
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(
      "Map of \(focus.name), \(size(focus.total)). The list beside it has every item."
    )
    .onAppear { settle(layout, animated: false) }
    .onChange(of: layout) { settle($0, animated: true) }
  }

  private var layout: Drawing {
    Drawing(
      version: version,
      arcs: Dictionary(slices.map { ($0.id, $0.arc) }, uniquingKeysWith: { a, _ in a }))
  }

  private func settle(_ layout: Drawing, animated: Bool) {
    from = to
    to = layout.arcs
    guard animated, !still else {
      t = 1
      return
    }
    t = 0
    withAnimation(
      model.scanning ? .linear(duration: 0.22) : .spring(response: 0.55, dampingFraction: 0.9)
    ) { t = 1 }
  }

  private func slice(at point: CGPoint, _ size: CGSize) -> Slice? {
    let dx = point.x - size.width / 2
    let dy = point.y - size.height / 2
    let distance = (dx * dx + dy * dy).squareRoot()
    guard distance > RingCanvas.radius(1, size) else { return nil }
    var turn = (atan2(dy, dx) + .pi / 2) / (2 * .pi)
    if turn < 0 { turn += 1 }
    return slices.first {
      turn >= $0.arc.start && turn < $0.arc.end && distance >= RingCanvas.radius($0.arc.inner, size)
        && distance < RingCanvas.radius($0.arc.outer, size)
    }
  }
}

// MARK: - Over time

struct FreePoint: Identifiable {
  let date: Date
  let free: Double
  var id: Date { date }
}

struct Marker: Identifiable {
  let id: String
  let date: Date
  let bytes: Int64
}

/// Free space over time, with a mark wherever Epura made room.
struct FreeSpaceChart: View {
  let points: [FreePoint]
  let marks: [Marker]
  @State private var at: Date?

  private func value(_ date: Date) -> Double {
    guard let next = points.firstIndex(where: { $0.date >= date }) else {
      return points.last?.free ?? 0
    }
    guard next > 0 else { return points[0].free }
    let (a, b) = (points[next - 1], points[next])
    let span = b.date.timeIntervalSince(a.date)
    return a.free + (b.free - a.free) * (span > 0 ? date.timeIntervalSince(a.date) / span : 1)
  }

  private var near: FreePoint? {
    at.flatMap { at in
      points.min {
        abs($0.date.timeIntervalSince(at)) < abs($1.date.timeIntervalSince(at))
      }
    }
  }

  var body: some View {
    let inside = marks.filter {
      $0.date >= points.first?.date ?? .distantFuture
        && $0.date <= points.last?.date ?? .distantPast
    }
    Chart {
      ForEach(points) { point in
        AreaMark(x: .value("Date", point.date), y: .value("Free", point.free / 1e9))
          .foregroundStyle(
            LinearGradient(
              colors: [Kind.apps.color.opacity(0.22), Kind.apps.color.opacity(0.02)],
              startPoint: .top, endPoint: .bottom))
        LineMark(x: .value("Date", point.date), y: .value("Free", point.free / 1e9))
          .foregroundStyle(Kind.apps.color)
          .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
      }
      ForEach(inside) { mark in
        PointMark(x: .value("Date", mark.date), y: .value("Free", value(mark.date) / 1e9))
          .symbolSize(64).foregroundStyle(Color.freed)
      }
      if let near {
        RuleMark(x: .value("Date", near.date)).foregroundStyle(.secondary.opacity(0.4))
          .lineStyle(StrokeStyle(lineWidth: 1))
          .annotation(position: near.date > middle ? .leading : .trailing, alignment: .top) {
            VStack(alignment: .leading, spacing: 1) {
              Text(size(Int64(near.free)) + " free").fontWeight(.medium).monospacedDigit()
              Text(near.date.formatted(date: .abbreviated, time: .shortened))
                .foregroundStyle(.secondary)
              if let mark = inside.first(where: {
                abs($0.date.timeIntervalSince(near.date)) < 12 * 3600
              }) {
                Text("Epura cleaned \(size(mark.bytes))").foregroundStyle(.secondary)
              }
            }
            .font(.caption).padding(7)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 6))
          }
      }
    }
    .chartYAxis {
      AxisMarks(position: .trailing, values: .automatic(desiredCount: 4)) { value in
        AxisGridLine().foregroundStyle(.quaternary)
        AxisValueLabel { if let gb = value.as(Double.self) { Text("\(Int(gb)) GB") } }
      }
    }
    .chartXAxis {
      AxisMarks(values: .automatic(desiredCount: 3)) { value in
        // A label that starts at the right edge would be cut off.
        if let date = value.as(Date.self), date < lastLabel { AxisValueLabel() }
      }
    }
    .chartOverlay { proxy in
      GeometryReader { geo in
        Rectangle().fill(.clear).contentShape(Rectangle())
          .onContinuousHover { phase in
            if case .active(let point) = phase {
              at = proxy.value(atX: point.x - geo[proxy.plotAreaFrame].origin.x)
            } else {
              at = nil
            }
          }
      }
    }
  }

  private var middle: Date { along(0.5) }
  private var lastLabel: Date { along(0.92) }

  private func along(_ part: Double) -> Date {
    guard let first = points.first?.date, let last = points.last?.date else { return Date() }
    return first.addingTimeInterval(last.timeIntervalSince(first) * part)
  }
}

/// Part of a whole, thin enough to repeat on every row.
struct Meter: View {
  let value: Double
  var of: Double = 1
  var color: Color = .accentColor
  var height: CGFloat = 4
  var track = true  // the empty rest of it
  var body: some View {
    GeometryReader { geo in
      ZStack(alignment: .leading) {
        if track { Capsule().fill(.quaternary) }
        Capsule().fill(color).frame(
          width: value > 0 ? max(3, geo.size.width * min(1, value / max(of, 1e-9))) : 0)
      }
    }.frame(height: height)
  }
}
