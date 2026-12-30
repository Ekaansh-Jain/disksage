import Foundation

/// One line in History: what was done with one click, or several clicks in a row
/// that did the same. No SwiftUI, so the tests can compile this.
struct Past: Identifiable {
  let id: String
  let date: Date
  let rows: [Finding]  // biggest first
  let downloads: Bool  // all of it came from Downloads

  /// What put something back, so it saved nothing.
  static let back: Set<String> = ["restored", "undone", "expanded", "plain"]

  var saved: Int64 { rows.reduce(0) { Self.back.contains($1.step) ? $0 : $0 + $1.size } }
  var able: [Finding] { rows.filter(\.canSelect) }

  /// What most of it was, by size.
  var step: String { Self.step(rows) }

  private static func step(_ rows: [Finding]) -> String {
    var weight: [String: Int64] = [:]
    for row in rows { weight[row.step, default: 0] += row.size + 1 }
    return weight.max { ($0.value, $0.key) < ($1.value, $1.key) }?.key ?? ""
  }

  func title(_ name: (Finding) -> String) -> String {
    guard let big = rows.first else { return "" }
    if rows.count == 1 { return name(big) }
    if downloads { return "\(rows.count.formatted()) items from Downloads" }
    // The two biggest by name, and how many had another.
    var names: [String] = []
    for row in rows where names.count < 2 && !names.contains(name(row)) { names.append(name(row)) }
    let more = rows.filter { !names.contains(name($0)) }.count
    return more == 0
      ? names.joined(separator: " and ")
      : names.joined(separator: ", ") + " and \(more.formatted()) more"
  }

  /// Every clean-up, newest first. Clearing out Downloads five times in a row
  /// was one job to whoever did it, so it's one line a day.
  static func gather(_ rows: [Finding], home: String, calendar: Calendar = .current) -> [Past] {
    let folder = home + "/Downloads/"
    var made: [String: [Finding]] = [:]
    for (run, rows) in Dictionary(grouping: rows, by: \.tag) {
      let date = rows.compactMap(\.date).min() ?? .distantPast
      let step = step(rows)
      let same = rows.allSatisfy { $0.path.hasPrefix(folder) } && step == "trashed"
      let day = Int(calendar.startOfDay(for: date).timeIntervalSince1970)
      made[same ? "downloads \(day)" : run, default: []] += rows
    }
    return made.map { id, rows in
      Past(
        id: id, date: rows.compactMap(\.date).max() ?? .distantPast,
        rows: rows.sorted { ($0.size, $1.name) > ($1.size, $0.name) },
        downloads: rows.allSatisfy { $0.path.hasPrefix(folder) })
    }.sorted { ($0.date, $0.id) > ($1.date, $1.id) }
  }
}
