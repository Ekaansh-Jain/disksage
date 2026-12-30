import AppKit
import Charts
import SwiftUI

/// The four things Overview explains, in the order people need them.
enum Vital: String, CaseIterable, Identifiable {
  case storage, memory, heat, battery
  var id: String { rawValue }
  var title: String { rawValue.capitalized }
}

/// A test run or build, for the graph to say what happened when.
struct Stretch: Identifiable, Equatable {
  let id: String
  let title: String
  let start: Date
  var end: Date
}

/// Keeps the last hour while Epura is open, and who's busy right now.
@MainActor final class Health: ObservableObject {
  @Published var hour = LastHour()
  @Published var now: Reading?
  @Published var loads: [Load] = []
  @Published var stretches: [Stretch] = []
  @Published private(set) var stopping: Set<String> = []
  @Published var told: (title: String, note: String)?
  /// Whether someone is looking, which decides how often to look.
  var watched: () -> Bool = { true }
  private var watts: [String: Double] = [:]
  private var before: ([Int32: Running], Date)?
  private let processes = Processes()
  private var task: Task<Void, Never>?
  private var saved = Date.distantPast

  func start() {
    guard task == nil else { return }
    if let old = Remembered.load(LastHour.self, "hour")?.0 {
      hour = old
      hour.trim(Date())
    }
    task = Task { [weak self] in
      // Two looks right away, because a load is the difference between them.
      await self?.look()
      try? await Task.sleep(nanoseconds: 1_500_000_000)
      while let self, !Task.isCancelled {
        // Every 5 seconds while someone is looking, every 30 when nobody is.
        if self.watched() || self.now.map({ Date().timeIntervalSince($0.date) > 28 }) ?? true
          || self.loads.allSatisfy({ $0.watts == 0 })
        {
          await self.look()
        }
        try? await Task.sleep(nanoseconds: 5_000_000_000)
      }
    }
  }

  private var looking = false

  func look() async {
    guard !looking else { return }
    looking = true
    defer { looking = false }
    let (before, processes) = (before, processes)
    let (reading, running, loads) = await Task.detached(priority: .utility) {
      let reading = Sensors.read()
      let running = processes.all()
      let seconds = before.map { reading.date.timeIntervalSince($0.1) } ?? 0
      // After a sleep the difference says nothing about now.
      let known = seconds > 0 && seconds < 120 ? before?.0 ?? [:] : [:]
      return (reading, running, 
        Who.loads(
          known, running, seconds: known.isEmpty ? 0 : seconds, power: reading.battery?.watts))
    }.value
    self.before = (running, reading.date)
    take(reading, loads)
  }

  func take(_ reading: Reading, _ found: [Load]) {
    now = reading
    hour.add(reading)
    // What's busy flickers from one look to the next. Lean on the last few.
    var next: [String: Double] = [:]
    for load in found { next[load.id] = watts[load.id].map { $0 * 0.6 + load.watts * 0.4 } ?? load.watts }
    watts = next
    loads = found.map {
      var load = $0
      load.watts = next[load.id] ?? 0
      return load
    }.sorted { ($0.watts, $0.id) > ($1.watts, $1.id) }
    note(reading.date)
    if reading.date.timeIntervalSince(saved) > 60 {
      saved = reading.date
      Remembered.save(hour, "hour")
    }
  }

  private func note(_ date: Date) {
    if let top = loads.first, top.canStop, share(top) >= 0.25 {
      if let index = stretches.firstIndex(where: { $0.id == top.id }) {
        stretches[index].end = date
      } else {
        stretches.append(Stretch(id: top.id, title: top.title, start: top.born, end: date))
      }
    }
    stretches.removeAll { date.timeIntervalSince($0.end) > LastHour.length }
  }

  var total: Double { loads.reduce(0) { $0 + $1.watts } }
  /// Under a third of a watt, who uses the most of it means nothing.
  var quiet: Bool { total < 0.3 }
  func share(_ load: Load) -> Double { quiet ? 0 : load.watts / total }

