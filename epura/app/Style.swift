import AppKit
import SwiftUI

func size(_ bytes: Int64) -> String {
  bytes == 0 ? "0 GB" : ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
}

func plural(_ count: Int, _ one: String, _ many: String? = nil) -> String {
  "\(count.formatted()) \(count == 1 ? one : many ?? one + "s")"
}

func ago(_ date: Date) -> String {
  if Date().timeIntervalSince(date) < 60 { return "just now" }
  let formatter = RelativeDateTimeFormatter()
  formatter.unitsStyle = .full
  return formatter.localizedString(for: date, relativeTo: Date())
}

/// The engine's notes are written for a terminal: capitalize them, but not a
/// tool's own name ("npm re-downloads…" under "npm cache").
func sentence(_ text: String, after name: String = "") -> String {
  if text == "not in knowledge base" { return "Epura doesn’t know what this is for" }
  let plain = text.replacingOccurrences(of: "`", with: "")
  let first = plain.prefix { $0 != " " }
  if !first.isEmpty && name.hasPrefix(first) { return plain }
  // A file name keeps its own spelling.
  if first.dropLast().contains(".") || first.contains("_") { return plain }
  return plain.prefix(1).uppercased() + plain.dropFirst()
}

func short(_ path: String) -> String {
  path.hasPrefix(NSHomeDirectory() + "/") ? "~" + path.dropFirst(NSHomeDirectory().count) : path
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

  static let freed = Color(light: 0x00B894, dark: 0x00A888)
  static let grew = Color(light: 0xF47230, dark: 0xE76624)

  // What the colors say on every screen: go ahead, look first, not for removal.
  static let safe = freed
  static let look = Color(light: 0xF2A600, dark: 0xD28E05)
  static let kept = Color(light: 0xB4B4BA, dark: 0x6A6A70)

  static let page = Color(light: 0xF3F3F6, dark: 0x1C1C1E)
  static let card = Color(light: 0xFFFFFF, dark: 0x2A2A2D)
  static let edge = Color(light: 0xE2E2E7, dark: 0x3A3A3E)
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
  private static var known: [String: NSImage] = [:]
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
    if let image = known[path] { return image }
    let file = owner(path) ?? path
    // Already in the Trash: nothing there to ask, but no extension means folder.
    if !FileManager.default.fileExists(atPath: file) && (file as NSString).pathExtension.isEmpty {
      return NSWorkspace.shared.icon(for: .folder)
    }
    let image = NSWorkspace.shared.icon(forFile: file)
    known[path] = image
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
  @Environment(\.accessibilityReduceMotion) private var still
  var body: some View {
    Text(text).monospacedDigit().contentTransition(.numericText())
      .animation(still ? nil : .settle, value: value)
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

/// How much room a screen has. A big window shows the summary beside the list
/// instead of a narrow column between two empty sides.
struct Room: Equatable {
  var wide = false
  var gutter: CGFloat = Room.edge

  static let edge: CGFloat = 36
  static let widest: CGFloat = 1340

  init() {}
  init(_ width: CGFloat) {
    wide = width >= 1180
    gutter = max(Self.edge, ((width - Self.widest) / 2).rounded())
  }
}

private struct RoomKey: EnvironmentKey { static let defaultValue = Room() }
private struct AsideKey: EnvironmentKey { static let defaultValue = false }

extension EnvironmentValues {
  var room: Room {
    get { self[RoomKey.self] }
    set { self[RoomKey.self] = newValue }
  }
  /// In the narrow column beside a list, where things stack.
  var aside: Bool {
    get { self[AsideKey.self] }
    set { self[AsideKey.self] = newValue }
  }
}

/// A titled card.
struct Panel<Content: View, Trailing: View>: View {
  let title: String
  @ViewBuilder var trailing: Trailing
  @ViewBuilder var content: Content
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      HStack {
        Text(title).font(.title3.weight(.semibold))
        Spacer()
        trailing
      }
      VStack(spacing: 0) { content }.frame(maxWidth: .infinity, alignment: .leading).card()
    }
  }
}

extension Panel where Trailing == EmptyView {
  init(_ title: String, @ViewBuilder content: () -> Content) {
    self.init(title: title, trailing: { EmptyView() }, content: content)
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
      label.fontWeight(.medium).lineLimit(1)
        .padding(.horizontal, 12).padding(.vertical, 5)
        .background(
          Color.accentColor.opacity(pressed ? 0.45 : over ? 0.36 : 0.26),
          in: RoundedRectangle(cornerRadius: 6)
        )
        .contentShape(Rectangle()).opacity(enabled ? 1 : 0.4)
        .onHover { over = $0 }.animation(.easeOut(duration: 0.12), value: over)
    }
  }
}
