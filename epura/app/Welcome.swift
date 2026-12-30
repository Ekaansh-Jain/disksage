import AppKit
import SwiftUI

/// The window, before it's on screen.
@MainActor enum WindowPlace {
  static let name = "EpuraMain"
  private static let ours = "NSWindow Frame " + name
  private static let theirs = "NSWindow Frame main"  // where SwiftUI looks

  /// SwiftUI remembers a place of its own and opens there first. Tell it ours.
  static func prepare() {
    let screens = NSScreen.screens
    guard let main = screens.first else { return }
    let store = UserDefaults.standard
    let frame = Opening.frame(
      Opening.read(store.string(forKey: ours)), screens: screens.map(\.visibleFrame))
    let screen = screens.first { $0.frame.intersects(frame) } ?? main
    // AppKit moves a window whose screen changed since. It notes the screen down
    // to the Dock but without the menu bar, so anything else would count as a
    // change, and the window would creep a little every time.
    let whole = screen.frame
    let noted = CGRect(
      x: whole.minX, y: whole.minY, width: whole.width,
      height: screen.visibleFrame.maxY - whole.minY)
    let text = Opening.write(frame, screen: noted)
    store.set(text, forKey: ours)
    store.set(text, forKey: theirs)
  }

  static func keep(_ window: NSWindow) {
    window.setFrameUsingName(name)
    window.setFrameAutosaveName(name)
  }
}

/// The very first window. macOS asks about folders as soon as a scan starts, so
/// this says why before anything is scanned.
struct Welcome: View {
  let start: () -> Void

  private static let points = [
    ("chart.pie", "See what fills your Mac", "And what’s behind the heat, slow moments and battery drain."),
    ("arrow.uturn.backward", "Nothing goes without asking", "Most of it goes to the Trash, and History can put it back."),
    ("folder", "Next, macOS asks about your folders", "Allow Desktop, Documents and Downloads, so Epura can measure them."),
  ]

  /// Opened from the download itself, it would be gone after the next restart.
  private var loose: Bool {
    let path = Bundle.main.bundlePath
    return path.hasPrefix("/Volumes/") || path.contains("/AppTranslocation/")
  }

  var body: some View {
    VStack(spacing: 0) {
      Image(nsImage: NSApp.applicationIconImage).resizable().interpolation(.high)
        .frame(width: 104, height: 104).accessibilityHidden(true)
      Text("Welcome to Epura").font(.lead).padding(.top, 14)
        .accessibilityAddTraits(.isHeader)
      VStack(alignment: .leading, spacing: 20) {
        ForEach(Self.points, id: \.0) { symbol, title, note in
          HStack(alignment: .top, spacing: 16) {
            Image(systemName: symbol).font(.system(size: 21)).foregroundStyle(Color.accentColor)
              .frame(width: 30).padding(.top, 1).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
              Text(title).font(.heading)
              Text(note).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
          }.accessibilityElement(children: .combine)
        }
      }.frame(width: 430, alignment: .leading).padding(.top, 30)
      Button("Scan My Mac", action: start).buttonStyle(Prominent())
        .keyboardShortcut(.defaultAction).padding(.top, 36)
      Text(
        loose
          ? "First quit, and drag Epura into your Applications folder. It’s running from the download."
          : " "
      ).font(.note).foregroundStyle(Color.look).padding(.top, 14)
    }
    .frame(maxWidth: .infinity, maxHeight: .infinity)
    .background(Color.page.ignoresSafeArea())
    .navigationTitle("Epura").toolbarBackground(.hidden, for: .windowToolbar)
  }
}

/// Look again, and whether it's looking. What updates by itself has no button.
struct Rescan: View {
  let place: Place
  @ObservedObject var app: AppModel
  @ObservedObject var map: MapModel
  @ObservedObject var list: ListModel  // the screen's own, or Clean Up's for Overview

  static func live(_ place: Place, _ vital: Vital) -> Bool {
    [.memory, .agents, .history].contains(place) || (place == .overview && vital != .storage)
  }

  private var busy: Bool {
    place == .map ? map.scanning || map.asked
      : place == .overview ? map.scanning || map.asked : list.busy
  }

  var body: some View {
    if !Self.live(place, app.vital) {
      Button {
        app.refresh()
      } label: {
        Label(
          busy ? "Scanning" : "Rescan",
          systemImage: "arrow.clockwise"
        ).labelStyle(.titleAndIcon)
      }.disabled(busy).help(
        list.updated.map { "Last looked " + ago($0) + ". Press ⌘R to look again." }
          ?? "Look again (⌘R)")
    }
  }
}