  /// The one to blame, if there is one.
  var top: Load? { loads.first.flatMap { share($0) >= 0.35 ? $0 : nil } }

  func stop(_ load: Load) {
    guard !stopping.contains(load.id) else { return }
    stopping.insert(load.id)
    told = nil
    Task {
      let answer = await Task.detached { Stopper.stop(load) }.value
      await look()
      stopping.remove(load.id)
      let name = load.title
      switch answer {
      case .stopped: told = nil
      case .gone: told = ("\(name) had already finished", "")
      case .changed: told = ("\(name) was left alone", "It’s doing something else now.")
      case .still:
        told = ("\(name) didn’t stop", "It may be finishing something. Epura never forces it.")
      }
    }
  }

  func show(_ load: Load) {
    if load.app > 0, let app = NSRunningApplication(processIdentifier: load.app),
      app.activate(options: [.activateAllWindows])
    {
      return
    }
    if load.canReveal { reveal(load.folder) }
  }
}

extension Load {
  var canReveal: Bool { folder.hasPrefix(NSHomeDirectory() + "/") }
  /// Something to bring to the front, or at least a folder to open.
  @MainActor var canShow: Bool {
    canReveal
      || NSRunningApplication(processIdentifier: app).map { $0.activationPolicy == .regular } == true
  }
}

/// Degrees the way this Mac is set to show them.
enum Degrees {
  static var fahrenheit: Bool {
    if let set = UserDefaults.standard.string(forKey: "AppleTemperatureUnit") {
      return set == "Fahrenheit"
    }
    return Locale.current.measurementSystem == .us
  }
  static func value(_ celsius: Double) -> Double { fahrenheit ? celsius * 9 / 5 + 32 : celsius }
  static func text(_ celsius: Double) -> String { "\(Int(value(celsius).rounded()))°" }
}

// MARK: - The strip

/// Storage, Memory, Heat and Battery, each in a number and a word.
struct VitalStrip: View {
  @Binding var chosen: Vital
  let disk: Disk
  @ObservedObject var health: Health

  static func shown(_ now: Reading?) -> [Vital] {
    // Until the first look there's nothing to say a desktop has no battery.
    Vital.allCases.filter { $0 != .battery || now?.battery != nil }
  }

  var body: some View {
    HStack(spacing: 6) {
      ForEach(Self.shown(health.now)) { vital in
        let (value, word, alert) = words(vital)
        Button {
          withAnimation(.easeOut(duration: 0.18)) { chosen = vital }
        } label: {
          Cell(title: vital.title, value: value, word: word, alert: alert, lit: chosen == vital)
        }.buttonStyle(.plain)
          .accessibilityElement(children: .ignore)
          .accessibilityLabel("\(vital.title), \(value), \(word)")
          .accessibilityAddTraits(chosen == vital ? [.isButton, .isSelected] : .isButton)
      }
    }.padding(.horizontal, -14)
  }

  private func words(_ vital: Vital) -> (String, String, Bool) {
    let now = health.now
    switch vital {
    case .storage:
      return (size(disk.free) + " free", "of " + size(disk.total), disk.free * 20 < disk.total)
    case .memory:
      guard let use = now?.memory else { return ("–", "", false) }
      let verdict = Verdicts.memory(use)
      return (ram(use.used), verdict.word, verdict.alert)
    case .heat:
      guard let now else { return ("–", "", false) }
      let verdict = Verdicts.heat(now.heat, thermal: now.thermal)
      guard let heat = now.heat else { return (verdict.word, "", verdict.alert) }
      return (Degrees.text(heat), verdict.word, verdict.alert)
    case .battery:
      guard let battery = now?.battery else { return ("–", "", false) }
      let verdict = Verdicts.battery(battery)
      return ("\(Int(battery.percent.rounded()))%", verdict.word, verdict.alert)
    }
  }

