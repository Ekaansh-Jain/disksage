import AppKit
import SwiftUI

/// "3.9 GB", "597 MB": as exact as anyone needs, and short enough to sit in a list.
func size(_ bytes: Int64) -> String {
  let steps: [(Double, String)] = [(1e12, "TB"), (1e9, "GB"), (1e6, "MB"), (1e3, "KB")]
  if bytes == 0 { return "0 GB" }
  let value = abs(Double(bytes))
  // 999.6 MB rounds up to a gigabyte.
  guard let (unit, name) = steps.first(where: { value >= $0.0 * 0.9995 }) else {
    return "\(bytes) bytes"
  }
  let digits = unit >= 1e9 && value < unit * 99.95 ? 1 : 0
  return (Double(bytes) / unit).formatted(.number.precision(.fractionLength(0...digits))) + " " + name
}

func plural(_ count: Int, _ one: String, _ many: String? = nil) -> String {
  "\(count.formatted()) \(count == 1 ? one : many ?? one + "s")"
}

private let relative: RelativeDateTimeFormatter = {
  let formatter = RelativeDateTimeFormatter()
  formatter.unitsStyle = .full
  return formatter
}()

func ago(_ date: Date) -> String {
  if Date().timeIntervalSince(date) < 60 { return "just now" }
  return relative.localizedString(for: date, relativeTo: Date())
}

/// The engine's notes are written for a terminal: capitalize them, but not a
/// tool's own name ("npm re-downloads…" under "npm cache").
func sentence(_ text: String, after name: String = "") -> String {
  if text == "not in knowledge base" { return "Epura doesn’t know what this is for" }
  if text.hasPrefix("macOS's rule for") || text.hasPrefix("laid out as a") {
    return "The app makes it again"
  }
  let plain = text.replacingOccurrences(of: "`", with: "")
  let first = plain.prefix { $0 != " " }
  if !first.isEmpty && name.hasPrefix(first) { return plain }
  // A file name keeps its own spelling, and so do macOS and iCloud.
  if first.dropLast().contains(".") || first.contains("_")
    || first.dropFirst().contains(where: \.isUppercase)
  {
    return plain
  }
  return plain.prefix(1).uppercased() + plain.dropFirst()
}

func short(_ path: String) -> String {
  path == NSHomeDirectory() ? "your home folder"
    : path.hasPrefix(NSHomeDirectory() + "/") ? "~" + path.dropFirst(NSHomeDirectory().count) : path
}

extension Color {
  /// Separate steps for light and dark, both checked for color blindness.
  init(light: UInt32, dark: UInt32) {
    self.init(
      nsColor: NSColor(name: nil) { appearance in
        let hex =
          appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
        return NSColor(
          srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255,
          blue: CGFloat(hex & 255) / 255, alpha: 1)
      })
  }

  static let freed = Color(light: 0x00A182, dark: 0x12B796)
  static let grew = Color(light: 0xF47230, dark: 0xF0793A)

  // What the colors say on every screen: go ahead, look first, not for removal.
  static let safe = freed
  static let look = Color(light: 0xB87A00, dark: 0xE0A01F)
  static let kept = Color(light: 0xB4B4BA, dark: 0x6A6A70)

  static let page = Color(light: 0xF5F5F7, dark: 0x1C1C1E)
  static let card = Color(light: 0xFFFFFF, dark: 0x28282B)
  static let raised = Color(light: 0xEDEDF1, dark: 0x343438)
  static let edge = Color(light: 0xE2E2E7, dark: 0x343438)
}

extension Kind {
  // The order is part of the design: neighbors stay distinct for color-blind eyes.
  var color: Color {
    switch self {
    case .apps: return Color(light: 0x257DE0, dark: 0x338CED)
    case .developer: return Color(light: 0xF47230, dark: 0xE76624)
    case .appData: return Color(light: 0x00B894, dark: 0x00A888)
    case .documents: return Color(light: 0xF2A600, dark: 0xD28E05)
    case .media: return Color(light: 0xEE7FAC, dark: 0xE24D8B)
    case .downloads: return Color(light: 0x008A17, dark: 0x0AAC23)
    case .hidden: return Color(light: 0x8E8E93, dark: 0x7C7C82)
    case .system: return Color(light: 0xB4B4BA, dark: 0x58585E)
    }
  }
}