  private struct Cell: View {
    let title, value, word: String
    let alert, lit: Bool
    @State private var over = false
    var body: some View {
      VStack(alignment: .leading, spacing: 1) {
        Text(title).font(.note).foregroundStyle(.secondary)
        Text(value).font(.system(size: 21, weight: .semibold)).monospacedDigit()
          .foregroundStyle(alert && word.isEmpty ? Color.look : .primary)
        Text(word.isEmpty ? " " : word).font(.note)
          .foregroundStyle(alert ? AnyShapeStyle(Color.look) : AnyShapeStyle(.secondary))
      }
      .lineLimit(1).minimumScaleFactor(0.8)
      .padding(.horizontal, 14).padding(.vertical, 11)
      .frame(maxWidth: .infinity, alignment: .leading)
      .background(
        Color.primary.opacity(lit ? 0.1 : over ? 0.075 : 0),
        in: RoundedRectangle(cornerRadius: 14, style: .continuous))
      .contentShape(Rectangle()).onHover { over = $0 }
    }
  }
}

// MARK: - The graph

/// The last hour of one thing, with what was running marked behind it.
struct HourChart: View {
  let points: [LastHour.Point]
  let minutes: Int
  let to: Date
  let scale: ClosedRange<Double>
  let ticks: [Double]
  let colors: [Gradient.Stop]
  let stretch: Stretch?
  let text: (Double) -> String
  @State private var at: Date?

  private var near: LastHour.Point? {
    guard let at,
      let near = points.min(by: {
        abs($0.date.timeIntervalSince(at)) < abs($1.date.timeIntervalSince(at))
      }), abs(near.date.timeIntervalSince(at)) < 90
    else { return nil }
    return near
  }

  private var from: Date { to.addingTimeInterval(-Double(minutes) * 60) }

  private func label(_ date: Date) -> String {
    let ago = Int((to.timeIntervalSince(date) / 60).rounded())
    return ago <= 0 ? "Now" : ago == 60 ? "1 hour ago" : "\(ago) min ago"
  }

  var body: some View {
    let line = LinearGradient(
      gradient: Gradient(stops: colors), startPoint: .bottom, endPoint: .top)
    let step = minutes == 10 ? 5 : minutes / 4
    let steps = stride(from: minutes, through: 0, by: -step).map {
      to.addingTimeInterval(-Double($0) * 60)
    }
    let edge = scale.upperBound
    Chart {
      if let stretch, stretch.end > from {
        RectangleMark(
          xStart: .value("From", max(stretch.start, from)), xEnd: .value("To", min(stretch.end, to)),
          yStart: .value("Low", scale.lowerBound), yEnd: .value("High", edge)
        ).foregroundStyle(Color.primary.opacity(0.05))
          .accessibilityHidden(true)
      }
      ForEach(points) { point in
        AreaMark(
          x: .value("Time", point.date), yStart: .value("Low", scale.lowerBound),
          yEnd: .value("Value", point.value), series: .value("Stretch", point.stretch)
        ).foregroundStyle(line.opacity(0.16)).alignsMarkStylesWithPlotArea()
          .interpolationMethod(.monotone)
        LineMark(
          x: .value("Time", point.date), y: .value("Value", point.value),
          series: .value("Stretch", point.stretch)
        ).foregroundStyle(line).alignsMarkStylesWithPlotArea()
          .interpolationMethod(.monotone)
          .lineStyle(StrokeStyle(lineWidth: 2.5, lineCap: .round, lineJoin: .round))
      }
      if let dot = near ?? points.last {
        PointMark(x: .value("Time", dot.date), y: .value("Value", dot.value))
          .symbolSize(56).foregroundStyle(Color.primary)
      }
      if let near {
        RuleMark(x: .value("Time", near.date)).foregroundStyle(.secondary.opacity(0.4))
          .lineStyle(StrokeStyle(lineWidth: 1))
          .annotation(
            position: near.date.timeIntervalSince(from) > to.timeIntervalSince(from) / 2
              ? .leading : .trailing, alignment: .top
          ) {
            VStack(alignment: .leading, spacing: 1) {
              Text(text(near.value)).fontWeight(.medium).monospacedDigit()
              Text(near.date.formatted(date: .omitted, time: .shortened))
                .foregroundStyle(.secondary)
            }.font(.caption).padding(7)
              .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 6))
          }
      }
    }
    .chartXScale(domain: from...to.addingTimeInterval(Double(minutes) * 0.8)).chartYScale(domain: scale)
    .chartYAxis {
      AxisMarks(position: .trailing, values: ticks) { value in
        AxisGridLine().foregroundStyle(.quaternary)
        AxisValueLabel { if let number = value.as(Double.self) { Text(text(number)) } }
      }
    }
    .chartXAxis {
      AxisMarks(values: steps) { value in
        AxisValueLabel(
          anchor: value.index == 0 ? .topLeading : value.index == value.count - 1 ? .topTrailing : .top
        ) {
          if let date = value.as(Date.self) { Text(label(date)) }
        }
      }
    }
    .chartOverlay { proxy in
      GeometryReader { geo in
        let plot = geo[proxy.plotAreaFrame]
        Rectangle().fill(.clear).contentShape(Rectangle())
          .onContinuousHover { phase in
            if case .active(let point) = phase { at = proxy.value(atX: point.x - plot.minX) } else { at = nil }
          }
        // Its name sits in the band, if the band has room for it.
        if let stretch, stretch.end > from, let x = proxy.position(forX: max(stretch.start, from)),
          let end = proxy.position(forX: min(stretch.end, to)), end - x > 110
        {
          Text(stretch.title).font(.note).foregroundStyle(.secondary).lineLimit(1)
            .frame(width: end - x - 16, alignment: .leading)
            .position(x: plot.minX + (x + end) / 2, y: plot.maxY - 14).allowsHitTesting(false)
        }
      }
    }
    .frame(height: 210)
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(summary)
  }

  private var summary: String {
    guard let last = points.last, let low = points.map(\.value).min(),
      let high = points.map(\.value).max()
    else { return "No readings yet" }
    return "The last \(minutes) minutes: now \(text(last.value)), between \(text(low)) and \(text(high))"
  }
}

// MARK: - Heat and battery

/// What's behind the heat or the battery, and a way to do something about it.
struct HealthView: View {
  let vital: Vital  // heat or battery
  @ObservedObject var health: Health
  @State private var asking: Load?

  var body: some View {
    VStack(alignment: .leading, spacing: 20) {
      Headline(title, note: why) {
        if let top = health.top, top.canStop, worth {
          if health.stopping.contains(top.id) {
            SwiftUI.ProgressView().controlSize(.small)
          } else {
            Button("Stop \(top.title.components(separatedBy: " in ")[0])") { asking = top }
              .buttonStyle(Prominent())
          }
        }
      }
      if let told = health.told {
        Banner(title: told.title, note: told.note, button: "OK", action: { health.told = nil }) {
          Image(systemName: "info.circle").foregroundStyle(.secondary)
        }
      }
      chart
      who
    }
    .stops($asking, with: health)
  }

  /// A blue button is for when it would help, not for every build.
  private var worth: Bool {
    guard let now = health.now else { return false }
    return vital == .heat
      ? (now.heat ?? 0) >= 80 || now.thermal > 0 : now.battery.map { !$0.plugged } ?? false
  }

  private var title: String {
    guard let now = health.now else { return "Looking" }
    if vital == .heat { return Verdicts.heat(now.heat, thermal: now.thermal).title }
    return now.battery.map { Verdicts.battery($0).title } ?? "No battery"
  }