extension Animation {
  static let settle = Animation.spring(response: 0.45, dampingFraction: 0.86)
}

/// Real Liquid Glass on macOS 26, the usual popover material before it. Used
/// once, behind the bar that floats over a list.
struct Glass: NSViewRepresentable {
  var radius: CGFloat
  func makeNSView(context: Context) -> NSView {
    if #available(macOS 26, *), let type = NSClassFromString("NSGlassEffectView") as? NSView.Type {
      let view = type.init()
      view.setValue(radius, forKey: "cornerRadius")
      return view
    }
    let view = NSVisualEffectView()
    view.material = .popover
    view.blendingMode = .withinWindow
    view.state = .active
    view.wantsLayer = true
    view.layer?.cornerRadius = radius
    view.layer?.masksToBounds = true
    return view
  }
  func updateNSView(_ view: NSView, context: Context) {}
}

/// The icon you'd recognize: the app a cache belongs to, or the file's own.
@MainActor enum Icons {
  /// The map alone can show thousands of files, so old ones make room.
  private static let known: NSCache<NSString, NSImage> = {
    let cache = NSCache<NSString, NSImage>()
    cache.countLimit = 600
    return cache
  }()
  private static let apps: [String: String] = {
    var found: [String: String] = [:]
    for folder in [
      "/Applications", "/Applications/Utilities", NSHomeDirectory() + "/Applications",
      "/System/Applications",
    ] {
      for name in (try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []
      where name.hasSuffix(".app") {
        found[name.dropLast(4).lowercased()] = folder + "/" + name
      }
    }
    return found
  }()

  static func icon(_ path: String) -> NSImage {
    if let image = known.object(forKey: path as NSString) { return image }
    let file = owner(path) ?? path
    // Already in the Trash: nothing there to ask, but no extension means folder.
    if !FileManager.default.fileExists(atPath: file) && (file as NSString).pathExtension.isEmpty {
      return NSWorkspace.shared.icon(for: .folder)
    }
    let image = NSWorkspace.shared.icon(forFile: file)
    known.setObject(image, forKey: path as NSString)
    return image
  }

  private static var folders: [String: Bool] = [:]
  /// Just a folder. A column of the same blue icon helps nobody find anything.
  static func plain(_ path: String) -> Bool {
    if let known = folders[path] { return known }
    let kind = (path as NSString).pathExtension
    let plain = !path.hasPrefix("/") || (owner(path) == nil && (kind.isEmpty || isFolder(path)))
    folders[path] = plain
    return plain
  }

  private static func isFolder(_ path: String) -> Bool {
    var folder: ObjCBool = false
    return FileManager.default.fileExists(atPath: path, isDirectory: &folder) && folder.boolValue
      && !path.hasSuffix(".app")
  }

  /// "App cache" says nothing in a list of thirty; "Steam cache" does.
  static func title(_ row: Finding) -> String {
    guard row.name.hasPrefix("App cache") else { return row.name }
    if let app = owner(row.path) {
      return FileManager.default.displayName(atPath: app).replacingOccurrences(of: ".app", with: "")
        + " cache"
    }
    for folder in ["/Library/Caches/", "/Library/Application Support/"] {
      guard let range = row.path.range(of: folder) else { continue }
      let name = row.path[range.upperBound...].split(separator: "/").first.map(String.init) ?? ""
      return (name.split(separator: ".").last.map(String.init) ?? name) + " cache"
    }
    return row.name
  }

  static func app(_ name: String) -> String? { apps[name.lowercased()] }
  static let terminal = "/System/Applications/Utilities/Terminal.app"

  /// Kept by a command-line tool: no app's folder, and hidden from Finder.
  static func tool(_ path: String) -> Bool {
    guard path.hasPrefix(NSHomeDirectory() + "/") else { return path.hasPrefix("/opt/homebrew") }
    let inside = path.dropFirst(NSHomeDirectory().count + 1)
    if inside.hasPrefix(".") && !inside.hasPrefix(".Trash") { return true }
    let known = ["Homebrew", "pip", "uv", "pypoetry", "go-build", "ms-playwright", "node-gyp"]
    return inside.hasPrefix("Library/Caches/")
      && known.contains(inside.dropFirst(15).split(separator: "/").first.map(String.init) ?? "")
  }

  private static var owners: [String: String?] = [:]
  /// The app a cache or folder belongs to, if one can be named.
  static func owner(_ path: String) -> String? {
    if let known = owners[path] { return known }
    let app = find(path)
    owners[path] = .some(app)
    return app
  }

  private static func find(_ path: String) -> String? {
    for folder in ["/Library/Caches/", "/Library/Application Support/", "/Library/Logs/"] {
      guard let range = path.range(of: folder) else { continue }
      let parts = path[range.upperBound...].split(separator: "/").prefix(2).map(String.init)
      guard let first = parts.first else { return nil }
      let names = [parts.joined(separator: " "), first, parts.last ?? first]
      if let app = names.lazy.compactMap({ apps[$0.lowercased()] }).first { return app }
      return NSWorkspace.shared.urlForApplication(withBundleIdentifier: first)?.path
    }
    return nil
  }
}

struct FileIcon: View {
  let path: String
  var symbol = "shippingbox"
  var side: CGFloat = 28
  var body: some View {
    if path.hasPrefix("/") {
      Image(nsImage: Icons.icon(path)).resizable().interpolation(.high)
        .frame(width: side, height: side)
    } else {
      Image(systemName: symbol).font(.system(size: side * 0.6)).foregroundStyle(.secondary)
        .frame(width: side, height: side)
    }
  }
}

func reveal(_ path: String) {
  NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
}

func copy(_ text: String) {
  NSPasteboard.general.clearContents()
  NSPasteboard.general.setString(text, forType: .string)
}

/// A number that rolls to its new value.
struct Rolling: View {
  let text: String
  let value: Double
  /// Not for one that changes many times a second, like a scan's count: macOS
  /// keeps a picture of every digit at every size on its way, 100 MB in a scan.
  var rolls = true
  @Environment(\.accessibilityReduceMotion) private var still
  var body: some View {
    let rolls = rolls && !still
    Text(text).monospacedDigit().contentTransition(rolls ? .numericText() : .identity)
      .animation(rolls ? .settle : nil, value: value)
  }
}

extension View {
  /// The raised surface everything sits on, the way System Settings draws it.
  func card() -> some View {
    background(Color.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
      .overlay(
        RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color.edge))
  }
}

/// How much room a screen has, so details open beside a list or over it.
struct Room: Equatable {
  var width: CGFloat = 900
  var wide = false