  private var why: String {
    var parts: [String] = []
    let now = health.now
    if vital == .heat, let thermal = now?.thermal, thermal >= 2 {
      parts.append("macOS is slowing things down to cool off.")
    }
    if vital == .battery, let battery = now?.battery, battery.low {
      parts.append("Plug in soon.")
    }
    if let top = health.top {
      let minutes = Int(Date().timeIntervalSince(top.born) / 60)
      let since =
        top.kind == .job && minutes < 60
        ? ", started " + (minutes < 1 ? "just now" : plural(minutes, "minute") + " ago") : ""
      parts.append(
        (vital == .heat ? "Mostly from " : "Biggest drain: ") + top.inline + since + ".")
    } else if vital == .heat, health.quiet, now != nil {
      parts.append("Almost nothing is running.")
    } else if vital == .heat, now != nil {
      parts.append("No single app stands out.")
    }
    if vital == .battery, let battery = now?.battery {
      if let health = battery.health {
        parts.append(
          "Battery health \(Int(health * 100))%"
            + (battery.cycles.map { ", " + plural($0, "charge") } ?? "") + ".")
      }
    }
    return parts.isEmpty ? "Looking at what’s running." : parts.joined(separator: " ")
  }

  @ViewBuilder private var chart: some View {
    let to = health.now?.date ?? Date()
    let minutes = health.hour.minutes(to)
    if vital == .heat, health.now != nil, health.now?.heat == nil {
      Text("This Mac tells Epura whether it’s warm, but not the exact temperature.")
        .foregroundStyle(.secondary).frame(maxWidth: .infinity, minHeight: 90)
    } else {
      let heat = vital == .heat
      let points = health.hour.points {
        heat ? $0.heat.map(Degrees.value) : $0.battery?.percent
      }
      if points.count < 2 {
        Text("The line starts in a moment, and grows while Epura is open.")
          .foregroundStyle(.secondary).frame(maxWidth: .infinity, minHeight: 210)
      } else if heat {
        HourChart(
          points: points, minutes: minutes, to: to,
          scale: Degrees.value(30)...Degrees.value(110),
          ticks: Degrees.fahrenheit ? [120, 160, 200] : [40, 60, 80, 100],
          colors: [
            .init(color: Color(light: 0x2E7FD9, dark: 0x4B9BF5), location: 0.1),
            .init(color: Color(light: 0x9A4FCB, dark: 0xB56AE0), location: 0.4),
            .init(color: Color(light: 0xE2602C, dark: 0xF0703E), location: 0.62),
            .init(color: Color(light: 0xD98A00, dark: 0xFFB33F), location: 0.85),
          ], stretch: health.stretches.last
        ) { "\(Int($0.rounded()))°" }
      } else {
        HourChart(
          points: points, minutes: minutes, to: to, scale: 0...105, ticks: [25, 50, 75, 100],
          colors: [.init(color: .safe, location: 0)], stretch: health.stretches.last
        ) { "\(Int($0.rounded()))%" }
      }
    }
  }

  private var who: some View {
    let busy = health.loads.filter { health.share($0) >= 0.02 }
    let named = Array(busy.prefix(4))
    let rest = health.loads.count - named.count
    let battery = vital == .battery ? health.now?.battery : nil
    let costs = battery.map { battery in named.contains { Verdicts.cost($0.watts, battery) != nil } } ?? false
    let left = max(0, 1 - named.reduce(0) { $0 + health.share($1) })
    return VStack(alignment: .leading, spacing: 10) {
      Text(vital == .heat ? "What’s making the heat" : costs ? "Battery time each one costs you" : "What’s using the power")
        .font(.heading)
        .help("An estimate, from the energy each one uses. Some of what macOS uses can’t be measured.")
      if health.quiet {
        Text(health.now == nil ? "Looking at what’s running." : "Almost nothing is running.")
          .foregroundStyle(.secondary).frame(maxWidth: .infinity, alignment: .leading)
          .inRow().listed()
      } else {
        Rows(items: named) { load in
          row(load, cost: battery.flatMap { Verdicts.cost(load.watts, $0) }, costs: costs)
        } last: {
          if !named.isEmpty { Rule() }
          LoadRow(
            icon: "", title: "Everything else", note: plural(rest, "other program") + " of yours",
            share: left, value: costs ? "" : percent(left), color: color)
        }
      }
    }
  }

  private var color: Color { vital == .heat ? .grew : .safe }
  private func percent(_ share: Double) -> String { "\(Int((share * 100).rounded()))%" }

  private func row(_ load: Load, cost: Int?, costs: Bool) -> some View {
    LoadRow(
      icon: load.icon, title: load.title, note: load.note, share: health.share(load),
      value: costs
        ? cost.map { $0 < 1 ? "Under 1 min" : "−" + Verdicts.brief($0) } ?? "" : percent(health.share(load)),
      color: color
    ) {
      if health.stopping.contains(load.id) {
        SwiftUI.ProgressView().controlSize(.small)
      } else if load.canStop {
        Button("Stop") { asking = load }.buttonStyle(Raised())
          .accessibilityLabel("Stop \(load.title)")
      } else if load.canShow {
        Button("Show") { health.show(load) }.buttonStyle(Raised())
          .accessibilityLabel("Show \(load.title)")
      }
    }
    .contextMenu {
      if load.canShow { Button("Show") { health.show(load) } }
      if load.canReveal { Button("Show Folder in Finder") { reveal(load.folder) } }
      if load.canStop { Button("Stop…") { asking = load } }
    }
  }
}

extension View {
  /// Asks before stopping a test run, build or dev server.
  func stops(_ asking: Binding<Load?>, with health: Health) -> some View {
    confirmationDialog(
      "Stop \(asking.wrappedValue?.inline ?? "")?",
      isPresented: Binding(get: { asking.wrappedValue != nil }, set: { if !$0 { asking.wrappedValue = nil } }),
      presenting: asking.wrappedValue
    ) { load in
      Button("Stop") { health.stop(load) }
    } message: { load in
      Text(
        "It gets the same signal as pressing Control-C"
          + (load.note.hasPrefix("Started by ") ? ", so \(load.note.dropFirst(11)) will see that it stopped" : "")
          + ". Anything it hasn’t saved is lost, and you can run it again.")
    }
  }
}

struct LoadRow<Action: View>: View {
  let icon, title, note: String
  let share: Double
  let value: String
  let color: Color
  @ViewBuilder var action: Action
  init(
    icon: String, title: String, note: String, share: Double, value: String, color: Color,
    @ViewBuilder action: () -> Action = { EmptyView() }
  ) {
    (self.icon, self.title, self.note) = (icon, title, note)
    (self.share, self.value, self.color) = (share, value, color)
    self.action = action()
  }
  var body: some View {
    HStack(spacing: 12) {
      FileIcon(
        path: icon,
        symbol: title == "Everything else" ? "square.stack" : icon == "macOS" ? "apple.logo" : "terminal",
        side: 26)
      VStack(alignment: .leading, spacing: 2) {
        Text(title).lineLimit(1).truncationMode(.middle)
        Text(note).font(.note).foregroundStyle(.secondary).lineLimit(1)
      }
      Spacer(minLength: 12)
      Meter(value: share, color: color, height: 7, track: false).frame(width: 130)
      Text(value).fontWeight(.semibold).monospacedDigit().lineLimit(1)
        .frame(width: 92, alignment: .trailing)
      // Keeps its place without a button, so every row's numbers line up.
      ZStack(alignment: .trailing) {
        Color.clear.frame(height: 1)
        action
      }.frame(width: 74)
    }.inRow().hovers()
  }
}

// MARK: - Memory