  static let edge: CGFloat = 28

  init() {}
  init(_ width: CGFloat) {
    self.width = width
    wide = width >= 1180
  }
}

private struct RoomKey: EnvironmentKey { static let defaultValue = Room() }

extension EnvironmentValues {
  var room: Room {
    get { self[RoomKey.self] }
    set { self[RoomKey.self] = newValue }
  }
}

/// A button you can see. The system's grey one nearly vanishes on a dark window.
struct Raised: ButtonStyle {
  @Environment(\.isEnabled) private var enabled
  func makeBody(configuration: Configuration) -> some View {
    Look(pressed: configuration.isPressed, enabled: enabled) { configuration.label }
  }

  private struct Look<Label: View>: View {
    let pressed: Bool
    let enabled: Bool
    @ViewBuilder let label: Label
    @State private var over = false
    var body: some View {
      label.fontWeight(.medium).lineLimit(1).fixedSize()
        .padding(.horizontal, 13).padding(.vertical, 5.5)
        .background(Color.primary.opacity(pressed ? 0.24 : over ? 0.18 : 0.12), in: Capsule())
        .contentShape(Capsule()).opacity(enabled ? 1 : 0.4)
        .onHover { over = $0 }.animation(.easeOut(duration: 0.12), value: over)
    }
  }
}