/// Memory on Overview: the last hour, the biggest apps, and Park. Everything
/// else about them is on the Memory screen.
struct MemoryView: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var health: Health
  @ObservedObject var list: ListModel
  @Binding var asking: [Finding]

  var body: some View {
    let ready = list.rows.filter { $0.tag == "suggested" && $0.canSelect }
    let parked = list.rows.filter { $0.step == "parked" }.sorted { $0.when > $1.when }
    VStack(alignment: .leading, spacing: 20) {
      Headline(title, note: why(ready, parked)) {
        if !ready.isEmpty, !list.applying {
          let label =
            ready.count == 1
            ? "Park \(ready[0].name)" : ready.count == 2 ? "Park Both" : "Park All \(ready.count)"
          // Blue only when it would help.
          if plenty {
            Button(label) { asking = ready }.buttonStyle(Raised())
          } else {
            Button(label) { asking = ready }.buttonStyle(Prominent())
          }
        }
      }
      if !list.problem.isEmpty {
        Banner(title: "That didn’t work", note: list.problem) {
          Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
        }
      }
      chart
      VStack(alignment: .leading, spacing: 10) {
        HStack {
          Text("What’s using it").font(.heading)
          Spacer()
          let count = list.rows.filter { $0.group == "App" }.count
          if count > 0 {
            Button("See All \(plural(count, "App"))") { app.go(.memory) }.buttonStyle(Raised())
          }
        }
        if list.first {
          HStack(spacing: 10) {
            SwiftUI.ProgressView().controlSize(.small)
            Text("Seeing what each app holds").foregroundStyle(.secondary)
          }.padding(.vertical, 14)
        }
        let rows = Self.rows(list.rows)
        if !rows.isEmpty {
          Rows(rows) { MemoryLine(list: list, row: $0, asking: $asking, alone: true) }
        }
      }
    }
  }

  /// What you can act on, then the biggest of the rest: five lines in all.
  static func rows(_ all: [Finding]) -> [Finding] {
    let parked = all.filter { $0.step == "parked" }.sorted { $0.when > $1.when }.prefix(3)
    let ready = all.filter { $0.tag == "suggested" }.sorted { $0.size > $1.size }.prefix(3)
    let taken = Set((parked + ready).map(\.id))
    let rest = all.filter { $0.group == "App" && !taken.contains($0.id) }
      .sorted { $0.size > $1.size }.prefix(max(2, 5 - taken.count))
    return (ready + rest).sorted { $0.size > $1.size } + parked
  }

  private var plenty: Bool {
    health.now?.memory.map { $0.pressure < 2 && $0.available * 4 >= $0.total } ?? true
  }

  private var title: String {
    health.now?.memory.map { Verdicts.memory($0).title } ?? "Memory"
  }

  private func why(_ ready: [Finding], _ parked: [Finding]) -> String {
    let back = ready.reduce(Int64(0)) { $0 + $1.size }
    if !ready.isEmpty, plenty {
      return "Nothing needs to go. Parking \(ready.count == 1 ? ready[0].name : "\(ready.count) apps you aren’t using") would give back about \(ram(back))."
    }
    if let only = ready.first, ready.count == 1 {
      return "Park \(only.name), which you aren’t using, to get about \(ram(back)) back."
    }
    if !ready.isEmpty {
      return "Park \(ready.count) apps you aren’t using to get about \(ram(back)) back."
    }
    if let only = parked.first {
      return (parked.count == 1 ? "\(only.name) is parked." : "\(parked.count) apps are parked.")
        + " Bring \(parked.count == 1 ? "it" : "them") back whenever you like."
    }
    guard let use = health.now?.memory else { return "Looking at your memory." }
    return use.pressure >= 2
      ? "Closing something big would help most."
      : "\(ram(use.used)) of \(ram(use.total)) in use. macOS is managing fine by itself."
  }

  @ViewBuilder private var chart: some View {
    let points = health.hour.points { $0.memory.map { Double($0.used) / 1_073_741_824 } }
    if points.count < 2 {
      Text("The line starts in a moment, and grows while Epura is open.")
        .foregroundStyle(.secondary).frame(maxWidth: .infinity, minHeight: 210)
    } else {
      let to = health.now?.date ?? Date()
      let total = max(1, (Double(health.now?.memory?.total ?? 0) / 1_073_741_824).rounded())
      HourChart(
        points: points, minutes: health.hour.minutes(to), to: to, scale: 0...(total * 1.05),
        ticks: [0.25, 0.5, 0.75, 1].map { $0 * total },
        colors: [.init(color: Color(light: 0x7A54D6, dark: 0xA988F7), location: 0)],
        stretch: health.stretches.last
      ) { $0.formatted(.number.precision(.fractionLength(0...1))) + " GB" }
    }
  }
}
